"""Exercise the same workflow through Claude hooks, Codex hooks and the CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

import test_hooks

SID = test_hooks.SID
PLUGIN = Path(__file__).resolve().parents[1]


class QualityTest(unittest.TestCase):
    plan = """---
approval_level: routine
---
## Files affected
- src/app.js
- tests/test_app.js
## Work sequence
1. [ ] Implement the behavior — verify: suite
## Validation
| Acceptance criterion | Test(s) |
| AC1 | tests/test_app.js::test_behavior |
"""

    def commit_work(self):
        test_hooks.sh(self.root, "git", "add", "-A")
        test_hooks.sh(self.root, "git", "commit", "-qm", "task")

    def test_metrics_require_observed_outcomes_and_do_not_infer_cost(self):
        self.setup_feature(plan=self.plan)
        self.write("FAIL", "first failure")
        self.run_cli("verify", success=False)
        os.remove(self.path("FAIL"))
        self.run_cli("verify")
        metrics = json.loads(self.run_cli("metrics"))
        self.assertEqual((metrics["first_pass_rate"], metrics["rework_cycles"]), (0, 1))
        self.assertIsNone(metrics["false_ready_rate"])
        self.assertIsNone(metrics["ci_first_pass_rate"])
        self.assertIsNone(metrics["cost_per_success_usd"])
        self.run_cli("outcome", "task", "success", success=False)
        self.prompt("sdlc outcome task false-ready")
        self.prompt("sdlc outcome task success 2.50")
        self.prompt("sdlc outcome task ci-fail")
        self.prompt("sdlc outcome task ci-pass")
        metrics = json.loads(self.run_cli("metrics"))
        self.assertEqual(metrics["ci_first_pass_rate"], 0)
        self.assertEqual((metrics["false_ready_rate"], metrics["cost_per_success_usd"]), (1, 2.5))
        self.assertEqual(metrics["by_risk"], {"normal": 1})
        self.assertIsNone(json.loads(self.run_cli("metrics", "--version", "unknown"))["first_pass_rate"])

    def test_high_risk_path_escalates_and_requires_reviews_and_extra_checks(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["true"], "high_risk_verify": ["false"],
                                                   "high_risk_paths": ["**/auth/**"]}))
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.prompt("sdlc skip spec tiny")
        plan = self.plan.replace("src/app.js", "src/auth/login.js")
        self.write(self.folder + "plan.md", plan)
        self.prompt("sdlc trivial")
        self.assertEqual(self.edit("src/auth/login.js"), "deny")
        self.prompt("sdlc trivial off")
        self.assertIn("requires a spec", self.prompt("sdlc approve plan"))
        self.prompt("sdlc require spec")
        self.write(self.folder + "spec.md", "## Acceptance criteria\n- AC1")
        self.prompt("sdlc approve spec")
        self.assertIn("design review", self.prompt("sdlc approve plan"))
        self.review("Artifact: docs/sdlc/task/plan.md\nREADY FOR HUMAN REVIEW",
                    "sdlc-design-reviewer", "design")
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))
        state = json.loads(self.run_cli("state"))
        self.assertEqual((state["risk"], state["code_gate"]), ("high", "closed"))
        self.assertTrue(state["test_review_required"])
        self.run_cli("verify", success=False)
        self.assertIn("rollback", self.run_cli("readiness", success=False))

    def test_retry_limit_tracks_the_failure_across_edits_without_storing_output(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["grep -q fixed src/app.js || "
                    "{ echo 'FAIL: test_secret'; head -1 src/app.js; exit 1; }"]}))
        self.prompt("start")
        for i in range(3):
            self.write("src/app.js", "// edit %s" % i)
            result = self.hook("stop")
            self.assertEqual(result.get("decision") == "block", i < 2)
        self.assertIn("independent diagnosis", result["systemMessage"])
        self.assertTrue(json.loads(self.run_cli("state"))["verify"]["diagnosis_required"])
        for path in Path(self.path(".sdlc")).rglob("*"):
            if path.is_file():
                self.assertNotIn("test_secret", path.read_text())
        self.write("src/app.js", "fixed")
        self.assertIn("passed", self.hook("stop")["systemMessage"])
        self.assertFalse(json.loads(self.run_cli("state"))["verify"]["diagnosis_required"])

    def test_test_design_survives_implementation_but_counterexamples_need_fresh_code(self):
        self.setup_feature(plan=self.plan.replace("approval_level: routine", "test_review: required"))
        self.assertEqual(self.edit("src/app.js"), "deny")
        for slug in ("wrong", "task"):
            self.review("SDLC TEST DESIGN: " + slug + "\nREADY FOR HUMAN REVIEW",
                        "ai-sdlc:sdlc-test-reviewer", "test_design")
            self.assertEqual(self.edit("src/app.js"), "allow" if slug == "task" else "deny")
        self.codex("subagent-start", agent_id="tester")
        self.codex("subagent-stop", agent_id="tester",
                   last_assistant_message="SDLC TEST REVIEW: task\nREADY FOR HUMAN REVIEW")
        self.assertTrue(json.loads(self.run_cli("state"))["test_review"]["current"])
        self.write("src/app.js", "changed")
        state = json.loads(self.run_cli("state"))
        self.assertTrue(state["test_design"]["current"])
        self.assertFalse(state["test_review"]["current"])
        self.assertFalse(state["readiness"]["checks"]["test_review"])

    def test_readiness_gates_both_clients_and_ci_and_tracks_real_scope(self):
        self.setup_feature(plan=self.plan, spec="## Acceptance criteria\n- AC1 (FR1): behavior\n")
        self.run_cli("baseline")
        self.write("src/app.js", "changed")
        self.write("tests/test_app.js", "function test_behavior() {}")
        self.write("unplanned.py", "other work")
        self.assertIn("already recorded", self.run_cli("baseline"))
        self.run_cli("step", "1")
        self.assertIn("unplanned.py", self.run_cli("readiness", success=False))
        self.assertEqual(self.bash("gh pr create --draft"), "deny")
        self.assertEqual(self.bash("echo 'gh pr create --draft'"), "allow")
        self.assertEqual(self.codex("pre-tool", tool_name="mcp__github__create_pull_request",
                                   tool_input={})["permissionDecision"], "deny")
        os.remove(self.path("unplanned.py"))
        self.run_cli("verify")
        self.commit_work()
        self.assertIn("security", self.run_cli("readiness", success=False))
        self.review("READY FOR HUMAN REVIEW")
        self.review("READY FOR HUMAN REVIEW", "sdlc-security-reviewer", "security")
        self.assertTrue(json.loads(self.run_cli("readiness", "--json"))["ready"])
        self.assertEqual(self.bash("gh pr create --draft"), "allow")
        self.assertIn("passed", self.run_cli("readiness", "--ci", "--feature", "task", "--base", "HEAD^"))
        self.write("src/app.js", "again")
        self.assertEqual(self.bash("glab mr create --draft"), "deny")
        self.write(self.folder + "plan.md", self.plan.replace("Implement", "Reimplement"))
        self.prompt("sdlc approve plan")
        self.assertEqual(json.loads(self.run_cli("state"))["progress"], {"total": 1, "done": 0})

    def test_steps_logged_before_a_reapproval_are_reported_until_recorded_again(self):
        self.setup_feature(plan=self.plan)
        def state():
            return json.loads(self.run_cli("state"))
        self.write(self.folder + "progress.md", "- [x] Step 1: done by hand\n- [x] Step 9: not in the plan\n")
        self.assertEqual(state()["to_record"], {"count": 1, "reapproved": False})
        os.remove(self.path(self.folder + "progress.md"))
        self.run_cli("baseline")
        self.run_cli("step", "1")
        self.assertIsNone(state()["to_record"])
        self.assertNotIn("do not count", self.prompt("go on"))
        self.write(self.folder + "plan.md", self.plan.replace(
            "## Validation", "2. [ ] Add the second behavior — verify: suite\n## Validation"))
        self.assertIsNone(state()["to_record"])  # The plan waits for approval: nothing to record yet.
        self.assertIn("approved again", self.prompt("sdlc approve plan"))
        self.assertEqual(state()["progress"], {"done": 0, "total": 2})
        self.assertEqual(state()["to_record"], {"count": 1, "reapproved": True})
        self.run_cli("baseline")
        self.run_cli("step", "1")
        self.assertEqual((state()["progress"]["done"], state()["to_record"]), (1, None))

    def test_checks_on_another_branch_warn_until_the_work_is_there(self):
        self.setup_feature(plan=self.plan)
        git = lambda *args: test_hooks.sh(self.root, "git", *args)
        off = lambda: json.loads(self.run_cli("state"))["off_branch"]
        # The SDLC documents stay untracked, so they follow the checkout to every branch.
        def commit(text):
            self.write("src/app.js", text)
            git("add", "src")
            git("commit", "-qm", text)
        git("branch", "other")
        self.run_cli("baseline")
        commit("feature")
        self.assertIn("belongs to branch `feat/task`", self.run_cli("step", "1"))
        self.assertIsNone(off())
        self.assertNotIn("wrong branch", self.run_cli("verify", "--force") + self.prompt("go on"))

        git("checkout", "-q", "other")
        self.assertEqual(off(), {"feature": "feat/task", "current": "other"})
        self.assertIn("wrong branch", self.prompt("go on"))
        self.assertIn("wrong branch", self.run_cli("verify", "--force"))
        self.write("src/app.js", "other work")
        self.assertIn("wrong branch", self.hook("stop")["systemMessage"])
        output = self.run_cli("step", "1")
        self.assertIn("wrong branch", output)
        self.assertNotIn("belongs to", output)
        self.assertEqual(off()["feature"], "feat/task")
        git("checkout", "-q", "--", "src")

        # A branch on top of the feature's holds its commits. The feature keeps its own branch.
        git("checkout", "-q", "-b", "stacked", "feat/task")
        commit("next")
        self.assertIsNone(off())
        self.assertNotIn("belongs to", self.run_cli("step", "1"))
        git("checkout", "-q", "feat/task")
        self.assertIsNone(off())

        git("checkout", "-q", "other")
        self.assertIn("belongs to branch `other`", self.run_cli("branch"))
        self.assertIsNone(off())
        git("checkout", "-q", "feat/task")
        self.assertIsNone(off())  # `other` has no commit that is missing here.
        self.run_cli("branch")
        git("checkout", "-q", "--detach", "other")
        self.assertIsNone(off())
        self.assertIn("Nothing changed", self.run_cli("branch", success=False))
        git("checkout", "-q", "other")
        self.assertIsNotNone(off())
        git("branch", "-D", "feat/task")
        self.assertIsNone(off())

    def test_a_shared_branch_never_belongs_to_a_feature(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["true"], "protected_branches": ["feat/*"]}))
        self.setup_feature(plan=self.plan)
        self.run_cli("baseline")
        self.assertNotIn("belongs to", self.run_cli("step", "1"))
        self.assertIn("Nothing changed", self.run_cli("branch", success=False))
        test_hooks.sh(self.root, "git", "checkout", "-qb", "develop")
        test_hooks.sh(self.root, "git", "update-ref", "refs/remotes/origin/develop", "HEAD")
        test_hooks.sh(self.root, "git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
        self.assertIn("Nothing changed", self.run_cli("branch", success=False))

    def test_manual_checkboxes_are_not_proof_and_bad_mappings_are_reported(self):
        self.setup_feature(plan=self.plan, spec="## Acceptance criteria\n- AC1\n- AC2\n")
        refused = subprocess.run([sys.executable, test_hooks.SCRIPT, "cli", "step", "1", "--session", SID],
                                 cwd=self.root, text=True, capture_output=True)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("baseline", refused.stderr)
        self.assertFalse(Path(self.path(self.folder + "progress.md")).exists())
        self.write(self.folder + "progress.md", "- [x] Step 1: complete")
        report = self.run_cli("readiness", success=False)
        for missing in ("AC1", "AC2", "step 1"):
            self.assertIn(missing, report)
        self.run_cli("baseline")
        self.run_cli("step", "5", success=False)

    def test_preexisting_failure_is_not_new_regression_evidence(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["echo FAIL: unrelated; exit 1"]}))
        self.setup_feature("bugfix")
        self.run_cli("baseline", success=False)
        self.write("tests/test_new.py", "# a new test")
        self.run_cli("reproduce", "--expect", "unrelated", success=False)
        self.run_cli("lock-tests", success=False)

    def test_distinct_failure_starts_a_new_retry_sequence(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["cat src/app.js; exit 1"]}))
        self.prompt("start")
        for error in ("FAIL: first", "FAIL: first", "FAIL: second"):
            self.write("src/app.js", error)
            self.assertEqual(self.hook("stop")["decision"], "block")
        self.assertFalse(json.loads(self.run_cli("state"))["verify"]["diagnosis_required"])

    setUp = test_hooks.HookTest.setUp
    tearDown = test_hooks.HookTest.tearDown
    path = test_hooks.HookTest.path
    write = test_hooks.HookTest.write
    cli = test_hooks.HookTest.cli
    prompt = test_hooks.HookTest.prompt
    hook = test_hooks.HookTest.hook
    edit = test_hooks.HookTest.edit
    bash = test_hooks.HookTest.bash
    review = test_hooks.HookTest.review
    folder = "docs/sdlc/task/"

    def run_cli(self, *args, success=True):
        rc, output = self.cli(*args, "--session", SID)
        self.assertEqual(rc == 0, success, (args, rc, output))
        return output

    def codex(self, name, **payload):
        data = {"session_id": SID, "cwd": self.root, **payload}
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/codex.py"), name],
                             input=json.dumps(data), text=True, capture_output=True, check=True)
        self.assertEqual(out.stderr, "")
        return json.loads(out.stdout or "{}").get("hookSpecificOutput", {})

    def setup_feature(self, kind="feature", plan="# Plan\n", spec=None):
        test_hooks.sh(self.root, "git", "checkout", "-qb", "feat/task")
        self.run_cli("new", "task", kind)
        self.assertIn("APPROVED", self.prompt("sdlc approve intent"))
        if spec is None:
            self.prompt("sdlc skip spec small")
        else:
            self.write(self.folder + "spec.md", spec)
            self.assertIn("APPROVED", self.prompt("sdlc approve spec"))
        self.write(self.folder + "plan.md", plan)
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))

    def test_bugfix_needs_evidence_before_production_on_both_clients(self):
        self.write("sdlc.config.json", json.dumps({"verify": [
            "if test -f tests/regression.py && ! grep -q fixed src/app.js; then echo WrongResult; exit 1; fi"]}))
        self.setup_feature("bugfix")
        patch = "*** Begin Patch\n*** Update File: src/app.js\n@@\n+fixed\n*** End Patch"
        def decision():
            return self.codex("pre-tool", tool_name="apply_patch",
                              tool_input={"command": patch}).get("permissionDecision", "allow")
        self.assertEqual(decision(), "deny")
        self.assertEqual(self.edit("src/app.js"), "deny")
        self.assertEqual(self.edit("tests/regression.py"), "allow")
        self.run_cli("lock-tests", success=False)
        self.run_cli("baseline")
        self.run_cli("reproduce", "--expect", "WrongResult", success=False)
        self.write("tests/regression.py", "# regression")
        self.run_cli("reproduce", "--expect", "MissingDependency", success=False)
        self.run_cli("reproduce", "--expect", "WrongResult")
        self.assertEqual(decision(), "deny")
        self.write("tests/regression.py", "# changed")
        self.run_cli("lock-tests", success=False)
        self.run_cli("reproduce", "--expect", "WrongResult")
        self.run_cli("lock-tests")
        self.assertEqual(decision(), "allow")
        self.assertEqual(self.edit("tests/regression.py"), "deny")
        self.write("src/app.js", "fixed")
        self.run_cli("verify")
        self.assertEqual(self.edit("src/app.js"), "allow")
        self.prompt("sdlc unlock tests")
        self.assertEqual(self.edit("src/app.js"), "deny")
        self.run_cli("lock-tests")
        self.assertEqual(self.edit("src/app.js"), "allow")
        self.write("tests/regression.py", "# externally changed")
        self.assertEqual(decision(), "deny")
        self.assertEqual(self.bash("echo change > src/app.js"), "deny")

    def test_passing_checks_and_changed_source_cannot_establish_a_reproduction(self):
        self.setup_feature("incident")
        self.run_cli("baseline")
        self.write("tests/test_x.py", "test")
        self.run_cli("reproduce", "--expect", "failed", success=False)
        self.write("src/app.js", "externally changed")
        self.write("FAIL", "x")
        self.run_cli("reproduce", "--expect", "failed", success=False)
        self.run_cli("lock-tests", success=False)

    def test_codex_high_risk_can_complete_both_phases_and_claude_mcp_checks_readiness(self):
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.write(self.folder + "spec.md", "## Acceptance criteria\n- AC1 supported")
        self.prompt("sdlc approve spec")
        self.write(self.folder + "plan.md", self.plan.replace("routine", "elevated") +
                   "\nIntegration: exercise caller\nRollback: restore isolated snapshot\n")

        def result(kind, extra=""):
            self.codex("subagent-start", agent_id=kind)
            self.codex("subagent-stop", agent_id=kind, last_assistant_message=(
                "SDLC " + kind + ": task\n" + extra + "READY FOR HUMAN REVIEW"))

        result("DESIGN REVIEW", "Artifact: docs/sdlc/task/plan.md\n")
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))
        test_hooks.sh(self.root, "git", "checkout", "-qb", "feat/task")
        self.run_cli("baseline")
        result("TEST DESIGN")
        self.assertEqual(self.edit("src/app.js"), "allow")
        self.write("src/app.js", "change")
        self.write("tests/test_app.js", "function test_behavior() {}")
        self.run_cli("step", "1")
        self.commit_work()
        result("REVIEW")
        result("SECURITY REVIEW")
        tool = "mcp__github__create_pull_request"
        self.assertEqual(self.hook("pre-publish", tool_name=tool)["hookSpecificOutput"]["permissionDecision"],
                         "deny")
        result("TEST REVIEW")
        self.assertIn("passed", self.run_cli("readiness"))
        self.assertEqual(self.hook("pre-publish", tool_name=tool), {})
        self.assertEqual(self.codex("pre-tool", tool_name=tool), {})

    fix_plan = """---
