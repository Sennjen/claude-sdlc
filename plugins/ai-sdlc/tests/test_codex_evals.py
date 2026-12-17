"""Check the model-evaluation harness without making a model request."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
import codex_eval as cases


class CodexEvalTests(unittest.TestCase):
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
