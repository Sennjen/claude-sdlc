"""A Codex chat can name a task whose uncommitted documents live in a linked checkout."""
import json
import os
from pathlib import Path
import sys
import unittest

import test_codex
from test_hooks import sh

sys.path.insert(0, str(test_codex.PLUGIN / "scripts"))
import codex_panel
import sdlc

SID = test_codex.SID


class WorktreeTest(unittest.TestCase):
    setUp = test_codex.CodexHookTest.setUp
    tearDown = test_codex.CodexHookTest.tearDown
    path = test_codex.CodexHookTest.path
    write = test_codex.CodexHookTest.write
    cli = test_codex.CodexHookTest.cli
    hook = test_codex.CodexHookTest.hook
    prompt = test_codex.CodexHookTest.prompt
    decision = test_codex.CodexHookTest.decision
    patch = test_codex.CodexHookTest.patch

    def linked(self, branch="feature/schedule", folder="linked checkout"):
        root = Path(self.root, ".claude/worktrees", folder)
        sh(self.root, "git", "worktree", "add", "-q", "-b", branch, str(root))
        (root / "sdlc.config.json").write_text(json.dumps({
            "artifacts_dir": "requirements", "verify": ["touch SHOULD_NOT_RUN"]}))
        p = sdlc.Project(str(root))
        (root / "AGENTS.md").write_text("Shared policy")
        (root / "CLAUDE.md").symlink_to("AGENTS.md")
        docs = Path(p.fdir("schedule"))
        docs.mkdir(parents=True)
        for stage in sdlc.STAGES:
            (docs / (stage + ".md")).write_text("# " + stage)
        p.save_approvals("schedule", {s: {"sha256": sdlc.sha256_file(docs / (s + ".md")),
                                          "by": "PRIVATE_NAME"} for s in ("intent", "spec")})
        p.set_feature_value("schedule", "design", {"stage": "plan", "verdict": "ready", "sha256": "old"})
        # A preview must not inherit another checkout's active feature or privileged session.
        p.save_session(SID, {"active": "wrong", "fasttrack": True})
        return p

    def widget(self):
        rc, text = self.cli("chat", "--widget", "--language", "uk", "--session", SID)
        self.assertEqual(rc, 0)
        return text

    def test_existing_chat_and_new_selection_show_actual_draft_without_local_actions(self):
        other = self.linked()
        local = sdlc.Project(self.root)
        local.set_active("schedule", SID)
        self.cli("lock-tests")
        for message in ("continue", "sdlc feature schedule"):
            context = self.prompt(message)
            self.assertIn("feature/schedule", context)
            self.assertIn("Plan", context)
            for wrong in ("sdlc new schedule", "write intent.md", "intent=missing", "schedule · Intent"):
                self.assertNotIn(wrong, context)
        self.assertNotIn("shown", local.session(SID))
        self.assertEqual(local.current_stage("schedule"), ("intent", "missing"))
        state = codex_panel.project_state(Path(self.root), SID)
        self.assertEqual((state["gate"], state["locked"]), ("closed", True))
        self.assertEqual(state["stage"], "plan")
        self.assertEqual(state["stages"], {"intent": "approved", "spec": "approved", "plan": "draft"})
        self.assertEqual(state["design"], "stale")
        widget = self.widget()
        for text in ("feature/schedule", "Лише перегляд", "› План", "✓ Задум", "✓ Специфікація",
                     "plan.md · чернетка", "застаріло", "заблоковано"):
            self.assertIn(text, widget)
        for hidden in ("PRIVATE_NAME", "SHOULD_NOT_RUN", self.root, "wrong", "немає", "data-prompt"):
            self.assertNotIn(hidden, widget + json.dumps(state))
        for flags in ([], ["--text"], ["--html"]):
            rc, rendered = self.cli("chat", "--session", SID, *flags)
            self.assertEqual(rc, 0)
            for text in ("feature/schedule", "approved", "draft", "Read-only"):
                self.assertIn(text, rendered)
            for action in ("write-intent", "approve-plan", "unlock-tests", "close-feature"):
                self.assertNotIn(action, rendered)
        before = other.approvals("schedule")
        self.prompt("sdlc approve plan")
        self.prompt("sdlc done")
        self.assertFalse(Path(local.fdir("schedule")).exists())
        self.assertEqual(before, other.approvals("schedule"))
        self.assertFalse(Path(other.root, "SHOULD_NOT_RUN").exists())

    def test_remote_build_never_opens_local_gate_and_local_documents_win(self):
        other = self.linked()
        approved = other.approvals("schedule")
        approved["plan"] = {"sha256": sdlc.sha256_file(Path(other.fdir("schedule"), "plan.md"))}
        other.save_approvals("schedule", approved)
        self.prompt("sdlc feature schedule")
        self.assertIn("› Реалізація", self.widget())
        self.assertEqual(self.patch("*** Add File: src/new.js\n+new\n"), "deny")
        self.write("docs/sdlc/schedule/intent.md", "Local draft")
        self.assertNotIn("feature/schedule", self.widget())
        self.assertIn("› Задум", self.widget())
        self.assertIn("approve-intent", self.cli("chat", "--session", SID)[1])

    def test_preview_follows_changes_without_importing_session_state(self):
        other = self.linked()
        self.prompt("sdlc feature schedule")
        plan = Path(other.fdir("schedule"), "plan.md")
        other.set_feature_value("schedule", "design", {
            "stage": "plan", "verdict": "ready", "sha256": sdlc.sha256_file(plan),
            "inputs": sdlc.review_inputs(other, "schedule", "plan")})
        self.assertIn("готово", self.widget())
        plan.write_text("New draft")
        self.assertIn("застаріло", self.widget())
        Path(other.fdir("schedule"), "spec.md").write_text("New spec")
        self.assertIn("› Специфікація", self.widget())
        self.assertNotIn("shown", sdlc.Project(self.root).session(SID))

    def test_ambiguous_feature_is_not_guessed(self):
        self.linked()
        self.linked("second", "second")
        self.assertIn("multiple worktrees", self.prompt("sdlc feature schedule"))
        widget = self.widget()
        self.assertIn("кількох робочих копіях", widget)
        self.assertNotIn('aria-current="step"', widget)
        self.assertNotIn("feature/schedule", widget)
        self.assertNotIn("write-intent", self.cli("chat", "--session", SID)[1])

    def test_closed_feature_and_old_card_cannot_start_a_duplicate(self):
        self.prompt("sdlc feature schedule")
        card = self.cli("chat", "--session", SID)[1]
        old = next(line for line in card.splitlines() if "sdlc ui write-intent" in line)
        prompt = json.loads(old.split("prompt=", 1)[1].removesuffix("}"))
        other = self.linked()
        self.assertIn("stale", self.prompt(prompt))
        other.save_approvals("schedule", {"done": {"by": "PRIVATE_NAME"}})
        widget = self.widget()
        self.assertIn("Задачу закрито", widget)
        self.assertNotIn("PRIVATE_NAME", widget)
        self.assertNotIn('aria-current="step"', widget)
        self.assertFalse(Path(self.path("docs/sdlc/schedule")).exists())

    def test_nested_project_requires_same_relative_path_in_other_checkout(self):
        other = self.linked()
        self.write("service/sdlc.config.json", "{}")
        root = Path(self.root, "service")
        sdlc.Project(str(root)).set_active("schedule", SID)
        self.assertNotIn("notice", codex_panel.project_state(root, SID))
        nested = Path(other.root, "service")
        (nested / "docs/sdlc/schedule").mkdir(parents=True)
        (nested / "sdlc.config.json").write_text("{}")
        (nested / "docs/sdlc/schedule/intent.md").write_text("Nested task")
        state = codex_panel.project_state(root, SID)
        self.assertEqual(state["source"], "feature/schedule")
        self.assertEqual(state["stages"]["intent"], "draft")

    def test_unreadable_approvals_do_not_turn_a_preview_into_a_new_draft(self):
        other = self.linked()
        Path(other.fdir("schedule"), "approvals.json").write_text("{")
        self.prompt("sdlc feature schedule")
        widget = self.widget()
        self.assertIn("Не вдалося прочитати документи", widget)
        self.assertNotIn('aria-current="step"', widget)
        self.assertNotIn("write-intent", self.cli("chat", "--session", SID)[1])

    def test_new_feature_and_unrelated_paths_are_not_previews(self):
        other = self.linked()
        self.write("unregistered/requirements/schedule/intent.md", "Unrelated")
        intent = Path(other.fdir("schedule"), "intent.md")
        intent.unlink()
        os.symlink(self.path("unregistered/requirements/schedule/intent.md"), intent)
        self.prompt("sdlc feature schedule")
        self.assertNotIn("feature/schedule", self.widget())
        self.prompt("sdlc feature fresh")
        self.assertIn("write-intent", self.cli("chat", "--session", SID)[1])
        self.assertEqual(self.cli("new", "fresh", "--session", SID)[0], 0)
        self.assertIn("чернетка", self.widget())