approval_level: routine
---
## Files affected
- src/app.js
- tests/regression.py
## Work sequence
1. [ ] Reproduce the wrong result — verify: reproduce
2. [ ] Lock the tests — verify: lock-tests
3. [ ] Correct the result — verify: suite
## Validation
| Acceptance criterion | Test(s) |
| AC1 | tests/regression.py |
"""
    red = "if test -f tests/regression.py && ! grep -q fixed src/app.js; then echo WrongResult; exit 1; fi"

    def start_fix(self, commands, plan=None, **config):
        self.write("sdlc.config.json", json.dumps(dict(config, verify=commands)))
        self.commit_work()
        self.setup_feature("bugfix", plan=plan or self.fix_plan)

    def reproduce_and_lock(self):
        self.run_cli("baseline")
        self.write("tests/regression.py", "# regression")
        self.run_cli("reproduce", "--expect", "WrongResult")
        self.run_cli("step", "1", "--reproduced")
        self.run_cli("lock-tests")
        self.run_cli("step", "2", "--locked")

    def report(self, agent, text, start=True):
        """A Codex reviewer's report, from its dispatch to the state it leaves."""
        if start:
            self.codex("subagent-start", agent_id=agent)
        self.codex("subagent-stop", agent_id=agent, last_assistant_message=text)
        return json.loads(self.run_cli("state"))

    def panel(self):
        code = ("import json, pathlib, sys; sys.path.insert(0, sys.argv[1]); import codex_panel; "
                "print(json.dumps(codex_panel.project_state(pathlib.Path(sys.argv[2]), sys.argv[3])))")
        out = subprocess.run([sys.executable, "-c", code, str(PLUGIN / "scripts"), self.root, SID],
                             capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def approve_reviews(self):
        self.review("READY FOR HUMAN REVIEW")
        self.review("READY FOR HUMAN REVIEW", "sdlc-security-reviewer", "security")

    def checks(self):
        return json.loads(self.run_cli("state"))["readiness"]["checks"]

    def publish(self, tool, **tool_input):
        """The decision of both clients for a forge MCP call."""
        claude = self.hook("pre-publish", tool_name=tool, tool_input=tool_input)
        codex = self.codex("pre-tool", tool_name=tool, tool_input=tool_input)
        decisions = {out.get("hookSpecificOutput", out).get("permissionDecision", "allow")
                     for out in (claude, codex)}
        self.assertEqual(len(decisions), 1, (tool, claude, codex))
        return decisions.pop()

    def test_work_without_a_plan_can_be_published(self):
        create = "mcp__github__create_pull_request"
        self.assertEqual((self.bash("gh pr create --draft"), self.publish(create)), ("allow", "allow"))
        report = json.loads(self.run_cli("readiness", "--json"))
        self.assertEqual((report["ready"], report["status"]), (True, "not_applicable"))
        self.run_cli("new", "task")
        self.assertEqual((self.bash("gh pr create --draft"), self.publish(create)), ("deny", "deny"))
        self.prompt("sdlc trivial copy fix")
        self.assertEqual((self.bash("glab mr create --draft"), self.publish(create)), ("allow", "allow"))
        self.prompt("sdlc trivial off")
        self.assertEqual(self.bash("gh pr create --draft"), "deny")

    def test_only_calls_that_open_a_request_are_checked(self):
        self.setup_feature(plan=self.plan)
        for tool in ("mcp__github__create_pull_request", "mcp__GitLab__save_merge_request",
                     "mcp__forge__openMergeRequest"):
            self.assertEqual(self.publish(tool), "deny", tool)
        for tool in ("mcp__github__create_pull_request_review", "mcp__GitLab__save_merge_request_review",
                     "mcp__github__create_pull_request_review_comment", "mcp__GitLab__accept_merge_request"):
            self.assertEqual(self.publish(tool), "allow", tool)
        self.assertEqual(self.publish("mcp__GitLab__save_merge_request", iid=7), "allow")
        self.assertEqual(self.publish("mcp__github__create_pull_request", number=7), "deny")

    def test_project_without_verify_commands_is_not_blocked(self):
        self.start_fix([])
        self.assertEqual(self.edit("src/app.js"), "allow")
        self.assertIn("No verify commands", self.run_cli("baseline"))
        self.run_cli("reproduce", "--expect", "WrongResult", success=False)
        self.run_cli("lock-tests")
        self.assertEqual(self.edit("tests/regression.py"), "deny")
        self.write("tests/regression.py", "# regression")
        self.write("src/app.js", "fixed")
        self.run_cli("step", "1", "--reproduced", success=False)
        self.assertIn("unverified", self.run_cli("step", "3"))
        self.commit_work()
        self.approve_reviews()
        # Recording a step needs no commands, so the plan must be finished here as in CI.
        ci = ("readiness", "--ci", "--feature", "task", "--base", "HEAD^")
        for report in (self.run_cli("readiness", success=False), self.run_cli(*ci, success=False)):
            self.assertIn("Incomplete steps", report)
        self.assertEqual(self.bash("gh pr create --draft"), "deny")
        self.assertIn("PR readiness: blocked", self.run_cli("chat"))
        for number in ("1", "2"):
            self.run_cli("step", number)
        self.commit_work()
        report = json.loads(self.run_cli("readiness", "--json"))
        self.assertEqual((report["ready"], report["status"]), (True, "unverified"), report)
        self.assertIn("No verify commands", report["notes"][0])
        self.assertEqual(self.bash("gh pr create --draft"), "allow")
        self.assertIn("passed (unverified)", self.run_cli(*ci))
        # Every interface names the status. None of them calls an unverified pass `ready`.
        chat = self.run_cli("chat")
        self.assertIn("PR readiness: unverified (sdlc readiness)", chat)
        self.assertIn("Create PR", chat)
        self.assertEqual(self.panel()["publication"], "unverified")
        for form in ("--text", "--widget", "--html"):
            self.assertIn("без перевірки", self.run_cli("chat", form, "--language", "uk"), form)

    def test_policy_and_plan_changes_keep_the_reproduction(self):
        self.start_fix([self.red])
        self.reproduce_and_lock()
        self.write("src/app.js", "fixed")
        self.run_cli("step", "3")
        self.write("CLAUDE.md", "# a rule merged from the default branch\n")
        self.assertEqual(self.edit("src/app.js"), "allow")
        checks = self.checks()
        self.assertTrue(checks["regression"] and checks["steps"] and checks["baseline"], checks)
        os.remove(self.path("CLAUDE.md"))
        self.write(self.folder + "plan.md", self.fix_plan.replace("- src/app.js", "- src/app.js\n- src/util.js"))
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))
        self.assertEqual(self.edit("src/app.js"), "allow")
        self.assertFalse(self.checks()["steps"])
        self.run_cli("baseline")
        for args in (("1", "--reproduced"), ("2", "--locked"), ("3",)):
            self.run_cli("step", *args)
        checks = self.checks()
        self.assertTrue(checks["regression"] and checks["steps"] and checks["passing_step"], checks)
        self.prompt("sdlc unlock tests")
        self.write("tests/regression.py", "# weakened")
        self.assertEqual(self.edit("src/app.js"), "deny")
        self.run_cli("step", "1", "--reproduced", success=False)

    def test_reproduction_is_found_behind_another_red_check(self):
        self.start_fix(["echo 'lint: 3 problems'; exit 1", self.red])
        self.run_cli("baseline", success=False)
        self.write("tests/regression.py", "# regression")
        self.run_cli("reproduce", "--expect", "lint: 3 problems", success=False)
        self.run_cli("reproduce", "--expect", "WrongResult")
        self.run_cli("lock-tests")
        self.assertEqual(self.edit("src/app.js"), "allow")

    def test_new_assertion_counts_beside_old_failures_of_the_same_command(self):
        old = "".join("echo 'FAIL: old_%d'; " % i for i in range(5))
        self.start_fix([old + "test -f tests/regression.py && echo 'FAIL: WrongResult'; exit 1"])
        self.run_cli("baseline", success=False)
        self.write("tests/regression.py", "# regression")
        self.run_cli("reproduce", "--expect", "old_1", success=False)
        self.run_cli("reproduce", "--expect", "WrongResult")

    def test_step_flags_follow_the_approved_plan(self):
        self.start_fix([self.red])
        self.run_cli("baseline")
        self.write("tests/regression.py", "# regression")
        self.run_cli("reproduce", "--expect", "WrongResult")
        self.run_cli("step", "3", "--reproduced", success=False)
        self.run_cli("lock-tests")
        self.write("src/app.js", "fixed")
        self.run_cli("step", "1", success=False)
        self.run_cli("step", "2", "--reproduced", success=False)
        for args in (("1", "--reproduced"), ("2", "--locked"), ("3",)):
            self.run_cli("step", *args)
        state = json.loads(self.run_cli("state"))
        self.assertEqual(state["progress"], {"done": 3, "total": 3})
        self.assertTrue(state["readiness"]["checks"]["steps"])

    def test_open_reproduction_is_not_a_failed_attempt(self):
        self.start_fix([self.red])
        self.reproduce_and_lock()
        for _ in range(3):
            result = self.hook("stop")
            self.assertNotIn("decision", result)
            self.assertIn("still open", result["systemMessage"])
        self.assertIn("still open", self.run_cli("verify", success=False))
        self.assertFalse(json.loads(self.run_cli("state"))["verify"]["diagnosis_required"])
        self.assertIn("WrongResult", self.run_cli("verify", "--force", success=False))
        self.write("src/app.js", "wrong fix")
        self.assertEqual(self.hook("stop")["decision"], "block")
        self.write("src/app.js", "fixed")
        self.run_cli("verify")
        events = [json.loads(line)["event"] for line in Path(self.path(".sdlc/audit.log")).read_text().splitlines()]
        self.assertEqual(events.count("verify-fail"), 2)

    def test_malformed_verdict_goes_back_to_the_reviewer_once(self):
        self.setup_feature(plan=self.plan)
        bad = "Summary\n**READY FOR HUMAN REVIEW**"

        def stop(agent, text, **extra):
            return self.hook("subagent-stop", agent_type=agent, last_assistant_message=text, **extra)

        result = stop("ai-sdlc:sdlc-reviewer", bad)
        self.assertEqual(result["decision"], "block")
        self.assertIn("exactly one verdict", result["reason"])
        self.assertEqual(stop("ai-sdlc:sdlc-reviewer", bad, stop_hook_active=True), {})
        self.assertEqual(stop("Explore", bad), {})
        self.assertEqual(stop("sdlc-reviewer", "The helper is unused. No verdict yet."), {})
        result = stop("sdlc-test-reviewer", "SDLC TEST: task\nREADY FOR HUMAN REVIEW")
        self.assertIn("SDLC TEST DESIGN: task", result["reason"])
        state = json.loads(self.run_cli("state"))
        self.assertEqual((state["review"], state["test_design"], state["test_review"]), (None, None, None))
        self.assertEqual(stop("sdlc-reviewer", "Summary\nREADY FOR HUMAN REVIEW"), {})

    def test_high_risk_paths_are_opt_in_and_suggested_by_the_template(self):
        self.setup_feature(plan=self.plan.replace("src/app.js", "src/auth/login.js"))
        self.assertEqual(json.loads(self.run_cli("state"))["risk"], "normal")
        self.assertEqual(self.edit("src/auth/login.js"), "allow")
        template = json.loads((PLUGIN / "skills/init/config-template.json").read_text())
        self.assertIn("**/auth/**", template["high_risk_paths"])

    def test_plan_approved_before_the_contract_keeps_the_earlier_checks(self):
        self.start_fix([self.red], plan="# Plan\nChange src/auth/login.js.\n", high_risk_paths=["**/auth/**"])
        approvals = Path(self.path(self.folder + "approvals.json"))
        record = json.loads(approvals.read_text())
        self.assertEqual(record["plan"].pop("contract"), 2)
        approvals.write_text(json.dumps(record))
        state = json.loads(self.run_cli("state"))
        self.assertEqual((state["code_gate"], state["test_review_required"]), ("open", False))
        self.assertEqual((self.edit("src/app.js"), self.edit("src/auth/login.js")), ("allow", "allow"))
        self.write("src/app.js", "fixed")
        self.write("tests/regression.py", "# regression")
        self.assertIn("verification", self.run_cli("readiness", success=False).lower())
        self.run_cli("verify")
        self.commit_work()
        self.approve_reviews()
        report = json.loads(self.run_cli("readiness", "--json"))
        self.assertEqual((report["ready"], report["status"]), (True, "legacy"), report)
        self.assertIn("PR readiness: legacy (sdlc readiness)", self.run_cli("chat"))
        self.assertIn("before 0.17.2", report["notes"][0])
        self.assertEqual(self.bash("gh pr create --draft"), "allow")
        # CI has no earlier rules: an unfinished or unscoped plan fails there under any contract.
        ci = self.run_cli("readiness", "--ci", "--feature", "task", "--base", "HEAD^", success=False)
        for issue in ("Incomplete steps", "numbered plan steps", "Outside plan"):
            self.assertIn(issue, ci)
        # Approving the unchanged plan again adopts the current checks, in either client.
        adopted = self.codex("prompt", prompt="sdlc approve plan")["additionalContext"]
        self.assertIn("APPROVED", adopted)
        self.assertIn("current quality checks", adopted)
        self.assertEqual(json.loads(approvals.read_text())["plan"]["contract"], 2)
        self.assertIn("already approved", self.prompt("sdlc approve plan"))
        self.assertEqual(self.edit("src/app.js"), "deny")
        self.assertIn("baseline", self.run_cli("readiness", success=False))

    def test_session_without_a_selected_feature_cannot_publish_open_work(self):
        self.setup_feature(plan=self.plan)
        self.run_cli("new", "second")
        create = {"tool_name": "mcp__github__create_pull_request", "tool_input": {}}
        out = self.hook("pre-bash", session_id="fresh", tool_name="Bash",
                        tool_input={"command": "gh pr create --draft"})["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("sdlc feature", out["permissionDecisionReason"])
        self.assertEqual(self.codex("pre-tool", session_id="fresh", **create)["permissionDecision"], "deny")
        rc, output = self.cli("readiness", "--session", "fresh")
        self.assertEqual(rc, 1)
        self.assertIn("second, task open", output)
        self.hook("prompt", session_id="fresh", prompt="sdlc trivial readme typo")
        self.assertEqual(self.hook("pre-publish", session_id="fresh", **create), {})
        self.assertIn("not applicable", self.cli("readiness", "--session", "fresh")[1])

    def test_high_risk_checks_run_without_regular_verify_commands(self):
        self.write("sdlc.config.json", json.dumps({"verify": [], "high_risk_verify": ["echo Smoke; exit 1"]}))
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.write(self.folder + "spec.md", "## Acceptance criteria\n- AC1")
        self.prompt("sdlc approve spec")
        self.write(self.folder + "plan.md", self.plan.replace("routine", "elevated"))
        self.review("Artifact: docs/sdlc/task/plan.md\nREADY FOR HUMAN REVIEW", "sdlc-design-reviewer", "design")
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))
        self.assertIn("Smoke", self.run_cli("verify", success=False))
        self.assertEqual(self.hook("stop")["decision"], "block")
        checks = self.checks()
        self.assertEqual((checks["verification"], checks["baseline"], checks["steps"]), (False, False, False))
        self.assertEqual(json.loads(self.cli("readiness", "--json", "--session", SID)[1])["status"], "blocked")

    def test_rejected_report_voids_the_verdict_it_would_replace(self):
        self.setup_feature(plan=self.plan.replace("approval_level: routine", "test_review: required"))
        self.assertEqual(self.review("READY FOR HUMAN REVIEW")["verdict"], "ready")
        self.assertIsNone(self.review("One defect remains.\n**CHANGES REQUIRED**"))
        self.assertEqual(self.review("READY FOR HUMAN REVIEW", "sdlc-security-reviewer", "security")["verdict"],
                         "ready")
        self.assertIsNone(self.review("I have a question first.", "sdlc-security-reviewer", "review"))
        self.assertEqual(json.loads(self.run_cli("state"))["security"]["verdict"], "ready")
        design = "SDLC TEST DESIGN: task\nREADY FOR HUMAN REVIEW"
        self.assertEqual(self.review(design, "sdlc-test-reviewer", "test_design")["verdict"], "ready")
        self.assertIsNone(self.review("SDLC TEST: task\nCHANGES REQUIRED", "sdlc-test-reviewer", "test_design"))
        self.assertEqual(self.edit("src/app.js"), "deny")

        def codex_report(agent, text):
            self.codex("subagent-start", agent_id=agent)
            self.codex("subagent-stop", agent_id=agent, last_assistant_message=text)
            return json.loads(self.run_cli("state"))["review"]

        self.assertEqual(codex_report("a", "SDLC REVIEW: task\nREADY FOR HUMAN REVIEW")["verdict"], "ready")
        self.assertIsNone(codex_report("b", "SDLC REVIEW: task\nCHANGES REQUIRED."))

    def test_any_spelling_of_a_negative_verdict_voids_the_earlier_one(self):
        self.setup_feature(plan=self.plan)
        for verdict in ("Changes required", "**Changes required**", "changes  required."):
            self.assertEqual(self.review("READY FOR HUMAN REVIEW")["verdict"], "ready")
            self.assertIsNone(self.review("One defect remains.\n" + verdict), verdict)
            self.assertEqual(self.report("a", "SDLC REVIEW: task\nREADY FOR HUMAN REVIEW")["review"]["verdict"],
                             "ready")
            self.assertIsNone(self.report("b", "SDLC REVIEW: task\nOne defect remains.\n" + verdict)["review"],
                              verdict)
        self.assertEqual(self.bash("gh pr create --draft"), "deny")

    def test_codex_design_report_without_its_artifact_voids_the_earlier_one(self):
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.write(self.folder + "spec.md", "## Acceptance criteria\n- AC1")
        self.prompt("sdlc approve spec")
        self.write(self.folder + "plan.md", self.plan.replace("routine", "elevated"))
        ready = "SDLC DESIGN REVIEW: task\nArtifact: docs/sdlc/task/plan.md\nREADY FOR HUMAN REVIEW"
        self.assertEqual(self.report("a", ready)["design"]["verdict"], "ready")
        # A report on another artifact says nothing about this one.
        other = "SDLC DESIGN REVIEW: task\nArtifact: docs/sdlc/task/spec.md\nCHANGES REQUIRED"
        self.assertEqual(self.report("b", other)["design"]["verdict"], "ready")
        self.assertIsNone(self.report("c", "SDLC DESIGN REVIEW: task\nNo rollback.\nCHANGES REQUIRED")["design"])
        self.assertIn("design review", self.prompt("sdlc approve plan"))
        # The Markdown or the spaces around the path do not make it another artifact.
        for line in ("Artifact: docs/sdlc/task/plan.md  ", "Artifact: `docs/sdlc/task/plan.md`",
                     "**Artifact:** docs/sdlc/task/plan.md", "- artifact: ./docs/sdlc/task/plan.md",
                     "Artifact: the plan"):
            self.assertEqual(self.report("d", ready)["design"]["verdict"], "ready")
            negative = "SDLC DESIGN REVIEW: task\n%s\nNo rollback.\nCHANGES REQUIRED" % line
            self.assertIsNone(self.report("e", negative)["design"], line)
            self.assertIn("design review", self.prompt("sdlc approve plan"), line)
            # An approval still needs the exact line.
            self.assertIsNone(self.report("f", ready.replace("Artifact: docs/sdlc/task/plan.md", line))["design"],
                              line)
        self.assertEqual(self.report("d", ready)["design"]["verdict"], "ready")
        self.assertEqual(self.report("g", other.replace("docs/sdlc/task/spec.md", "`docs/sdlc/task/spec.md`"))
                         ["design"]["verdict"], "ready")
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))

    def test_claude_design_report_on_another_artifact_says_nothing_about_this_one(self):
        designer = "sdlc-design-reviewer"
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.write(self.folder + "spec.md", "## Acceptance criteria\n- AC1")
        self.prompt("sdlc approve spec")
        self.write(self.folder + "plan.md", self.plan.replace("routine", "elevated"))
        for line in ("Artifact: docs/sdlc/task/spec.md", "Artifact: `docs/sdlc/task/spec.md`",
                     "**Artifact:** docs/sdlc/task/spec.md  "):
            self.assertIsNone(self.review(line + "\nREADY FOR HUMAN REVIEW", designer, "design"), line)
        ready = self.review("Artifact: `docs/sdlc/task/plan.md`\nREADY FOR HUMAN REVIEW", designer, "design")
        self.assertEqual(ready["verdict"], "ready")
        for line in ("Artifact: `docs/sdlc/task/spec.md`", "Artifact: docs/sdlc/task/spec.md  "):
            kept = self.review(line + "\n**Changes required**", designer, "design")
            self.assertEqual(kept["verdict"], "ready", line)
        self.assertIsNone(self.review("Artifact: `docs/sdlc/task/plan.md`\n**Changes required**", designer,
                                      "design"))

    def test_report_with_a_second_verdict_line_is_not_recorded(self):
        self.setup_feature(plan=self.plan)
        for earlier in ("**CHANGES REQUIRED**", "Verdict: changes required", "## Changes required",
                        "- CHANGES REQUIRED.", "__Ready for human review__", "> Final verdict: **CHANGES REQUIRED**"):
            text = "Blocker: wrong price calculation.\n\n%s\n\nREADY FOR HUMAN REVIEW" % earlier
            self.assertEqual(self.review("READY FOR HUMAN REVIEW")["verdict"], "ready")
            self.reviewer("claude")
            out, state = self.reviewer("claude", text)
            self.assertEqual((out.get("decision"), state["review"]), ("block", None), earlier)
            self.assertEqual(self.bash("gh pr create --draft"), "deny")
            self.assertEqual(self.report("a", "SDLC REVIEW: task\nREADY FOR HUMAN REVIEW")["review"]["verdict"],
                             "ready")
            self.assertIsNone(self.report("b", "SDLC REVIEW: task\n" + text)["review"], earlier)
        # A sentence that mentions a verdict is not a verdict line.
        for sentence in ("No changes required.", "Changes required: none", "Status: no changes required"):
            self.assertEqual(self.review(sentence + "\nREADY FOR HUMAN REVIEW")["verdict"], "ready", sentence)

    def adopt_high_risk_plan(self, review):
        design = "Artifact: docs/sdlc/task/plan.md\nREADY FOR HUMAN REVIEW"
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.write(self.folder + "spec.md", "## Acceptance criteria\n- AC1")
        self.prompt("sdlc approve spec")
        self.write(self.folder + "plan.md", self.plan.replace("routine", "elevated"))
        self.review(design, "sdlc-design-reviewer", "design")
        self.assertIn("APPROVED", self.prompt("sdlc approve plan"))
        approvals = Path(self.path(self.folder + "approvals.json"))
        record = json.loads(approvals.read_text())
        del record["plan"]["contract"]
        approvals.write_text(json.dumps(record))
        # The earlier review read the plan before its approval, so it is not current.
        denied = self.prompt("sdlc approve plan")
        self.assertIn("Run the plan design review on the approved plan", denied)
        self.assertNotIn("APPROVED", denied)
        verdict = review(design)
        self.assertEqual((verdict["verdict"], verdict["current"]), ("ready", True))
        self.assertIn("current quality checks", self.prompt("sdlc approve plan"))
        self.assertEqual(json.loads(approvals.read_text())["plan"]["contract"], 2)
        # Once the plan follows the current checks, no design review is pending.
        self.assertIsNone(json.loads(self.run_cli("state"))["design"])

    def test_high_risk_plan_adopts_the_checks_after_a_new_design_review(self):
        self.adopt_high_risk_plan(lambda text: self.review(text, "sdlc-design-reviewer", "design"))

    def test_high_risk_plan_adopts_the_checks_after_a_new_codex_design_review(self):
        self.adopt_high_risk_plan(lambda text: self.report("a", "SDLC DESIGN REVIEW: task\n" + text)["design"])

    def test_report_on_an_earlier_state_cannot_void_a_newer_verdict(self):
        self.setup_feature(plan=self.plan)
        self.codex("subagent-start", agent_id="older")
        self.write("src/app.js", "changed after the first reviewer started")
        self.assertEqual(self.report("newer", "SDLC REVIEW: task\nREADY FOR HUMAN REVIEW")["review"]["verdict"],
                         "ready")
        for text in ("SDLC REVIEW: task\n**CHANGES REQUIRED**", "SDLC REVIEW: task\nCHANGES REQUIRED"):
            review = self.report("older", text, start=False)["review"]
            self.assertEqual((review["verdict"], review["current"]), ("ready", True), text)
            self.codex("subagent-start", agent_id="older")
            self.write("src/app.js", "changed again " + text)
            self.report("newer", "SDLC REVIEW: task\nREADY FOR HUMAN REVIEW")
        # A reviewer of the same state still voids it.
        self.assertIsNone(self.report("same", "SDLC REVIEW: task\n**CHANGES REQUIRED**")["review"])

    def reviewer(self, agent_id, text=None, agent="ai-sdlc:sdlc-reviewer", **extra):
        """A Claude Code reviewer: its dispatch, or with a text its report and the state after it."""
        if text is None:
            return self.hook("subagent-start", agent_id=agent_id, agent_type=agent)
        out = self.hook("subagent-stop", agent_id=agent_id, agent_type=agent, last_assistant_message=text, **extra)
        return out, json.loads(self.run_cli("state"))

    def test_claude_review_counts_for_the_state_its_reviewer_started_from(self):
        self.setup_feature(plan=self.plan)
        snapshots = Path(self.path(".sdlc/reviewers"))
        self.reviewer("other", agent="Explore")
        self.assertFalse(snapshots.exists())
        # The code changed while the reviewer ran: its READY says nothing about this code.
        self.reviewer("old")
        self.write("src/app.js", "changed while the reviewer ran")
        out, state = self.reviewer("old", "READY FOR HUMAN REVIEW")
        self.assertIn("Run the review again", out["systemMessage"])
        self.assertIsNone(state["review"])
        self.assertIn('"review-stale"', Path(self.path(".sdlc/audit.log")).read_text())
        # A late report of an earlier state cannot void a newer verdict either.
        self.reviewer("old")
        self.write("src/app.js", "changed again")
        self.reviewer("new")
        self.assertEqual(self.reviewer("new", "READY FOR HUMAN REVIEW")[1]["review"]["verdict"], "ready")
        out, state = self.reviewer("old", "**CHANGES REQUIRED**")
        self.assertNotIn("decision", out)
        self.assertEqual((state["review"]["verdict"], state["review"]["current"]), ("ready", True))
        # A reviewer of the same state still voids it, and its snapshot waits for the correction.
        self.reviewer("same")
        out, state = self.reviewer("same", "**CHANGES REQUIRED**")
        self.assertEqual(out["decision"], "block")
        self.assertIsNone(state["review"])
        self.write("src/app.js", "changed before the corrected report")
        out, state = self.reviewer("same", "READY FOR HUMAN REVIEW", stop_hook_active=True)
        self.assertIn("systemMessage", out)
        self.assertIsNone(state["review"])
        # Without a recorded start the report counts for the state at its end, as before.
        self.assertEqual(self.reviewer("unknown", "READY FOR HUMAN REVIEW")[1]["review"]["verdict"], "ready")

    def handback(self, agent_id, text, agent="ai-sdlc:sdlc-reviewer"):
        """A Claude Code reviewer in auto mode hands its report back before it stops."""
        out = self.hook("post-tool", tool_name="SubagentHandback", agent_id=agent_id, agent_type=agent,
                        tool_input={"message": text}, tool_response={})
        return out, json.loads(self.run_cli("state"))

    def test_claude_handback_counts_for_the_state_its_reviewer_started_from(self):
        self.setup_feature(plan=self.plan)
        self.reviewer("old")
        self.write("src/app.js", "changed while the reviewer ran")
        out, state = self.handback("old", "READY FOR HUMAN REVIEW")
        self.assertIn("Run the review again", out["systemMessage"])
        self.assertIsNone(state["review"])
        self.assertEqual(self.bash("gh pr create --draft"), "deny")
        # The closing note after the handback is not a report.
        self.assertEqual(self.reviewer("old", "The report is delivered."), ({}, state))
        # The same report delivered again, by either event, is still a report on the earlier state.
        for _ in range(2):
            out, state = self.reviewer("old", "READY FOR HUMAN REVIEW")
            self.assertIn("systemMessage", out)
            self.assertIsNone(state["review"])
        self.assertIsNone(self.handback("old", "READY FOR HUMAN REVIEW")[1]["review"])
        self.assertEqual(Path(self.path(".sdlc/audit.log")).read_text().count('"review-stale"'), 4)
        # A reviewer of the current state corrects a wrong verdict form in the same run.
        self.reviewer("new")
        out, state = self.handback("new", "One defect.\n**CHANGES REQUIRED**")
        self.assertIn("exactly one verdict line", out["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(state["review"])
        review = self.handback("new", "One defect.\nCHANGES REQUIRED")[1]["review"]
        self.assertEqual((review["verdict"], review["current"]), ("changes", True))
        self.assertEqual(self.reviewer("new", "The report is delivered.")[1]["review"], review)
        # Auto mode can deliver the same report by both events: it is recorded once.
        self.assertEqual(self.reviewer("new", "One defect.\nCHANGES REQUIRED")[1]["review"], review)
        self.assertEqual(Path(self.path(".sdlc/audit.log")).read_text().count('"event": "review"'), 1)
        # Another agent's handback is not a review.
        self.assertEqual(self.handback("x", "READY FOR HUMAN REVIEW", "Explore")[1]["review"], review)

    def test_start_snapshot_outlives_its_report_for_a_week(self):
        self.setup_feature(plan=self.plan)
        snapshots = Path(self.path(".sdlc/reviewers"))
        self.reviewer("first")
        self.assertEqual(self.reviewer("first", "READY FOR HUMAN REVIEW")[1]["review"]["verdict"], "ready")
        first = list(snapshots.iterdir())
        self.assertEqual(len(first), 1)
        self.reviewer("second")
        self.assertEqual(len(list(snapshots.iterdir())), 2)
        old = time.time() - 8 * 24 * 3600
        os.utime(first[0], (old, old))
        self.reviewer("third")
        self.assertNotIn(first[0], list(snapshots.iterdir()))
        self.assertEqual(len(list(snapshots.iterdir())), 2)

    def test_claude_design_review_counts_for_the_text_its_reviewer_read(self):
        designer = "ai-sdlc:sdlc-design-reviewer"
        ready = "Artifact: docs/sdlc/task/plan.md\nREADY FOR HUMAN REVIEW"
        self.run_cli("new", "task")
        self.prompt("sdlc approve intent")
        self.reviewer("early", agent=designer)
        self.prompt("sdlc skip spec small")
        self.write(self.folder + "plan.md", self.plan)
        # Started before the plan existed: the mark alone keeps the late report out.
        self.assertIsNone(self.reviewer("early", ready, designer)[1]["design"])
        self.reviewer("first", agent=designer)
        self.write(self.folder + "plan.md", self.plan + "\nA step the reviewer never read.\n")
        out, state = self.reviewer("first", ready, designer)
        self.assertIn("systemMessage", out)
        self.assertIsNone(state["design"])
        self.reviewer("second", agent=designer)
        design = self.reviewer("second", ready, designer)[1]["design"]
        self.assertEqual((design["verdict"], design["current"]), ("ready", True))

    def test_status_and_readiness_count_the_same_steps(self):
        self.start_fix([self.red])
        self.reproduce_and_lock()
        self.write("src/app.js", "fixed")
        self.run_cli("step", "3")
        log = Path(self.path(self.folder + "progress.md"))
        log.write_text(log.read_text().replace("Step 1: reproduced", "Step 1: verified")
                       .replace("Step 3: verified", "Step 3: reproduced"))
        state = json.loads(self.run_cli("state"))
        self.assertEqual(state["progress"], {"done": 1, "total": 3})
        self.assertEqual(state["progress"], state["readiness"]["progress"])
        self.assertEqual(self.panel()["progress"], state["progress"])
        self.assertIn("Plan progress: 1/3 steps", self.run_cli("chat"))

    def test_updating_an_existing_request_is_not_the_feature_pr(self):
        self.setup_feature(plan=self.plan)
        reply = {"web_url": "https://gitlab.example/group/app/merge_requests/7"}
        save = "mcp__GitLab__save_merge_request"
        self.hook("post-tool", tool_name=save, tool_input={"iid": 7}, tool_response=reply)
        self.hook("post-tool", tool_name=save + "_review", tool_input={}, tool_response=reply)
        self.assertIsNone(json.loads(self.run_cli("state"))["pr"])
        self.hook("post-tool", tool_name=save, tool_input={"title": "Task"}, tool_response=reply)
        self.assertEqual(json.loads(self.run_cli("state"))["pr"]["url"], reply["web_url"])

    def test_ci_requires_each_step_result_to_match_its_step(self):
        self.start_fix([self.red])
        self.reproduce_and_lock()
        self.write("src/app.js", "fixed")
        self.run_cli("step", "3")
        self.commit_work()
        ci = ("readiness", "--ci", "--feature", "task", "--base", "HEAD^")
        self.assertIn("passed", self.run_cli(*ci))
        log = Path(self.path(self.folder + "progress.md"))
        log.write_text(log.read_text().replace("Step 1: reproduced", "Step 1: verified")
                       .replace("Step 3: verified", "Step 3: reproduced"))
        self.commit_work()
        report = self.run_cli(*ci, success=False)
        self.assertIn("Steps 1/3", report)
        self.assertIn("must pass the configured checks", report)
