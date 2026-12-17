"""Optional real Codex package discovery test. Never starts a model turn.

SDLC_CODEX_PACKAGE_CHECK=1 python3 -m unittest discover -s plugins/ai-sdlc/tests -v
"""
import json
import os
from pathlib import Path
import sys
import shutil
import subprocess
import tempfile
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sdlc_doctor


@unittest.skipUnless(os.environ.get("SDLC_CODEX_PACKAGE_CHECK") == "1" and shutil.which("codex"),
                     "set SDLC_CODEX_PACKAGE_CHECK=1 with Codex CLI installed")
class CodexPackageTest(unittest.TestCase):
    def test_real_loader_discovers_all_skills_and_only_codex_hooks(self):
        root = Path(__file__).resolve().parents[3]
        expected = {"ai-sdlc:" + name for name in
                    ("init", "intent", "spec", "plan", "build", "verify", "review", "maintain", "status")}
        with tempfile.TemporaryDirectory(prefix="sdlc-codex-package-") as directory:
            env = dict(os.environ, CODEX_HOME=directory)
            for args in (("plugin", "marketplace", "add", str(root)),
                         ("plugin", "add", "ai-sdlc@ai-sdlc")):
                result = subprocess.run(["codex", *args], env=env, cwd=root, capture_output=True,
                                        text=True, timeout=45)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            installed = list(Path(directory).glob("plugins/cache/ai-sdlc/ai-sdlc/*/bin/sdlc"))
            self.assertEqual(len(installed), 1)
            rendered = subprocess.run([str(installed[0]), "chat", "--html"], env=env, cwd=root,
                                      capture_output=True, text=True, timeout=10)
            self.assertEqual(rendered.returncode, 0, rendered.stdout + rendered.stderr)
            self.assertIn('<button type="button"', rendered.stdout)
            self.assertIn("window.openai.sendFollowUpMessage", rendered.stdout)
            widget = subprocess.run([str(installed[0]), "chat", "--widget"], env=env, cwd=root,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(widget.returncode, 0, widget.stdout + widget.stderr)
            self.assertIn('id="sdlc-widget"', widget.stdout)
            self.assertNotIn("sendFollowUpMessage", widget.stdout)
            panel = subprocess.run([str(installed[0]), "panel", "--help"], env=env, cwd=root,
                                   capture_output=True, text=True, timeout=10)
            self.assertEqual(panel.returncode, 0, panel.stdout + panel.stderr)
            self.assertIn("--session", panel.stdout)
            self.assertTrue((installed[0].parents[1] / "assets/codex-panel.html").is_file())
            skills, hooks, plugin = sdlc_doctor.metadata(
                "codex", root, env=env, marketplace=root / ".agents/plugins/marketplace.json")
            events = {"preToolUse", "postToolUse", "userPromptSubmit", "subagentStart", "subagentStop", "stop"}
            self.assertEqual({skill["name"] for skill in plugin["skills"]}, expected)
            self.assertEqual({hook["eventName"] for hook in plugin["hooks"]}, events)
            self.assertEqual(len(plugin["hooks"]), len(events))
            self.assertTrue(all("hooks/codex.json" in hook["key"] for hook in plugin["hooks"]))
            self.assertEqual(skills["errors"], [])
            self.assertTrue(expected <= {s["name"] for s in skills["skills"] if s["enabled"]})
            effective = sdlc_doctor.plugin_hooks(hooks)
            self.assertEqual({h["eventName"] for h in effective}, events)
            self.assertTrue(all(h["trustStatus"] == "untrusted" for h in effective))
            result = subprocess.run([str(installed[0]), "doctor"], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=50)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("Enabled skills 9/9", result.stdout)
            self.assertIn("preToolUse enabled untrusted", result.stdout)
            self.assertNotIn("Plugin version unknown", result.stdout)


if __name__ == "__main__":
    unittest.main()
