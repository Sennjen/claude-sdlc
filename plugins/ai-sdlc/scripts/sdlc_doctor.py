"""Read-only local Codex metadata checks. Never start a model turn or write trust settings."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
SKILLS = {"ai-sdlc:" + item.parent.name for item in (ROOT / "skills").glob("*/SKILL.md")}
EVENTS = {"userPromptSubmit", "preToolUse", "postToolUse", "subagentStart", "subagentStop", "stop"}


def metadata(executable, cwd, env=None, marketplace=None):
    """Query the effective config, including hook trust, through a bounded app-server session."""
    with subprocess.Popen([executable, "app-server"], cwd=cwd, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          encoding="utf-8") as server:
        def request(method, ident=None, params=None):
            message = {"method": method}
            if ident is not None:
                message.update(id=ident, params=params)
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()
            if ident is None:
                return
            for line in server.stdout:
                reply = json.loads(line)
                if reply.get("id") != ident:
                    continue
                if "error" in reply:
                    raise RuntimeError(reply["error"].get("message", method + " failed"))
                return reply["result"]
            raise RuntimeError("The app server closed or timed out during " + method)

        timer = threading.Timer(35, server.kill)
        timer.start()
        try:
            request("initialize", 1, {
                "clientInfo": {"name": "sdlc-doctor", "version": "1.0.0"},
                "capabilities": {"experimentalApi": True}
            })
            request("initialized")
            skills = request("skills/list", 2, {"cwds": [str(cwd)], "forceReload": True})
            hooks = request("hooks/list", 3, {"cwds": [str(cwd)]})
            plugin = None
            if marketplace:
                plugin = request("plugin/read", 4, {
                    "pluginName": "ai-sdlc", "marketplacePath": str(marketplace)})["plugin"]
            return skills["data"][0], hooks["data"][0], plugin
        finally:
            timer.cancel()
            server.terminate()
            try:
                server.wait(timeout=4)
            except subprocess.TimeoutExpired:
                server.kill()


def plugin_hooks(entry):
    return [h for h in entry["hooks"] if h["key"].startswith("ai-sdlc@ai-sdlc:hooks/codex.json:")]


def installed_version(skill):
    if skill.get("path"):
        for directory in Path(skill["path"]).parents:
            manifest = directory / ".codex-plugin" / "plugin.json"
            if manifest.is_file():
                return json.loads(manifest.read_text(encoding="utf-8")).get("version")
    return None


def inspect(executable, cwd):
    print("Executable", executable, flush=True)
    version = subprocess.run([executable, "--version"], capture_output=True, check=True,
                             text=True, timeout=8).stdout.strip()
    print("Codex", version, flush=True)
    skills, hooks, _ = metadata(executable, cwd)
    enabled = {s["name"]: s for s in skills["skills"] if s.get("enabled") and s["name"] in SKILLS}
    current = json.loads((ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    installed = installed_version(next(iter(enabled.values()), {}))
    print("Plugin version", installed or "unknown", "(this CLI package %s)" % current)
    ok = bool(installed and installed == current)
    print("Enabled skills", "%d/%d" % (len(enabled), len(SKILLS)))
    missing = SKILLS.difference(enabled)
    if missing:
        print("Missing or disabled skills", ", ".join(sorted(missing)))
        ok = False
    selected = plugin_hooks(hooks)
    for event in sorted(EVENTS):
        matching = [h for h in selected if h["eventName"] == event]
        if len(matching) != 1:
            ok = False
            print(event, "expected one hook, found", len(matching))
            continue
        hook = matching[0]
        ready = hook.get("enabled") and hook.get("trustStatus") in ("trusted", "managed")
        ok = ok and bool(ready)
        print(event, "enabled" if hook.get("enabled") else "disabled", hook.get("trustStatus", "unknown"))
    for entry in (skills, hooks):
        for error in entry.get("errors", []):
            if "ai-sdlc" in str(error):
                print("Plugin error", error.get("message", "unknown"))
                ok = False
    return ok


def doctor(argv, root, load_config):
    parser = argparse.ArgumentParser(prog="sdlc doctor", description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--desktop", action="store_true", help="Inspect the bundled macOS ChatGPT CLI")
    source.add_argument("--codex", default="codex", help="Executable path or command name")
    args = parser.parse_args(argv)
    ok = bool(root)
    if root:
        print("SDLC project", root)
        try:
            cfg = load_config(root)
            print("Verification commands", len(cfg["verify"]) or "none (verification disabled)")
        except ValueError as exc:
            print("Invalid config.", exc)
            ok = False
    else:
        print("No sdlc.config.json. Project gates are inactive.")
    try:
        executable = shutil.which(DESKTOP if args.desktop else args.codex)
        if not executable:
            raise RuntimeError("Cannot find the selected Codex executable.")
        ok = inspect(executable, Path.cwd()) and ok
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError, IndexError) as exc:
        print("Codex status unknown.", exc, file=sys.stderr)
        print("Check client and profile compatibility. Select the client's CLI with --codex PATH or --desktop.")
        return 2
    if not ok:
        print("Automatic enforcement is unconfirmed. Check project opt-in, plugin version and /hooks.")
    else:
        print("Local metadata checks passed. Verify runtime behavior in a disposable local project.")
    print("Cloud orchestration does not run plugin command hooks.")
    return 0 if ok else 1
