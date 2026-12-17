"""Exercise trust diagnostics without a Codex installation or changes to a profile."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sdlc
import sdlc_doctor as doctor


class DoctorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "sdlc.config.json"
        self.config.write_text('{"verify":["true"]}')
        self.skills = {"skills": [
            {"name": name, "enabled": True,
             "path": str(doctor.ROOT / "skills" / name.split(":")[1] / "SKILL.md")}
            for name in sorted(doctor.SKILLS)]}
        self.hooks = {"hooks": [
            {"key": "ai-sdlc@ai-sdlc:hooks/codex.json:" + name, "enabled": True,
             "eventName": name, "trustStatus": "trusted"} for name in sorted(doctor.EVENTS)]}

    def run_doctor(self, error=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                patch.object(doctor.shutil, "which", return_value="/test/codex"), \
                patch.object(doctor.subprocess, "run") as version, \
                patch.object(doctor, "metadata", side_effect=error, return_value=(self.skills, self.hooks, None)):
            version.return_value.stdout = "codex-cli 1.0"
            code = doctor.doctor([], str(self.root), sdlc.load_config)
        self.assertEqual(list(self.root.iterdir()), [self.config])
        return code, output.getvalue()

    def test_ready_only_with_complete_current_metadata(self):
        self.assertEqual(self.run_doctor()[0], 0)
        self.skills["skills"][0]["enabled"] = False
        code, output = self.run_doctor()
        self.assertEqual(code, 1)
        self.assertIn("8/9", output)
        self.skills["skills"][0]["enabled"] = True
        with patch.object(doctor, "installed_version", return_value="0.14.0"):
            self.assertEqual(self.run_doctor()[0], 1)

    def test_disabled_modified_unknown_and_missing_hooks_are_not_trusted(self):
        entry = self.hooks["hooks"][0]
        for trust in ("modified", "untrusted", "unsupported", None):
            entry["trustStatus"] = trust
            self.assertEqual(self.run_doctor()[0], 1)
        entry.update(trustStatus="trusted", enabled=False)
        self.assertEqual(self.run_doctor()[0], 1)
        self.hooks["hooks"].pop()
        self.assertIn("found 0", self.run_doctor()[1])

    def test_config_error_and_unavailable_server(self):
        self.config.write_text("{")
        code, output = self.run_doctor()
        self.assertEqual(code, 1)
        self.assertIn("Invalid config", output)
        code, output = self.run_doctor(RuntimeError("unsupported hooks/list"))
        self.assertEqual(code, 2)
        self.assertIn("unknown", output)
        self.assertIn("hooks/list", output)
