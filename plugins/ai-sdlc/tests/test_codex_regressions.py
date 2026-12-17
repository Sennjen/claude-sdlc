"""Regression cases for Codex approval, review and verification flows."""
from pathlib import Path
import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import codex_ui
import sdlc
import test_codex


class CodexRegressions(unittest.TestCase):
    # Reuse the adapter harness without importing the project's test cases.
    setUp = test_codex.CodexHookTest.setUp
    tearDown = test_codex.CodexHookTest.tearDown
    path = test_codex.CodexHookTest.path
    write = test_codex.CodexHookTest.write
    cli = test_codex.CodexHookTest.cli
    hook = test_codex.CodexHookTest.hook
    prompt = test_codex.CodexHookTest.prompt
    to_build = test_codex.CodexHookTest.to_build
    reviewer_report = test_codex.CodexHookTest.reviewer_report
    decision = test_codex.CodexHookTest.decision
    patch = test_codex.CodexHookTest.patch
    state = test_codex.CodexHookTest.state

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", self.root, *args], check=True, text=True, capture_output=True
        ).stdout.strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "Checkpoint in disposable test repository")

    def test_stop_verifies_a_first_change_committed_before_stop(self):
        self.git("checkout", "-qb", "feat/committed")
        self.to_build()
        self.write("src/app.js", "console.log(2)\n")
        patch = "*** Begin Patch\n*** Update File: src/app.js\n@@\n-console.log(1)\n+console.log(2)\n*** End Patch"
        self.hook("post-tool", tool_name="apply_patch", tool_input={"command": patch})
        self.write("FAIL", "The fixture verification command must fail.\n")
        self.commit()
        self.assertEqual(self.git("status", "--porcelain"), "")
        result = self.hook("stop")
        self.assertEqual(result.get("decision"), "block", result)

    def test_explicit_approval_cannot_silently_target_another_chat(self):
        self.cli("new", "feat-a")
        self.prompt("sdlc feature feat-a")
        self.cli("new", "feat-b")
        self.hook("prompt", session_id="second-chat", prompt="sdlc feature feat-b")
        self.prompt("sdlc approve intent")
        self.assertNotIn("intent", sdlc.Project(self.root).approvals("feat-b"))
        self.assertIn("intent", sdlc.Project(self.root).approvals("feat-a"))
        self.assertEqual(self.state()["active"], "feat-a")
        other = self.cli("state", "--session", "second-chat")
        self.assertEqual(json.loads(other[1])["active"], "feat-b")
        ambiguous = self.hook("prompt", session_id="unassigned", prompt="sdlc approve intent")
        self.assertIn("no active feature", ambiguous["hookSpecificOutput"]["additionalContext"])

    def test_patch_and_pr_use_their_own_chat(self):
        self.to_build()
        self.cli("new", "feat-b", "--session", "other")
        self.hook("prompt", session_id="other", prompt="sdlc feature feat-b")
        change = {"command": "*** Begin Patch\n*** Add File: src/new.js\n+x\n*** End Patch"}
        self.assertEqual(self.decision("apply_patch", change, session_id="other"), "deny")
        self.assertEqual(self.decision("apply_patch", change), "allow")
        self.hook("post-tool", tool_name="Bash", tool_input={"command": "gh pr create"},
                  tool_response="https://github.com/acme/test/pull/42")
        self.assertTrue(self.state()["pr"])
        self.assertIsNone(json.loads(self.cli("state", "--session", "other")[1])["pr"])

    def test_rejects_typed_approval_after_a_document_changed(self):
        self.cli("new", "feat-a")
        self.prompt("sdlc status")
        self.write("docs/sdlc/feat-a/intent.md", "# Edited elsewhere\n")
        self.assertIn("document changed", self.prompt("sdlc approve intent"))
        self.assertEqual(self.state()["stage_state"], "draft")
        self.assertIn("APPROVED intent", self.prompt("sdlc approve intent"))

    def test_locked_or_invalid_messages_cannot_mutate_state(self):
        self.cli("new", "feat-a")
        self.cli("lock-tests")
        self.prompt("sdlc status")
        state, token = codex_ui.view(sdlc.Project(self.root), test_codex.SID)
        action = next(a["prompt"] for a in codex_ui.actions(state, token, test_codex.SID)
                      if a["id"] == "approve-intent")
        for text in ("sdlc unlock tests please", "sdlc done later", "sdlc feature other please",
                     "sdlc trivial\nCan you explain?", action + "\nWhat does this do?",
                     "sdlc\napprove intent", "> sdlc approve intent"):
            self.prompt(text)
        current = self.state()
        self.assertEqual((current["active"], current["stage_state"]), ("feat-a", "draft"))
        self.assertTrue(current["tests_locked"])
        self.assertFalse(current["fasttrack"])

    def test_wrapped_status_and_card_actions_use_the_same_parser(self):
        self.cli("new", "feat-a")
        wrapper = "<system-reminder>Client note</system-reminder>\n"
        self.assertIn("status only", self.prompt(wrapper + "sdlc status"))
        state, token = codex_ui.view(sdlc.Project(self.root), test_codex.SID)
        action = codex_ui.actions(state, token, test_codex.SID)[0]["prompt"]
        self.assertIn("APPROVED", self.prompt(wrapper + action))

    def test_command_in_a_multiline_question_does_not_approve(self):
        self.cli("new", "feat-a")
        self.prompt("sdlc approve intent\nWhat does the line above do? Please explain only.")
        self.assertNotIn("intent", sdlc.Project(self.root).approvals("feat-a"))

    def test_unlock_requires_the_exact_object(self):
        self.cli("lock-tests")
        self.prompt("sdlc unlock what?")
        self.assertTrue(self.state()["tests_locked"])

    def test_skipping_a_changed_spec_cannot_restore_an_old_plan(self):
        self.to_build()
        self.write("docs/sdlc/feat-a/spec.md", "# Revised requirements\n")
        self.assertEqual(self.state()["code_gate"], "closed")
        self.prompt("sdlc skip spec small change")
        self.assertEqual(self.state()["code_gate"], "closed")
        self.assertNotIn("plan", sdlc.Project(self.root).approvals("feat-a"))
        self.hook("stop")
        self.prompt("sdlc approve plan")
        self.prompt("sdlc skip spec repeated")
        self.assertEqual(self.state()["code_gate"], "open")

    def test_old_review_does_not_cover_new_approved_requirements(self):
        self.to_build()
        self.write("src/app.js", "console.log(2)\n")
        self.commit()
        self.reviewer_report("SDLC REVIEW: feat-a\nREADY FOR HUMAN REVIEW")
        self.assertTrue(self.state()["review"]["current"])
        self.write("docs/sdlc/feat-a/plan.md", "# Revised plan with new acceptance tests\n")
        self.hook("stop")
        self.assertIn("APPROVED plan", self.prompt("sdlc approve plan"))
        self.assertEqual(self.state()["code_gate"], "open")
        review = self.state()["review"]
        self.assertFalse(review and review["current"], review)

    def test_changed_code_invalidates_a_card_even_if_base_moves(self):
        self.git("branch", "-m", "trunk")
        self.cli("new", "feat-a")
        self.prompt("sdlc status")
        state, token = codex_ui.view(sdlc.Project(self.root), test_codex.SID)
        actions = codex_ui.actions(state, token, test_codex.SID)
        old = next(a["prompt"] for a in actions if a["id"] == "approve-intent")
        # A separate human commit moves HEAD in a repo without a known upstream.
        self.write("src/app.js", "console.log(3)\n")
        self.commit()
        self.prompt(old)
        self.assertNotIn("intent", sdlc.Project(self.root).approvals("feat-a"))

    def test_invalid_configuration_must_surface_a_diagnostic(self):
        self.to_build()
        self.write("sdlc.config.json", '{"verify": [')
        self.write("src/app.js", "console.log(2)\n")
        result = self.hook("stop", expect_error=True)
        self.assertTrue(result.get("systemMessage") or result.get("reason"), result)

    def test_invalid_config_blocks_edits_and_surfaces_the_field(self):
        for invalid, problem in (([], "object"), ({"verify": "true"}, "verify"),
                                 ({"verify": [""]}, "verify"), ({"verify_timeout_sec": False}, "timeout"),
                                 ({"test_paths": [42]}, "test_paths"), ({"artifacts_dir": ".."}, "artifacts_dir"),
                                 ({"gated_commands": ["("]}, "sdlc.config.json")):
            with self.subTest(invalid=invalid):
                self.write("sdlc.config.json", json.dumps(invalid))
                decision = self.hook("pre-tool", tool_name="apply_patch", tool_input={})["hookSpecificOutput"]
                self.assertEqual(decision["permissionDecision"], "deny")
                self.assertIn(problem, decision["permissionDecisionReason"])
                self.assertNotEqual(self.cli("state")[0], 0)
        self.write("sdlc.config.json", "{}")
        self.assertTrue(self.state()["enabled"])

    def test_verify_cli_and_stop_share_one_result_until_inputs_change(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["echo pass >> .sdlc/count", "echo success"]}))
        self.prompt("start")
        self.write("src/app.js", "changed\n")
        args = ("verify", "--session", test_codex.SID)
        self.assertIn("success", self.cli(*args)[1])
        self.assertTrue(self.state()["verify"]["current"])
        self.commit()
        self.assertEqual(self.hook("stop"), {})
        self.assertIn("Already verified", self.cli(*args)[1])
        count = Path(self.path(".sdlc/count"))
        self.assertEqual(count.read_text(), "pass\n")
        self.assertEqual(self.cli(*args, "--force")[0], 0)
        self.assertEqual(count.read_text(), "pass\npass\n")
        self.write("sdlc.config.json", json.dumps({"verify": ["false"]}))
        self.assertFalse(self.state()["verify"]["current"])
        self.assertEqual(self.hook("stop")["decision"], "block")
        self.assertFalse(self.state()["verify"]["last"]["ok"])
        self.assertNotEqual(self.cli(*args)[0], 0)
        self.assertIn("still failing", self.hook("stop")["systemMessage"])

    def test_inputs_changing_during_a_check_cannot_be_marked_verified(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["echo generated > src/generated.js"]}))
        self.prompt("start")
        self.write("src/app.js", "changed\n")
        self.assertIn("Inputs changed", self.hook("stop")["reason"])
        self.assertFalse(self.state()["verify"]["current"])
        self.assertIn("passed", self.hook("stop")["systemMessage"])

    def test_baseline_preserves_existing_changes_and_ignores_docs(self):
        self.write("src/app.js", "user edit\n")
        self.prompt("start")
        self.write("docs/notes.md", "# WIP")
        self.commit()
        self.assertEqual(self.hook("stop"), {})
        self.write("src/app.js", "unverified change\n")
        self.commit()
        self.assertIn("passed", self.hook("stop")["systemMessage"])

    def test_guarded_actions_remain_valid_if_identical_bytes_are_committed(self):
        self.cli("new", "feat-a")
        self.prompt("sdlc status")
        self.write("src/app.js", "work\n")
        p = sdlc.Project(self.root)
        _, before = codex_ui.view(p, test_codex.SID)
        self.commit()
        _, after = codex_ui.view(p, test_codex.SID)
        self.assertEqual(before, after)

    def test_new_file_in_a_nested_project_triggers_verification(self):
        self.write("packages/one/sdlc.config.json", json.dumps({"verify": ["false"]}))
        self.commit()
        nested = self.path("packages/one")
        self.hook("prompt", cwd=nested, prompt="sdlc trivial copy")
        self.write("packages/two/src/labels.js", "sibling\n")
        self.assertEqual(self.hook("stop", cwd=nested), {})
        self.write("packages/one/src/labels.js", "export const title = 'Example'\n")
        command = "*** Begin Patch\n*** Add File: src/labels.js\n+export const title = 'Example'\n*** End Patch"
        self.hook("post-tool", cwd=nested, tool_name="apply_patch", tool_input={"command": command})
        result = self.hook("stop", cwd=nested)
        self.assertEqual(result.get("decision"), "block", result)

    def test_malformed_cli_arguments_do_not_lock_or_verify(self):
        for args in (("lock-tests", "why"), ("verify", "--session", "--force"),
                     ("verify", "--session", ""), ("state", "other")):
            self.assertEqual(self.cli(*args)[0], 2)
        self.assertFalse(self.state()["tests_locked"])
        self.assertIsNone(self.state()["verify"]["last"])

    def test_no_blind_approval_in_an_unassigned_session(self):
        self.cli("new", "feat-a", "--session", "other")
        self.assertIn("not shown", self.prompt("sdlc approve intent"))
        self.assertEqual(self.state()["stage_state"], "draft")
        self.assertIn("APPROVED intent", self.prompt("sdlc approve intent"))

    def test_new_selects_the_feature_in_a_new_chat(self):
        self.cli("new", "feat-a", "--session", test_codex.SID)
        self.cli("new", "feat-b", "--session", "new-chat")
        self.assertEqual(self.state()["active"], "feat-a")
        self.assertEqual(json.loads(self.cli("state", "--session", "new-chat")[1])["active"], "feat-b")

    def test_concurrent_approvals_record_one_transition(self):
        self.cli("new", "feat-a")
        for sid in ("one", "two"):
            self.hook("prompt", session_id=sid, prompt="sdlc status")
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda sid: self.hook("prompt", session_id=sid, prompt="sdlc approve intent"),
                          ["one", "two"]))
        log = Path(self.path(".sdlc/audit.log")).read_text().splitlines()
        self.assertEqual([json.loads(line)["event"] for line in log].count("approve"), 1)

    def test_concurrent_stop_and_explicit_verification_run_once(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["echo pass >> .sdlc/count"]}))
        self.prompt("begin")
        self.write("src/app.js", "changed\n")
        with ThreadPoolExecutor(max_workers=2) as pool:
            check = pool.submit(self.cli, "verify", "--session", test_codex.SID)
            stop = pool.submit(self.hook, "stop")
            self.assertEqual(check.result()[0], 0)
            self.assertNotIn("decision", stop.result())
        self.assertEqual(Path(self.path(".sdlc/count")).read_text(), "pass\n")
        self.assertTrue(self.state()["verify"]["current"])

    def test_config_error_allows_diagnosis_and_recovers(self):
        self.write("sdlc.config.json", "{")
        self.assertEqual(self.decision("Bash", {"command": "cat sdlc.config.json"}), "allow")
        self.assertEqual(self.decision("Bash", {"command": "echo x > app.py"}), "deny")
        self.write("sdlc.config.json", '{"artifacts_dir": "./docs/sdlc/"}')
        self.assertEqual(self.cli("new", "fixed")[0], 0)
        self.assertEqual(self.state()["artifact"], "docs/sdlc/fixed/intent.md")

    def test_audit_does_not_store_shell_arguments_or_check_output(self):
        self.write("sdlc.config.json", json.dumps({"verify": ["echo secret-check && false"]}))
        self.prompt("begin")
        self.assertEqual(self.decision("Bash", {"command": "npm publish --token secret-arg"}), "deny")
        self.write("src/app.js", "changed\n")
        self.assertIn("secret-check", self.hook("stop")["reason"])
        for path in Path(self.path(".sdlc")).rglob("*"):
            if path.is_file():
                self.assertNotIn("secret-", path.read_text())


if __name__ == "__main__":
    unittest.main()
