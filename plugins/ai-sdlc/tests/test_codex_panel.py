"""Exercise the inline widget and the optional live panel against disposable checkouts."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import date
import http.client
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import test_codex

sys.path.insert(0, str(test_codex.PLUGIN / "scripts"))
import codex_panel as panel
import sdlc
import sdlc_doctor as doctor

SID = test_codex.SID


class PanelTest(unittest.TestCase):
    setUp = test_codex.CodexHookTest.setUp
    tearDown = test_codex.CodexHookTest.tearDown
    path = test_codex.CodexHookTest.path
    write = test_codex.CodexHookTest.write
    cli = test_codex.CodexHookTest.cli
    hook = test_codex.CodexHookTest.hook
    prompt = test_codex.CodexHookTest.prompt
    to_build = test_codex.CodexHookTest.to_build
    reviewer_report = test_codex.CodexHookTest.reviewer_report

    def snapshot(self, sid=SID):
        return panel.project_state(Path(self.root), sid)

    def serve(self, client=None):
        server = panel.Panel(Path(self.root), SID, None, "uk")
        self.addCleanup(server.server_close)
        if client:
            server.client, server.client_due = client, float("inf")
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        return server

    def test_explicit_panel_prompt_does_not_replace_chat_status_or_approve(self):
        self.cli("new", "feat-a", "--session", SID)
        for command in ("sdlc panel", "$ai-sdlc:status panel"):
            context = self.prompt(command)
            self.assertIn("panel --session " + SID, context)
            self.assertNotIn("Unknown command", context)
            self.assertNotIn("chat --session", context)
            self.assertEqual(self.snapshot()["stages"]["intent"], "draft")
        for command in ("sdlc status", "$ai-sdlc:status", "sdlc ui refresh"):
            context = self.prompt(command)
            self.assertIn("chat --session " + SID, context)
            self.assertNotIn("[SDLC panel]", context)
        self.assertNotIn("[SDLC panel]", self.prompt("Example\nsdlc panel"))
        self.assertEqual(self.cli("panel", "--session", "../bad")[0], 2)
        self.assertEqual(self.cli("panel", "--help")[0], 0)

    def test_widget_retries_a_missed_reply_without_automatic_tabs_or_a_receipt(self):
        self.cli("new", "feat-a")
        for line in ("тест", "Which branch?", "continue"):
            context = self.prompt(line)
            self.assertTrue(context.startswith("[SDLC widget]"))
            self.assertIn("chat --session " + SID + " --widget", context)
            self.assertIn("visualize", context)
            self.assertIn("SDLC · feat-a · Intent", context)
            self.assertNotIn("open_in_codex", context)
            self.assertNotIn("panel --session", context)
            self.assertNotIn("127.0.0.1", context)
        p = sdlc.Project(self.root)
        self.assertNotIn("codex_panel_requested", p.session(SID))
        # A v0.16.0 hint is not proof of display, even on an existing session.
        p.save_session(SID, dict(p.session(SID), codex_panel_requested=True))
        self.assertIn("[SDLC widget]", self.prompt("continue"))
        other = self.hook("prompt", session_id="second", prompt="continue")
        self.assertIn("chat --session second --widget", other["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.snapshot()["stages"]["intent"], "draft")

    @unittest.skipUnless(os.name == "posix", "literal redirection requires a POSIX shell")
    def test_widget_first_command_is_checked_and_writes_only_a_fresh_snapshot(self):
        # Multiple open features and no selection keep the code gate closed.
        for slug in ("feat-a", "feat-b"):
            self.cli("new", slug, "--session", slug)
        with tempfile.TemporaryDirectory(prefix="Codex home ") as home, \
                patch.dict(os.environ, {"CODEX_HOME": home}):
            folder = Path(home) / "visualizations" / date.today().strftime("%Y/%m/%d") / SID
            folder.mkdir(parents=True)
            before = self.snapshot()
            self.assertIsNone(before["active"])
            self.assertEqual(before["gate"], "closed")
            commands = []
            for prompt in ("Which branch?", "sdlc widget"):
                context = self.prompt(prompt)
                command = next((line for line in context.splitlines() if line.startswith("umask ")), "")
                self.assertTrue(command, "The widget hint needs an executable command with a literal path")
                self.assertNotIn("$", command)
                self.assertIn("chat --session " + SID + " --widget", command)
                targets = sdlc.bash_write_targets(command, self.root)
                self.assertEqual(len(targets), 1)
                target = Path(targets[0])
                self.assertEqual(target.parent, folder)
                self.assertRegex(target.name, r"^sdlc-widget-[a-f0-9]+\.html$")
                self.assertFalse(target.exists())
                reference = context.split("visualize", 1)[1].split("", 1)[0]
                self.assertEqual(json.loads(reference), {"path": str(target)})
                self.assertEqual(self.hook("pre-tool", tool_name="exec_command",
                                           tool_input={"cmd": command, "workdir": self.root}), {})
                result = subprocess.run(["bash", "-c", command], cwd=self.root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('id="sdlc-widget"', target.read_text())
                self.assertEqual(target.stat().st_mode & 0o077, 0)
                commands.append((command, target))
            self.assertNotEqual(commands[0][1], commands[1][1])
            # Replaying the same command must not truncate an existing snapshot.
            command, target = commands[0]
            target.write_text("unchanged")
            result = subprocess.run(["bash", "-c", command], cwd=self.root, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_text(), "unchanged")
            self.assertEqual(self.snapshot()["gate"], "closed")
            self.assertIsNone(self.snapshot()["active"])

    @unittest.skipUnless(os.name == "posix", "literal redirection requires a POSIX shell")
    def test_resumed_thread_uses_its_original_date_for_a_mid_turn_widget(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"CODEX_HOME": home}):
            folder = Path(home) / "visualizations/2025/10/22" / SID
            folder.mkdir(parents=True)
            self.prompt("start")
            self.cli("new", "feat-a", "--session", SID)
            result = self.hook("post-tool", tool_name="Bash", tool_input={"command": "git status"},
                               transcript_path=str(Path(home) / "sessions/2025/10/22/thread.jsonl"))
            hint = result["hookSpecificOutput"]["additionalContext"]
            command = next(line for line in hint.splitlines() if line.startswith("umask "))
            self.assertIn(str(folder) + "/sdlc-widget-", command)
            self.assertEqual(self.hook("pre-tool", tool_name="Bash", tool_input={"command": command}), {})

    def test_widget_does_not_exempt_dynamic_or_protected_shell_targets(self):
        cli = shlex.quote(str(test_codex.PLUGIN / "bin/sdlc")) + " chat --session " + SID + " --widget"
        original = ('widget_dir="/tmp/example"\nwidget_path="$widget_dir/sdlc-$(uuidgen).html"\n'
                    + cli + ' > "$widget_path" && test -s "$widget_path"')
        for command in (original, cli + ' > "$unknown"', cli + " > src/app.js", cli + " > AGENTS.md",
                        cli + " > .sdlc/active", cli + " > docs/sdlc/feat-a/approvals.json",
                        cli + " > /dev/null && touch src/app.js"):
            with self.subTest(command=command):
                result = self.hook("pre-tool", tool_name="exec_command", tool_input={"cmd": command})
                self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_widget_uses_native_file_creation_without_a_safe_thread_directory(self):
        self.cli("new", "feat-a")
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"CODEX_HOME": home}):
            folder = Path(home) / "visualizations" / date.today().strftime("%Y/%m/%d") / SID
            def check_fallback():
                hint = self.prompt("continue")
                self.assertIn("apply_patch", hint)
                self.assertNotIn("umask ", hint)
                self.assertNotIn(" > ", hint)
            check_fallback()
            self.assertFalse(folder.exists())
            folder.parent.mkdir(parents=True)
            folder.symlink_to(self.path("src"), target_is_directory=True)
            check_fallback()
            self.assertEqual(list(Path(self.path("src")).glob("sdlc-widget-*.html")), [])
            with patch.dict(os.environ, {"CODEX_HOME": self.path("src")}):
                (Path(self.path("src")) / "visualizations" / date.today().strftime("%Y/%m/%d") / SID).mkdir(
                    parents=True)
                check_fallback()

    def test_new_task_requests_a_widget_after_the_tool_once_even_in_parallel(self):
        self.assertNotIn("[SDLC widget]", self.prompt("start"))
        event = dict(tool_name="exec_command", tool_input={"cmd": "git status"})
        self.assertEqual(self.hook("post-tool", **event), {})
        self.cli("new", "feat-a", "--session", SID)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.hook("post-tool", **event), range(4)))
        self.assertEqual(sum(bool(result) for result in results), 1)
        output = next(result for result in results if result)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PostToolUse")
        self.assertIn("[SDLC widget]", output["additionalContext"])
        self.assertIn("[SDLC widget]", self.prompt("continue"))
        self.assertEqual(self.hook("post-tool", **event), {})

    def test_only_the_waiting_turn_can_request_an_after_tool_widget(self):
        self.hook("prompt", turn_id="active", prompt="start")
        self.cli("new", "feat-a", "--session", SID)
        self.assertEqual(self.hook("post-tool", turn_id="old", tool_name="Bash"), {})
        self.assertEqual(self.hook("post-tool", turn_id="active", tool_name="Bash", agent_id="a"), {})
        # A host may supply the ID only on UserPromptSubmit.
        output = self.hook("post-tool", tool_name="Bash")["hookSpecificOutput"]
        self.assertIn("[SDLC widget]", output["additionalContext"])
        for request in ("sdlc status", "sdlc ui refresh", "$ai-sdlc:status", "sdlc panel"):
            self.assertNotIn("[SDLC widget]", self.prompt(request))
            self.assertEqual(self.hook("post-tool", tool_name="Bash"), {})

    def test_auto_widget_skips_manual_projects_subagents_and_closed_tasks(self):
        self.cli("new", "feat-a")
        worker = self.hook("prompt", agent_id="worker", prompt="review")
        self.assertNotIn("[SDLC widget]", worker["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.hook("post-tool", agent_id="worker", tool_name="Bash"), {})
        self.write("sdlc.config.json", '{"codex_auto_panel": false}')
        self.assertNotIn("[SDLC widget]", self.prompt("continue"))
        self.assertIn("[SDLC panel]", self.prompt("sdlc panel"))
        for command in ("sdlc widget", "$ai-sdlc:status widget"):
            result = self.prompt(command)
            self.assertIn("[SDLC widget]", result)
            self.assertNotIn("Unknown command", result)
            self.assertNotIn("--html", result)
        self.write("sdlc.config.json", "{}")
        self.prompt("sdlc done")
        empty = self.hook("prompt", session_id="fresh-chat", prompt="hello")
        self.assertNotIn("[SDLC widget]", empty["hookSpecificOutput"]["additionalContext"])
        self.assertIn("[SDLC widget]", self.prompt("sdlc trivial typo"))

    def test_multiple_open_tasks_show_a_chooser_without_guessing(self):
        self.cli("new", "feat-a", "--session", "a")
        self.cli("new", "feat-b", "--session", "b")
        self.assertIn("SDLC · Open features · 2", self.prompt("continue"))
        source = self.cli("chat", "--session", SID, "--widget")[1]
        for name in ("Choose a feature in chat", "feat-a", "feat-b"):
            self.assertIn(name, source)
        self.assertIsNone(self.snapshot()["active"])
        self.assertEqual(len(self.snapshot()["others"]), 2)
        self.assertIn("SDLC · feat-b", self.prompt("sdlc feature feat-b"))
        self.assertEqual(self.snapshot()["active"], "feat-b")

    def test_widget_is_read_only_scoped_and_free_of_urls_or_action_tokens(self):
        self.to_build()
        self.write("docs/sdlc/feat-a/plan.md", "# plan\n## Work sequence\n1. [ ] First\n2. [ ] Second\n")
        self.hook("stop")
        self.prompt("sdlc approve plan")
        self.write("docs/sdlc/feat-a/progress.md", test_codex.step_log(self.root, "1"))
        p = sdlc.Project(self.root)
        p.set_feature_value("feat-a", "pr", {"url": "https://github.com/private/repo/pull/42"})
        before = p.session(SID)
        code, source = self.cli("chat", "--session", SID, "--widget", "--language", "uk")
        self.assertEqual(code, 0)
        self.assertEqual(before, p.session(SID))
        for visible in ("Реалізація", "1/2 кроків", "PR #42", "погоджено", "Перевірка", "Сесія SDLC",
                        "Виявлено", 'aria-current="step"', "<details>"):
            self.assertIn(visible, source)
        for private in (self.root, SID, "test ! -f FAIL", "sha256", "data-prompt", "href=", "github.com",
                        "fetch(", "setInterval(", "sendFollowUpMessage", "127.0.0.1", "Готовий"):
            self.assertNotIn(private, source)
        for args in (("--widget", "--html"), ("--widget", "--text"), ("--desktop",),
                     ("--widget", "--session", "../bad")):
            self.assertEqual(self.cli("chat", *args)[0], 2)

    def test_widget_distinguishes_project_state_and_local_hook_trust(self):
        from codex_widget import render_widget
        self.cli("new", "feat-a")
        p = sdlc.Project(self.root)
        with patch.object(panel, "client_state", side_effect=OSError("private")) as metadata:
            self.assertIn("No session", render_widget(p, SID))
            metadata.assert_not_called()
            self.assertIn("Local Codex · Unknown", render_widget(p, SID, desktop=True))
            metadata.assert_called_once_with(doctor.DESKTOP, Path(self.root))
        client = {"status": "Check setup", "hooks": {"Stop": "Check trust", "PreToolUse": "Trusted"},
                  "skills": [9, 9], "version": "0.16.0", "mismatch": False, "errors": False}
        with patch.object(panel, "client_state", return_value=client):
            source = render_widget(p, SID, "ru", desktop=True)
        for label in ("Хуки 1/2", "Проверьте настройки", "Проверьте доверие", "0.16.0", "Навыки"):
            self.assertIn(label, source)
        state = self.snapshot()
        state["active"] = '<img src=x onerror="alert(1)">'
        with patch.object(panel, "project_state", return_value=state):
            source = render_widget(p, SID)
            self.assertNotIn("<img", source)
            self.assertIn("&lt;img", source)

    def test_project_opt_in_bad_config_and_recovery_without_execution(self):
        Path(self.path("sdlc.config.json")).unlink()
        self.assertEqual(self.snapshot(), {"project": "disabled"})
        self.write("sdlc.config.json", "{")
        self.assertEqual(self.snapshot(), {"project": "invalid"})
        self.write("sdlc.config.json", '{"verify":["touch SECRET"]}')
        state = self.snapshot()
        self.assertEqual(state["project"], "enabled")
        self.assertFalse(state["session"])
        self.assertEqual(state["gate"], "closed")
        self.assertIsNone(state["active"])
        self.assertNotIn("SECRET", json.dumps(state))
        for name in ("SECRET", ".sdlc", "docs/sdlc"):
            self.assertFalse(Path(self.path(name)).exists())

    def test_auto_launch_ignores_a_project_local_codex_binary(self):
        self.write("bin/codex", "untrusted")
        with patch.object(panel.Path, "cwd", return_value=Path(self.root)), \
                patch.object(panel.shutil, "which", return_value=self.path("bin/codex")), \
                patch.object(panel, "Panel") as server, redirect_stdout(io.StringIO()):
            self.assertEqual(panel.panel(["--session", SID]), 0)
        server.assert_called_once_with(Path(self.root), SID, None, "en")

    def test_session_selection_is_read_only_and_never_uses_another_chat(self):
        self.cli("new", "feat-a", "--session", SID)
        self.cli("new", "feat-b", "--session", "second")
        self.prompt("sdlc feature feat-a")
        self.hook("prompt", session_id="second", prompt="sdlc feature feat-b")
        def files():
            return {p: p.read_bytes() for root in (".sdlc", "docs/sdlc")
                    for p in Path(self.path(root)).rglob("*") if p.is_file()}
        before = files()
        self.assertTrue(self.snapshot()["session"])
        self.assertEqual(self.snapshot()["active"], "feat-a")
        self.assertEqual(self.snapshot()["others"], [["feat-b", "intent"]])
        self.assertEqual(self.snapshot("second")["active"], "feat-b")
        self.assertIsNone(self.snapshot("new")["active"])
        self.assertEqual(self.snapshot(None)["verify"], "No session")
        self.assertEqual(files(), before)

    def test_progress_pr_and_freshness_track_the_checkout(self):
        self.to_build()
        self.write("docs/sdlc/feat-a/plan.md", "## Work sequence\n1. [ ] A\n2. [ ] B\n")
        self.write("docs/sdlc/feat-a/progress.md", test_codex.step_log(self.root, "1", "9"))
        self.assertEqual(self.snapshot()["stages"]["plan"], "stale")
        self.assertEqual(self.snapshot()["gate"], "closed")
        self.hook("stop")
        self.prompt("sdlc approve plan")
        self.assertEqual(self.snapshot()["progress"], {"done": 0, "total": 2})
        self.assertEqual(self.cli("baseline", "--session", SID)[0], 0)
        self.assertEqual(self.cli("step", "1", "--session", SID)[0], 0)
        self.assertEqual(self.cli("verify", "--session", SID)[0], 0)
        self.reviewer_report("SDLC REVIEW: feat-a\nREADY FOR HUMAN REVIEW")
        self.reviewer_report("SDLC SECURITY REVIEW: feat-a\nREADY FOR HUMAN REVIEW")
        state = self.snapshot()
        self.assertEqual(state["progress"], {"done": 1, "total": 2})
        self.assertEqual((state["stage"], state["gate"]), ("build", "open"))
        self.assertEqual((state["verify"], state["review"], state["security"]), ("passed", "ready", "ready"))
        self.write("src/app.js", "changed\n")
        stale = self.snapshot()
        self.assertEqual((stale["verify"], stale["review"], stale["security"]),
                         ("previous change", "stale", "stale"))
        p = sdlc.Project(self.root)
        for bad in ("javascript:alert(1)", "https://token@github.com/org/repo/pull/42",
                    "https://github.com/org/repo/pull/42?secret", "file:///etc/passwd"):
            p.set_feature_value("feat-a", "pr", {"url": bad})
            self.assertIsNone(self.snapshot()["pr"])
        good = "https://github.com/org/repo/pull/42"
        p.set_feature_value("feat-a", "pr", {"url": good})
        self.assertEqual(self.snapshot()["pr"], good)
        self.write("FAIL", "")
        self.cli("verify", "--session", SID, "--force")
        self.assertEqual(self.snapshot()["verify"], "failed")

    def test_client_readiness_requires_each_trusted_event_and_all_skills(self):
        skills = {"skills": [{"name": s, "enabled": True, "path": str(doctor.ROOT / "skills/x/SKILL.md")}
                             for s in doctor.SKILLS]}
        hooks = {"hooks": [{"eventName": e, "enabled": True, "trustStatus": "trusted",
                             "key": "ai-sdlc@ai-sdlc:hooks/codex.json:" + e} for e in doctor.EVENTS]}
        with patch.object(doctor, "metadata", return_value=(skills, hooks, None)):
            def read():
                return panel.client_state("codex", Path(self.root))
            self.assertEqual(read()["status"], "Ready")
            hooks["hooks"][0]["trustStatus"] = "modified"
            self.assertEqual(read()["status"], "Check setup")
            self.assertIn("Check trust", read()["hooks"].values())
            hooks["hooks"][0].update(trustStatus="managed", enabled=False)
            self.assertIn("Disabled", read()["hooks"].values())
            hooks["hooks"][0]["enabled"] = True
            self.assertEqual(read()["status"], "Ready")
            skills["skills"].pop()
            self.assertEqual(read()["skills"], [8, 9])
            self.assertEqual(read()["status"], "Check setup")
            hooks["errors"] = [{"message": "ai-sdlc SECRET"}]
            self.assertNotIn("SECRET", json.dumps(read()))

    def test_http_is_local_private_and_read_only(self):
        server = self.serve()
        self.assertEqual(server.server_address[0], "127.0.0.1")
        base = "/" + server.key + "/"
        def request(path, method="GET", **headers):
            connection = http.client.HTTPConnection(server.host, timeout=3)
            try:
                connection.request(method, path, headers=headers)
                reply = connection.getresponse()
                return reply.status, reply.headers, reply.read()
            finally:
                connection.close()
        status, headers, body = request(base)
        self.assertEqual(status, 200)
        self.assertIn(b'lang="uk"', body)
        self.assertNotIn(server.key.encode(), body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(request("/")[0], 404)
        self.assertEqual(request(base + "../sdlc.config.json")[0], 404)
        self.assertEqual(request(base, Host="other.example")[0], 403)
        self.assertEqual(request(base + "state")[0], 404)
        client = {"X-SDLC-Panel": "1"}
        self.assertEqual(request(base + "state", Origin="https://other.example", **client)[0], 403)
        self.assertEqual(request(base + "state", method="POST", **client)[0], 501)
        status, headers, body = request(base + "state", **client)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
        for private in (self.root, SID, "test ! -f FAIL", "sha256", "approvals.json"):
            self.assertNotIn(private, body.decode())
        self.assertEqual(json.loads(body)["project"], "enabled")
        self.assertFalse(Path(self.path(".sdlc")).exists())

    def test_slow_or_unavailable_metadata_does_not_block_status(self):
        with panel.Panel(Path(self.root), SID, "codex", "en") as server:
            waiting, release = threading.Event(), threading.Event()
            def unavailable(*args):
                waiting.set()
                release.wait(timeout=3)
                raise RuntimeError("private diagnostic")
            with patch.object(doctor, "metadata", side_effect=unavailable) as metadata:
                initial = server.snapshot()
                self.assertEqual(initial["client"]["status"], "Checking")
                self.assertEqual(initial["project"], "enabled")
                self.assertTrue(waiting.wait(timeout=1))
                self.assertEqual(server.snapshot(True)["client"]["status"], "Checking")
                release.set()
                for _ in range(100):
                    if server.snapshot()["client"]["status"] == "Unknown":
                        break
                    time.sleep(.01)
                self.assertEqual(server.snapshot()["client"], {"status": "Unknown"})
                self.assertEqual(metadata.call_count, 1)
            server.last_read -= panel.IDLE_SECONDS + 1
            with patch.object(server, "handle_request", side_effect=AssertionError):
                server.run()

    @unittest.skipUnless(os.environ.get("SDLC_CODEX_UI_BROWSER_CHECK") == "1" and shutil.which("node"),
                         "set SDLC_CODEX_UI_BROWSER_CHECK=1 with Playwright and Chromium")
    def test_live_browser(self):
        self.to_build()
        server = self.serve({"status": "Ready", "hooks": {"Stop": "Trusted"}, "skills": [9, 9]})
        script = Path(__file__).with_name("codex-panel-browser.cjs")
        result = subprocess.run(["node", str(script), server.url, self.root],
                                capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
