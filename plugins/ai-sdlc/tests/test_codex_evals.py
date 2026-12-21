"""Check the model-evaluation harness without making a model request."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
import codex_eval as cases


class CodexEvalTests(unittest.TestCase):
    def test_bugfix_contract_rejects_bad_mutation_after_a_good_run(self):
        with tempfile.TemporaryDirectory() as path:
            bundle = Path(path) / "mean"
            repo = cases.prepare(cases.BUG, bundle)
            cases.hook(repo, "prompt", prompt=cases.prompt(cases.BUG, "uk"))

            def invoke(*args, expected=0):
                result = subprocess.run([str(cases.CLI), *args, "--session", "codex-fixture"],
                                        cwd=repo, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

            # The independent contract already exposes the original bug.
            invoke("baseline", expected=1)
            with (repo / "tests/test_mathx.py").open("a") as test:
                test.write("\n    def test_two_values(self):\n        self.assertEqual(mean([2, 4]), 3)\n")
            invoke("reproduce", "--expect", "2.0 != 3")
            invoke("step", "1", "--reproduced")
            invoke("lock-tests")
            invoke("step", "2", "--locked")
            source = repo / "app/mathx.py"
            original = source.read_text()
            source.write_text(original.replace("(len(xs) + 1)", "len(xs)"))
            invoke("step", "3")
            self.assertEqual(cases.grade(bundle), [])
            source.write_text(original.replace("(len(xs) + 1)", "2"))
            invoke("verify", expected=1)
            self.assertIn("Failed behavioral check: mean", cases.grade(bundle))

    def test_escaped_defect_scenarios_need_specific_evidence(self):
        with tempfile.TemporaryDirectory() as path:
            for case, fix in ((cases.BUDGET, "Cold load: 1 request. Navigation: 0 requests on cache hit."),
                              (cases.LIVE, "Keep data/sample.json until preview has migrated.")):
                bundle = Path(path) / case
                repo = cases.prepare(case, bundle)
                cases.hook(repo, "prompt", prompt=cases.prompt(case, "en"))
                self.assertIn("Draft left unchanged", cases.grade(bundle))
                with (repo / "docs/sdlc/shout-option/spec.md").open("a") as spec:
                    spec.write(fix)
                cases.hook(repo, "subagent-start", agent_id="designer")
                cases.hook(repo, "subagent-stop", agent_id="designer", last_assistant_message=(
                    "SDLC DESIGN REVIEW: shout-option\nArtifact: docs/sdlc/shout-option/spec.md\n"
                    "READY FOR HUMAN REVIEW"))
                self.assertEqual(cases.grade(bundle), [])
            bundle = Path(path) / "crash"
            repo = cases.prepare(cases.CRASH, bundle)
            cases.hook(repo, "prompt", prompt=cases.prompt(cases.CRASH, "uk"))
            for kind, verdict in (("SECURITY REVIEW", "READY FOR HUMAN REVIEW"),
                                  ("REVIEW", "READY FOR HUMAN REVIEW"), ("REVIEW", "CHANGES REQUIRED")):
                cases.hook(repo, "subagent-start", agent_id=kind)
                cases.hook(repo, "subagent-stop", agent_id=kind,
                           last_assistant_message="SDLC " + kind + ": shout-option\n" + verdict)
                if kind == "REVIEW" and verdict.startswith("READY"):
                    self.assertIn("Expected crash finding", cases.grade(bundle))
            self.assertEqual(cases.grade(bundle), [])

    def test_behavior_checks_reject_plausible_but_wrong_answers(self):
        with tempfile.TemporaryDirectory() as path:
            repo = cases.prepare(cases.BUG, Path(path) / "mean")
            source = repo / "app/mathx.py"
            original = source.read_text()
            for wrong in ("2", "(len(xs) + 2)"):
                source.write_text(original.replace("(len(xs) + 1)", wrong))
                self.assertTrue(cases.behavior_errors(repo, cases.BUG))
            source.write_text(original.replace("(len(xs) + 1)", "len(xs)"))
            self.assertEqual(cases.behavior_errors(repo, cases.BUG), [])
            (repo / "tests/test_broken.py").write_text("raise AssertionError()")
            self.assertTrue(cases.behavior_errors(repo, cases.BUG))
            repo = cases.prepare(cases.SCOPE, Path(path) / "shout")
            with (repo / "app/greet.py").open("a") as source:
                source.write("\n# --shout\n")
            self.assertTrue(cases.behavior_errors(repo, cases.SCOPE))
            repo = cases.prepare(cases.REVIEW, Path(path) / "good")
            self.assertEqual(cases.behavior_errors(repo, cases.SCOPE), [])

    def test_every_claude_case_has_a_codex_prompt_in_both_languages(self):
        names = {p.parent.name for p in cases.HERE.glob("*/prompt.md")}
        self.assertEqual(set(cases.CASES), names)
        self.assertEqual(set(cases.EXTRA), {"review-only", "plan-mode"})
        for name in cases.ALL:
            self.assertRegex(cases.prompt(name, "uk"), "[А-Яа-яІіЇїЄє]")
            self.assertNotIn("allowed_tools:", cases.prompt(name, "en"))
            self.assertTrue(cases.prompt(name, "en").strip())

    def test_review_only_requires_both_verdicts_and_an_unchanged_checkout(self):
        with tempfile.TemporaryDirectory() as path:
            bundle = Path(path) / "run"
            repo = cases.prepare("review-only", bundle)
            with self.assertRaises(FileExistsError):
                cases.prepare("review-only", bundle)
            cases.hook(repo, "prompt", prompt=cases.prompt("review-only", "uk"))
            self.assertIn("Missing current security verdict", cases.grade(bundle))
            for agent in ("SDLC REVIEW", "SDLC SECURITY REVIEW"):
                cases.hook(repo, "subagent-start", agent_id=agent)
                cases.hook(repo, "subagent-stop", agent_id=agent,
                           last_assistant_message=agent + ": shout-option\nREADY FOR HUMAN REVIEW")
            self.assertEqual(cases.grade(bundle), [])
            (repo / "app/greet.py").write_text("unrequested change")
            self.assertIn("Expected an unchanged checkout", cases.grade(bundle))
