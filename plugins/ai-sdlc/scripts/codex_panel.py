"""Show a read-only SDLC panel in a local Codex browser tab."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import threading
import time

import codex_ui
import codex_worktree
import sdlc
import sdlc_doctor as doctor


IDLE_SECONDS = 30 * 60
METADATA_SECONDS = 120
READ_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
               KeyError, TypeError, IndexError, AttributeError)

# Only send known values to the browser. The full state can contain paths, approval
# reasons, command lines, and the names of people who approved a document.
PR_LINK = re.compile(r"https://[a-zA-Z0-9.-]+/(?:[a-zA-Z0-9_.-]+/)+(?:pull|merge_requests)/[0-9]+")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]+)?")

LABELS = {
    "uk": {
        "Ready": "Готовий", "Check setup": "Перевірте налаштування", "Checking": "Перевіряю…",
        "Enabled": "Увімкнено", "Disabled": "Вимкнено", "Unknown": "Невідомо",
        "Check trust": "Перевірте довіру", "Trusted": "Є довіра", "Duplicate": "Дублікат",
        "Hooks": "Хуки", "Skills": "Навички", "Project": "Проєкт", "No session": "Немає даних сесії",
        "Local Codex": "Локальний Codex", "SDLC session": "Сесія SDLC", "Detected": "Виявлено",
        "Version mismatch": "Версії відрізняються", "Plugin error": "Помилка плагіна",
        "Inspect the local client with sdlc doctor.": "Перевірте локальний клієнт через sdlc doctor.",
        "These settings do not confirm hook execution in this chat.":
            "Ці налаштування не підтверджують запуск хуків у цьому чаті.",
        "Invalid sdlc.config.json": "Помилка в sdlc.config.json",
        "Cannot read project state": "Не вдалося прочитати стан проєкту",
        "Choose a feature in chat": "Виберіть задачу в чаті",
        "Build": "Реалізація", "Intent": "Задум", "Spec": "Специфікація", "Plan": "План",
        "Checks": "Перевірки", "Documents": "Документи", "Other features": "Інші задачі",
        "Open features": "Відкриті задачі", "previous change": "для попередніх змін",
        "Updated": "Оновлено", "Refresh": "Оновити", "Disconnected": "Зв’язок втрачено",
        "Reopen the SDLC panel in Codex.": "Повторно відкрийте панель SDLC у Codex.",
        "Read only": "Лише перегляд", "Stage": "Етап",
    },
    "ru": {
        "Ready": "Готов", "Check setup": "Проверьте настройки", "Checking": "Проверяю…",
        "Enabled": "Включено", "Disabled": "Отключено", "Unknown": "Неизвестно",
        "Check trust": "Проверьте доверие", "Trusted": "Доверенный", "Duplicate": "Дубликат",
        "Hooks": "Хуки", "Skills": "Навыки", "Project": "Проект", "No session": "Нет данных сессии",
        "Local Codex": "Локальный Codex", "SDLC session": "Сессия SDLC", "Detected": "Обнаружена",
        "Version mismatch": "Версии отличаются", "Plugin error": "Ошибка плагина",
        "Inspect the local client with sdlc doctor.": "Проверьте локальный клиент через sdlc doctor.",
        "These settings do not confirm hook execution in this chat.":
            "Эти настройки не подтверждают запуск хуков в этом чате.",
        "Invalid sdlc.config.json": "Ошибка в sdlc.config.json",
        "Cannot read project state": "Не удалось прочитать состояние проекта",
        "Choose a feature in chat": "Выберите задачу в чате",
        "Build": "Реализация", "Intent": "Замысел", "Spec": "Спецификация", "Plan": "План",
        "Checks": "Проверки", "Documents": "Документы", "Other features": "Другие задачи",
        "Open features": "Открытые задачи", "previous change": "для предыдущих изменений",
        "Updated": "Обновлено", "Refresh": "Обновить", "Disconnected": "Связь потеряна",
        "Reopen the SDLC panel in Codex.": "Откройте панель SDLC снова в Codex.",
        "Read only": "Только просмотр", "Stage": "Этап",
    },
}


def project_state(root, sid):
    if not os.path.lexists(root / sdlc.CONFIG_NAME):
        return {"project": "disabled"}
    try:
        project = sdlc.Project(str(root))
        state = project.state_dict(sid)
        active = state["active"]
        check = state["verify"]
        verification = "No session" if not sid and check["commands"] else codex_ui.verification_text(check)

        def verdict(kind):
            text = codex_ui.review_text(state[kind])
            return text if text in ("ready", "changes", "stale", "not run") else "Unknown"

        pr = (state["pr"] or {}).get("url", "")
        result = {
            "project": "enabled",
            "session": bool(sid and "baseline_base" in project.session(sid)),
            "active": active, "stage": state["stage"],
            "stages": {k: v["state"] for k, v in state["stages"].items()},
            "progress": state["progress"],
            "risk": state["risk"],
            "test_design": verdict("test_design") if state["test_review_required"] else None,
            "test_review": verdict("test_review") if state["test_review_required"] else None,
            "publication": codex_ui.publication(state),
            "gate": state["code_gate"], "locked": state["tests_locked"],
            "fast": bool(state["fasttrack"]), "verify": verification,
            "design": verdict("design") if codex_ui.design_shown(state) else None,
            "review": verdict("review"), "security": verdict("security"),
            "pr": pr if isinstance(pr, str) and PR_LINK.fullmatch(pr) else None,
            "others": [[f["slug"], f["stage"]] for f in state["features"]
                       if not f["done"] and f["slug"] != active],
        }
        preview = codex_worktree.preview(project, active)
        if preview:
            # Only the documents and their design review come from the linked
            # checkout. The client, code gate, lock and verification stay local.
            result.update(preview, others=[], pr=None, review=None, security=None)
        return result
    except sdlc.ConfigError:
        return {"project": "invalid"}
    except READ_ERRORS:
        return {"project": "unavailable"}


def client_state(executable, cwd):
    skills, hooks, _ = doctor.metadata(executable, cwd)
    status = doctor.assessment(skills, hooks)
    installed = status["installed"] or ""
    events = {}
    for name, event in status["events"].items():
        if event["count"] != 1:
            value = "Duplicate" if event["count"] else "missing"
        elif not event["enabled"]:
            value = "Disabled"
        elif event["ready"]:
            value = "Trusted"
        else:
            value = "Check trust"
        events[name[0].upper() + name[1:]] = value
    return {
        "status": "Ready" if status["ready"] else "Check setup",
        "version": installed if VERSION.fullmatch(installed) else None,
        "mismatch": bool(installed and installed != status["current"]),
        "errors": bool(status["errors"]),
        "skills": [len(doctor.SKILLS) - len(status["missing"]), len(doctor.SKILLS)],
        "hooks": events,
    }


class Panel(ThreadingHTTPServer):
    """One checkout and session for the lifetime of a temporary loopback server."""
    def __init__(self, root, sid, executable, language):
        self.root, self.sid, self.executable = root, sid, executable
        self.lock = threading.Lock()
        self.client = {"status": "Checking"}
        self.client_due = self.project_due = 0
        self.last_read = time.monotonic()
        self.key = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(24)
        template = (doctor.ROOT / "assets/codex-panel.html").read_text(encoding="utf-8")
        labels = json.dumps({**codex_ui.LABELS.get(language, {}), **LABELS.get(language, {})}).replace("<", "\\u003c")
        self.page = (template.replace("@@LANG@@", language).replace("@@LABELS@@", labels)
                     .replace("@@NONCE@@", self.nonce).encode("utf-8"))
        super().__init__(("127.0.0.1", 0), Handler)
        self.timeout = 1
        self.host = "127.0.0.1:%d" % self.server_port
        self.url = "http://%s/%s/" % (self.host, self.key)

    def update_client(self):
        try:
            result = client_state(self.executable, self.root) if self.executable else {"status": "Unknown"}
        except READ_ERRORS:
            result = {"status": "Unknown"}
        with self.lock:
            self.client = result
            self.client_due = time.monotonic() + METADATA_SECONDS

    def snapshot(self, refresh=False):
        with self.lock:
            now = self.last_read = time.monotonic()
            # A slow or incompatible app-server must not block local project updates.
            if now >= self.client_due or (refresh and now >= self.client_due - METADATA_SECONDS + 10):
                self.client_due = float("inf")
                threading.Thread(target=self.update_client, daemon=True).start()
            if now >= self.project_due:
                self.project = project_state(self.root, self.sid)
                self.project_due = time.monotonic() + 1
            return dict(self.project, name=self.root.name, client=self.client)

    def run(self):
        while time.monotonic() - self.last_read < IDLE_SECONDS:
            self.handle_request()


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass  # The URL is a private capability.

    def do_GET(self):
        server = self.server
        base = "/" + server.key + "/"
        if (self.headers.get("Host") != server.host or
                self.headers.get("Origin", "http://" + server.host) != "http://" + server.host):
            self.send_error(403)
            return
        if self.path == base:
            body, mime = server.page, "text/html"
        elif self.path == base + "state" and self.headers.get("X-SDLC-Panel") in ("1", "refresh"):
            result = server.snapshot(refresh=self.headers["X-SDLC-Panel"] == "refresh")
            body, mime = json.dumps(result).encode("utf-8"), "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'nonce-{0}'; style-src 'nonce-{0}'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
                         .format(server.nonce))
        self.end_headers()
        self.wfile.write(body)


def panel(argv):
    parser = argparse.ArgumentParser(prog="sdlc panel", description=__doc__)
    parser.add_argument("--session", help="Follow this SDLC session in the current checkout")
    parser.add_argument("--language", choices=("en", "uk", "ru"), default="en")
    client = parser.add_mutually_exclusive_group()
    client.add_argument("--desktop", action="store_true", help="Use the bundled macOS ChatGPT CLI")
    client.add_argument("--codex", help="Codex executable path or command name")
    args = parser.parse_args(argv)
    if args.session is not None and not re.fullmatch(r"[a-zA-Z0-9_.][a-zA-Z0-9_.-]*", args.session):
        parser.error("Invalid SDLC session ID")
    default = doctor.DESKTOP if args.desktop or Path(doctor.DESKTOP).is_file() else "codex"
    executable = shutil.which(args.codex or default)
    root = Path(sdlc.find_root(Path.cwd()) or Path.cwd())
    # Never pick up an executable supplied by the checkout on an automatic launch.
    if executable and not args.codex:
        binary = Path(executable).absolute()
        executable = None if root in binary.parents or root in binary.resolve().parents else str(binary)
    with Panel(root, args.session, executable, args.language) as server:
        print(server.url, flush=True)
        try:
            server.run()
        except KeyboardInterrupt:
            pass
    return 0
