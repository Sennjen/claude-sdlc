"""Read-only status snapshots and guarded human actions for the Codex chat UI."""
import argparse
from datetime import date
import html
import json
import os
from pathlib import Path
import re
import secrets
import shlex

import codex_worktree
import sdlc


# Keep transport prompts in English and localize only visible interface text.
LABELS = {
    "uk": {
        "Risk": "Ризик", "low": "низький", "normal": "звичайний", "high": "високий",
        "Test design": "Сценарії тестів", "Test review": "Рев’ю тестів",
        "PR readiness": "Готовність до PR", "blocked": "заблоковано",
        "unverified": "без перевірки", "legacy": "попередні правила",
        "Read-only preview from another worktree": "Лише перегляд з іншої робочої копії",
        "Feature found in multiple worktrees. Open the intended checkout.":
            "Задача є в кількох робочих копіях. Відкрийте потрібну копію.",
        "Feature closed in another worktree.": "Задачу закрито в іншій робочій копії.",
        "Cannot read documents in another worktree.": "Не вдалося прочитати документи в іншій робочій копії.",
        "This checkout": "Поточна робоча копія",
        "Open the feature worktree to continue.": "Щоб продовжити, відкрийте робочу копію задачі.",
        "Not enabled": "Не увімкнено", "No active feature": "Немає активної задачі",
        "Initialize the workflow in this repository.": "Увімкніть SDLC у цьому репозиторії.",
        "Initialize SDLC": "Увімкнути SDLC", "Refresh SDLC": "Оновити стан",
        "Run verification": "Запустити перевірку", "Start feature": "Створити задачу",
        "Close feature": "Закрити задачу", "Continue building": "Продовжити реалізацію",
        "Create PR": "Створити PR", "Review changes": "Перевірити зміни",
        "Unlock tests": "Розблокувати тести", "End fast-track": "Завершити fast-track",
        "Approve": "Погодити", "Write": "Підготувати", "Switch to": "Перейти до",
        "approved": "погоджено", "draft": "чернетка", "stale": "застаріло",
        "missing": "немає", "skipped": "пропущено", "ready": "готово",
        "open": "дозволено", "closed": "заборонено", "locked": "заблоковано",
        "unlocked": "розблоковано", "passed": "успішно", "failed": "помилка",
        "not run": "не запускалася", "not configured": "не налаштовано",
        "previous change": "попередня зміна", "Code changes": "Зміни коду",
        "Tests": "Тести", "Verification": "Перевірка", "Review": "Рев’ю",
        "Security": "Безпека", "Design review": "Рев’ю дизайну", "changes": "потрібні зміни",
        "Plan progress": "Прогрес плану", "steps": "кроків", "Actions": "Дії",
        "Pull request": "Pull request", "Fast-track is active.": "Fast-track увімкнено.",
        "Session context is unavailable. Refresh through trusted Codex hooks to enable actions.":
            "Немає контексту сесії. Оновіть стан через довірені hooks Codex, щоб увімкнути дії.",
        "Snapshot. Refresh to see changes.": "Знімок стану. Оновіть, щоб побачити зміни.",
        "This client cannot send actions from this card. Type this command in the chat:":
            "Цей клієнт не може надіслати дію з картки. Введіть цю команду в чаті:",
        "Confirm the request in Codex.": "Підтвердьте запит у Codex.",
        "Check the request in the chat. This card remains a snapshot.":
            "Перевірте запит у чаті. Ця картка залишається знімком стану.",
        "The request was not confirmed. Retry or type this command in the chat:":
            "Запит не підтверджено. Повторіть або введіть цю команду в чаті:",
    },
    "ru": {
        "Risk": "Риск", "low": "низкий", "normal": "обычный", "high": "высокий",
        "Test design": "Сценарии тестов", "Test review": "Ревью тестов",
        "PR readiness": "Готовность к PR", "blocked": "заблокировано",
        "unverified": "без проверки", "legacy": "прежние правила",
        "Read-only preview from another worktree": "Только просмотр из другой рабочей копии",
        "Feature found in multiple worktrees. Open the intended checkout.":
            "Задача есть в нескольких рабочих копиях. Откройте нужную копию.",
        "Feature closed in another worktree.": "Задача закрыта в другой рабочей копии.",
        "Cannot read documents in another worktree.": "Не удалось прочитать документы в другой рабочей копии.",
        "This checkout": "Текущая рабочая копия",
        "Open the feature worktree to continue.": "Чтобы продолжить, откройте рабочую копию задачи.",
        "Not enabled": "Не включён", "No active feature": "Нет активной задачи",
        "Initialize the workflow in this repository.": "Включите SDLC в этом репозитории.",
        "Initialize SDLC": "Включить SDLC", "Refresh SDLC": "Обновить статус",
        "Run verification": "Запустить проверку", "Start feature": "Создать задачу",
        "Close feature": "Закрыть задачу", "Continue building": "Продолжить реализацию",
        "Create PR": "Создать PR", "Review changes": "Проверить изменения",
        "Unlock tests": "Разблокировать тесты", "End fast-track": "Завершить fast-track",
        "Approve": "Утвердить", "Write": "Подготовить", "Switch to": "Перейти к",
        "approved": "утверждено", "draft": "черновик", "stale": "устарело",
        "missing": "нет", "skipped": "пропущено", "ready": "готово",
        "open": "разрешены", "closed": "запрещены", "locked": "заблокированы",
        "unlocked": "разблокированы", "passed": "успешно", "failed": "ошибка",
        "not run": "не запускалась", "not configured": "не настроена",
        "previous change": "предыдущее изменение", "Code changes": "Изменения кода",
        "Tests": "Тесты", "Verification": "Проверка", "Review": "Ревью",
        "Security": "Безопасность", "Design review": "Ревью дизайна", "changes": "нужны изменения",
        "Plan progress": "Прогресс плана", "steps": "шагов", "Actions": "Действия",
        "Pull request": "Pull request", "Fast-track is active.": "Fast-track включён.",
        "Session context is unavailable. Refresh through trusted Codex hooks to enable actions.":
            "Нет контекста сессии. Обновите статус через доверенные hooks Codex, чтобы включить действия.",
        "Snapshot. Refresh to see changes.": "Снимок состояния. Обновите, чтобы увидеть изменения.",
        "This client cannot send actions from this card. Type this command in the chat:":
            "Этот клиент не может отправить действие из карточки. Введите эту команду в чате:",
        "Confirm the request in Codex.": "Подтвердите запрос в Codex.",
        "Check the request in the chat. This card remains a snapshot.":
            "Проверьте запрос в чате. Эта карточка остаётся снимком состояния.",
        "The request was not confirmed. Retry or type this command in the chat:":
            "Запрос не подтверждён. Повторите или введите эту команду в чате:",
    },
}


def translate(text, language):
    labels = LABELS.get(language, {})
    if text in labels:
        return labels[text]
    for prefix in ("Approve", "Review", "Write", "Switch to"):
        if text.startswith(prefix + " "):
            return labels.get(prefix, prefix) + text[len(prefix):]
    return text


def preview_lines(preview, language="en"):
    lines = [" · ".join(filter(None, (translate(preview["notice"], language), preview["source"])))]
    if preview["stage"]:
        lines.append(" · ".join("%s.md %s" % (key, translate(value, language))
                                for key, value in preview["stages"].items()))
        if preview["design"]:
            lines.append(translate("Design review", language) + " · " + translate(preview["design"], language))
        lines.append(translate("Open the feature worktree to continue.", language))
    return lines


def preview_context(p, sid):
    preview = codex_worktree.preview(p, p.active(sid))
    if not preview:
        return None
    stage = preview["stage"]
    return ("\n".join(preview_lines(preview)) + ("\nStage " + stage.title() + "." if stage else "") +
            "\nDo not create a duplicate, switch checkouts or apply another checkout's approvals here.")


def view(p, sid):
    """Bind a card to its repository, session, artifacts, code, and test-lock instance."""
    snapshot = sdlc.Snapshot(p)
    state = p.state_dict(sid, snapshot)
    state["preview"] = codex_worktree.preview(p, state["active"])
    if state["preview"]:
        return state, None  # No action token for a cross-checkout preview.
    sess = p.session(sid) if sid else {}
    base = sess.get("baseline_base") or snapshot.base()
    change = snapshot.change(base)
    state["code_changed"] = change not in (None, "clean")
    lock = os.path.join(p.state, "tests-locked")
    try:
        stat = os.stat(lock)
        lock_version = [sdlc.sha256_file(lock), stat.st_mtime_ns, stat.st_ino]
    except FileNotFoundError:
        lock_version = None
    # Stop can update the last verification result after the assistant renders a
    # card. Informational timestamps must not expire every button immediately.
    # The resolver separately checks that the selected action is still offered.
    bound = {"root": p.root, "session": sid, "active": state["active"],
             "stages": state["stages"], "features": state["features"],
             "fasttrack": state["fasttrack"], "progress": state["progress"],
             "verify_policy": sdlc.verify_policy(p.cfg),
             "pr": state["pr"]["url"] if state["pr"] else None,
             "lock": lock_version, "base": base, "change": change}
    return state, sdlc.digest_json(bound)


def review_text(review):
    """A reviewer's verdict on the current code, `stale` after a code change, or `not run`."""
    return "not run" if not review else (review["verdict"] if review["current"] else "stale")


def verification_text(check):
    if not check["commands"]:
        return "not configured"
    if not check["last"]:
        return "not run"
    if not check["last"]["ok"]:
        return "failed"
    return "passed" if check["current"] else "previous change"


def design_shown(state):
    """Whether the card shows the design review: while a spec or plan waits for approval."""
    return (state["stage"] in sdlc.DESIGN_STAGES and state["stages"][state["stage"]]["sha256"] is not None
            and (state["design_review"] != "off" or state["design"] is not None))


def publication(state):
    """The readiness status as every interface prints it. Only `ready` is a full pass:
    `unverified` and `legacy` allow publication with fewer checks, and must say so."""
    report = state.get("readiness") or {}
    return report.get("status") or ("ready" if report.get("ready") else "blocked")


def actions(state, token, sid):
    """Offer only actions valid for this snapshot. No command here executes an action."""
    result = []
    active = state["active"] or "-"
    def add(action, label, command=None, skill=None, target=active):
        result.append({"id": action, "target": target, "label": label,
                       "command": command, "skill": skill,
                       "prompt": "sdlc ui %s %s %s" % (action, target, token)})
    if not sid or state.get("preview"):
        return result
    stage = state["stage"]
    if state["fasttrack"]:
        add("verify", "Run verification", skill="verify")
    elif not state["active"]:
        add("capture-intent", "Start feature", skill="intent")
    elif stage in sdlc.STAGES:
        artifact = state["stages"][stage]
        # The design review comes first and advises; approval stays offered beside it.
        if (artifact["sha256"] and stage in sdlc.DESIGN_STAGES and state["design_review"] != "off"
                and review_text(state["design"]) in ("not run", "stale")):
            add("review-" + stage, "Review " + stage, skill=stage + " review")
        if artifact["sha256"]:
            add("approve-" + stage, "Approve " + stage,
                command="sdlc approve %s --feature %s --sha256 %s" %
                        (stage, active, artifact["sha256"]))
        else:
            add("write-" + stage, "Write " + stage, skill=stage)
    elif state["pr"]:
        add("close-feature", "Close feature", command="sdlc done")
    elif ((state["test_review_required"] and review_text(state["test_design"]) != "ready")
          or state["progress"]["total"] > state["progress"]["done"]
          or (not state["code_changed"] and state["verify"]["last"] is None)):
        add("build", "Continue building", skill="build")
    elif state.get("readiness", {}).get("ready"):
        # Readiness already covers verification, when there are commands to run.
        add("create-pr", "Create PR", skill="review pr")
    elif not state["verify"]["commands"]:
        add("review", "Review changes", skill="review")
    elif not state["verify"]["current"]:
        add("verify", "Run verification", skill="verify")
    else:
        add("review", "Review changes", skill="review")
    if stage == "build" and not any(a["id"] == "verify" for a in result):
        add("verify", "Run verification", skill="verify")
    if state["tests_locked"]:
        add("unlock-tests", "Unlock tests", command="sdlc unlock tests")
    if state["fasttrack"]:
        add("end-fasttrack", "End fast-track", command="sdlc trivial off")
    for feature in [f for f in state["features"] if not f["done"] and f["slug"] != state["active"]][:3]:
        add("switch-feature", "Switch to " + feature["slug"],
            command="sdlc feature " + feature["slug"], target=feature["slug"])
    return result


def followup(label, prompt):
    label = label.replace("]", ")").replace("\n", " ")
    return "- :codex-followup[%s]{prompt=%s}" % (label, json.dumps(prompt, ensure_ascii=False))


def render(p, sid=None):
    """Produce a current card without writing approvals, session state, or audit entries."""
    if p is None:
        return ("**SDLC · Not enabled**\n\nInitialize the workflow in this repository.\n\n" +
                followup("Initialize SDLC", "Use $ai-sdlc:init to enable the SDLC workflow in this repository."))
    state, token = view(p, sid)
    title = "**SDLC · %s**" % (state["active"] or "No active feature")
    lines = [title, ""]
    if state["preview"]:
        return "\n\n".join([title, *preview_lines(state["preview"]), followup("Refresh SDLC", "sdlc ui refresh")])
    if state["active"]:
        lines.append(" · ".join("%s: %s" % (stage.title(), state["stages"][stage]["state"])
                                for stage in sdlc.STAGES))
    verify = state["verify"]["last"]
    verification = "not run" if verify is None else ("passed" if verify["ok"] else "failed")
    if not state["verify"]["commands"]:
        verification = "not configured"
    if verify and verify["ok"] and not state["verify"]["current"]:
        verification += " (previous change)"
    lines.append("Code gate: %s · Tests: %s · Verify: %s · Review: %s · Security: %s" %
                 (state["code_gate"], "locked" if state["tests_locked"] else "unlocked",
                  verification, review_text(state["review"]), review_text(state["security"])))
    if state.get("test_review_required"):
        lines.append("Test design: %s · Test review: %s" %
                     (review_text(state["test_design"]), review_text(state["test_review"])))
    if state.get("readiness"):
        lines.append("Risk: " + state["risk"])
        status = publication(state)
        lines.append("PR readiness: " + (status if status == "ready" else status + " (sdlc readiness)"))
    if design_shown(state):
        lines.append("Design review: %s" % review_text(state["design"]))
    if state["progress"]["total"]:
        lines.append("Plan progress: {done}/{total} steps".format(**state["progress"]))
    if state["fasttrack"]:
        lines.append("Fast-track is active for this session.")
    links = []
    for stage in sdlc.STAGES:
        artifact = state["stages"].get(stage)
        if artifact and artifact["sha256"]:
            path = os.path.join(p.root, artifact["path"]).replace(">", "%3E")
            links.append("[%s.md](<%s>)" % (stage, path))
    if state["pr"]:
        links.append("[Pull request](%s)" % state["pr"]["url"])
    if links:
        lines.extend(["", " · ".join(links)])
    if not sid:
        lines.extend(["", "Session context is unavailable. Refresh through trusted Codex hooks "
                      "before using action buttons."])
    lines.append("")
    lines.extend(followup(action["label"], action["prompt"]) for action in actions(state, token, sid))
    lines.append(followup("Refresh SDLC", "sdlc ui refresh"))
    return "\n".join(lines)


def render_html(p, sid=None, language="en"):
    """Render an inline fragment; actions only send human-confirmed chat requests."""
    def label(text):
        return html.escape(translate(text, language), quote=True)

    def button(text, prompt, primary=False):
        return ('<button type="button" class="btn%s" data-prompt="%s">%s</button>' %
                (" btn-primary" if primary else "", html.escape(prompt, quote=True), label(text)))

    content = []
    if p is None:
        title = label("Not enabled")
        content.append("<div>%s</div>" % label("Initialize the workflow in this repository."))
        offered = [{"label": "Initialize SDLC", "prompt":
                    "Use $ai-sdlc:init to enable the SDLC workflow in this repository."}]
        refresh = "Use $ai-sdlc:status to show the current SDLC status only."
    else:
        state, token = view(p, sid)
        title = html.escape(state["active"], quote=True) if state["active"] else label("No active feature")
        offered = actions(state, token, sid)
        refresh = "sdlc ui refresh"
        if state["preview"]:
            content.extend("<div>%s</div>" % html.escape(line) for line in preview_lines(state["preview"], language))
    if p is not None and not state["preview"]:
        if state["active"]:
            content.append('<div class="sdlc-stages">%s</div>' % "".join(
                '<span class="viz-badge">%s: %s</span>' %
                (stage.title(), label(state["stages"][stage]["state"])) for stage in sdlc.STAGES))
        done, total = state["progress"]["done"], state["progress"]["total"]
        if total:
            content.append(
                '<div class="sdlc-progress"><div>%s · <span class="tabular-nums">%d/%d</span> %s</div>'
                '<div class="progress" role="progressbar" aria-label="%s" aria-valuenow="%d" '
                'aria-valuemin="0" aria-valuemax="%d"><div class="progress-bar" style="width:%.2f%%">'
                '</div></div></div>' %
                (label("Plan progress"), done, total, label("steps"), label("Plan progress"),
                 done, total, 100 * done / total))
        verify = state["verify"]["last"]
        verification = "not run" if verify is None else ("passed" if verify["ok"] else "failed")
        if not state["verify"]["commands"]:
            verification = "not configured"
        verification = label(verification)
        if verify and verify["ok"] and not state["verify"]["current"]:
            verification += " (%s)" % label("previous change")
        details = [("Code changes", label(state["code_gate"])),
                   ("Tests", label("locked" if state["tests_locked"] else "unlocked")),
                   ("Verification", verification), ("Review", label(review_text(state["review"]))),
                   ("Security", label(review_text(state["security"])))]
        if state.get("test_review_required"):
            details.extend([("Test design", label(review_text(state["test_design"]))),
                            ("Test review", label(review_text(state["test_review"])))])
        if state.get("readiness"):
            details.append(("Risk", label(state["risk"])))
            details.append(("PR readiness", label(publication(state))))
        if design_shown(state):
            details.insert(0, ("Design review", label(review_text(state["design"]))))
        content.append('<dl class="sdlc-details">%s</dl>' % "".join(
            '<div><dt>%s:</dt><dd>%s</dd></div>' % (label(key), value) for key, value in details))
        if state["fasttrack"]:
            content.append("<div>%s</div>" % label("Fast-track is active."))
        documents = []
        for stage in sdlc.STAGES:
            artifact = state["stages"].get(stage)
            if artifact and artifact["sha256"]:
                path = os.path.join(p.root, artifact["path"])
                documents.append(button(stage + ".md",
                    "Open this SDLC document in Codex without modifying it: " + json.dumps(path)))
        # Web links remain ordinary links; file buttons request opening through the
        # chat bridge because sandboxed fragments cannot navigate local file paths.
        if state["pr"] and re.match(r"^https?://", state["pr"]["url"], re.I):
            documents.append('<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' %
                             (html.escape(state["pr"]["url"], quote=True), label("Pull request")))
        if documents:
            content.append('<div class="sdlc-files">%s</div>' % "".join(documents))
        if not sid:
            content.append("<div>%s</div>" % label(
                "Session context is unavailable. Refresh through trusted Codex hooks to enable actions."))

    controls = [button(action["label"], action["prompt"], primary=index == 0)
                for index, action in enumerate(offered)]
    controls.append(button("Refresh SDLC", refresh))
    replacements = {
        "LANG": html.escape(language, quote=True), "TITLE": title,
        "CONTENT": "\n".join(content), "ACTIONS": "\n".join(controls),
        "ACTIONS_LABEL": label("Actions"), "SNAPSHOT": label("Snapshot. Refresh to see changes."),
        "UNAVAILABLE": label("This client cannot send actions from this card. Type this command in the chat:"),
        "PENDING": label("Confirm the request in Codex."),
        "SENT": label("Check the request in the chat. This card remains a snapshot."),
        "FAILED": label("The request was not confirmed. Retry or type this command in the chat:"),
    }
    with open(os.path.join(sdlc.PLUGIN_ROOT, "assets", "codex-status.html"), encoding="utf-8") as source:
        template = source.read()
    return re.sub(r"@@([A-Z_]+)@@", lambda match: replacements[match.group(1)], template)


def render_text(p, sid, language):
    """Terminal-safe status without client directives, HTML or replayable action tokens."""
    def label(text):
        return translate(text, language)

    if not p:
        return "SDLC · %s\n$ai-sdlc:init" % label("Not enabled")
    state, token = view(p, sid)
    lines = ["SDLC · " + (state["active"] or label("No active feature"))]
    if state["preview"]:
        return "\n".join(lines + preview_lines(state["preview"], language))
    if state["active"]:
        lines.append(" · ".join("%s %s" % (stage, label(info["state"]))
                                for stage, info in state["stages"].items()))
    if state["progress"]["total"]:
        lines.append(label("Plan progress") + " {done}/{total}".format(**state["progress"]))
    check = verification_text(state["verify"])
    for key, value in (("Code changes", state["code_gate"]),
                       ("Tests", "locked" if state["tests_locked"] else "unlocked"),
                       ("Verification", check), ("Review", review_text(state["review"])),
                       ("Security", review_text(state["security"]))):
        lines.append("%s · %s" % (label(key), label(value)))
    if state.get("readiness"):
        lines.append(label("Risk") + " · " + label(state["risk"]))
        lines.append(label("PR readiness") + " · " + label(publication(state)))
    if state.get("test_review_required"):
        lines.append(label("Test design") + " · " + label(review_text(state["test_design"])))
        lines.append(label("Test review") + " · " + label(review_text(state["test_review"])))
    if design_shown(state):
        lines.append(label("Design review") + " · " + label(review_text(state["design"])))
    if state["fasttrack"]:
        lines.append(label("Fast-track is active."))
    if state["pr"]:
        lines.append(state["pr"]["url"])
    for item in actions(state, token, sid):
        command = item["command"] or "$ai-sdlc:" + item["skill"]
        lines.append("%s · %s" % (label(item["label"]), command.split(" --feature ")[0]))
    return "\n".join(lines)


def chat(p, argv):
    parser = argparse.ArgumentParser(prog="sdlc chat")
    parser.add_argument("--session")
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--html", action="store_true", help="emit an inline interactive fragment")
    formats.add_argument("--widget", action="store_true", help="emit a compact read-only inline snapshot")
    formats.add_argument("--text", action="store_true", help="emit plain terminal text")
    parser.add_argument("--desktop", action="store_true", help="include bundled macOS Codex readiness in --widget")
    parser.add_argument("--language", choices=("en", "uk", "ru"), default="en")
    try:
        args = parser.parse_args(argv)
        if args.desktop and not args.widget:
            parser.error("--desktop requires --widget")
        if args.widget and args.session is not None and not re.fullmatch(r"[a-zA-Z0-9_.-]+", args.session):
            parser.error("Invalid SDLC session ID")
    except SystemExit as exc:
        return exc.code
    if args.widget:
        from codex_widget import render_widget
        print(render_widget(p, args.session, args.language, args.desktop))
    elif args.html or args.text:
        print((render_html if args.html else render_text)(p, args.session, args.language))
    else:
        print(render(p, args.session))
    return 0


def resolve_action(p, sid, line):
    """Resolve a human chat click to a normal user command or a skill request."""
    match = sdlc.USER_CMD.match(line)
    if not match or match.group(1).lower() != "ui":
        return line, None
    args = (match.group(2) or "").split()
    if args == ["refresh"]:
        return "", "[SDLC] Show the refreshed chat status only. Do not start or resume implementation."
    if len(args) != 3 or not sid:
        return "", "[SDLC] Invalid chat action. Refresh the SDLC card; no action was performed."
    action_id, target, shown = args
    state, current = view(p, sid)
    selected = next((a for a in actions(state, current, sid)
                     if a["id"] == action_id and a["target"] == target), None)
    if shown != current or selected is None:
        p.audit("ui-stale", action=action_id, feature=target, session=sid)
        return "", ("[SDLC] This chat button is stale: the feature, document, code, lock, or session "
                    "changed. No action was performed. Show a fresh card and wait for the user "
                    "to select its action; do not approve or execute the old request yourself.")
    p.audit("ui-action", action=action_id, feature=target, session=sid)
    if selected["command"]:
        return selected["command"], None
    skill, _, argument = selected["skill"].partition(" ")
    return "", ("[SDLC] The user selected `%s` for feature `%s`. Use the ai-sdlc:%s skill%s. "
                "Follow its existing gates and authorization requirements." %
                (action_id, target, skill, " with argument `" + argument + "`" if argument else ""))


def widget_target(p, data, filename):
    """Suggest an existing Desktop thread directory. The hook never writes the fragment."""
    sid = data["session_id"]
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if os.name != "posix" or not home.is_absolute() or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", sid):
        return None
    # A resumed thread can have a different date from today's new conversations.
    days = [date.today().strftime("%Y/%m/%d")]
    transcript = data.get("transcript_path")
    if isinstance(transcript, str):
        parts = Path(transcript).parent.parts[-3:]
        day = "/".join(parts)
        if re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", day):
            days.insert(0, day)
    for day in dict.fromkeys(days):
        relative = Path("visualizations") / day / sid
        folder = home / relative
        target = folder / filename
        try:
            if (folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)
                    and folder.resolve(strict=True) == home.resolve(strict=True) / relative
                    and p.rel(str(folder)) is None and not os.path.lexists(target)
                    and not re.search(r"[\x00-\x1f]", str(target))):
                return str(target)
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def widget_output(p, data, cli):
    """Keep the exact destination visible to PreToolUse. Never ask it to evaluate shell code."""
    command = cli + " chat --session " + shlex.quote(data["session_id"]) + " --widget"
    filename = "sdlc-widget-" + secrets.token_hex(10) + ".html"
    target = widget_target(p, data, filename)
    options = "Add --language uk or ru as appropriate and --desktop for bundled macOS Codex."
    if target:
        command = "umask 077 && set -C && " + command + " > " + shlex.quote(target)
        reference = json.dumps({"path": target}, ensure_ascii=False, separators=(",", ":"))
        return ("Check the path against this thread's writable visualization root. If it matches, run "
                "this command separately, keeping the literal path unchanged. " + options +
                " Insert flags before >. No shell variables, substitutions, or extra commands.\n" + command +
                "\nOn success include the following line in the final reply.\nvisualize" + reference + "\n")
    return ("Run " + command + " alone without shell redirection. " + options +
            " Use apply_patch to add stdout unchanged as " + filename +
            " under this thread's supplied writable visualization root outside the repository. "
            'Embed visualize{"path":"/absolute/path/to/file.html"} on its own line using the actual path. ')


def widget_request(p, data, *, mode=None, after_tool=False):
    """Offer one snapshot per eligible turn. A context hint is never a display receipt."""
    sid = data.get("session_id")
    if not sid or data.get("agent_id") or data.get("agent_type"):
        return ""
    auto = p.cfg["codex_auto_panel"] and mode is None
    turn = data.get("turn_id")
    waiting = "codex_widget_waiting"
    if after_tool:
        # Fast path for the many tools that cannot start a new feature.
        if not auto:
            return ""
        sess = p.session(sid)
        if not sess.get(waiting) or not sess.get("active"):
            return ""
    with p.transaction():
        sess = p.session(sid)
        if after_tool:
            if not sess.get(waiting) or not sess.get("active"):
                return ""
            # Some clients omit the turn ID on one or both kinds of event.
            if turn and sess[waiting] not in (True, turn):
                return ""
        slug = p.active(sid) if auto else None
        fast = bool(sess.get("fasttrack"))
        count = (sum(not p.is_done(f) for f in p.features()) if auto and not slug and not fast else 0)
        # Only a turn that began without open work needs a post-tool hint.
        # Claim it under the session lock, even when parallel tools finish together.
        pending = (turn or True) if auto and not (slug or fast or count) else None
        if sess.get(waiting) != pending:
            if pending is None:
                sess.pop(waiting, None)
            else:
                sess[waiting] = pending
            p.save_session(sid, sess)
    cli = shlex.quote(os.path.join(sdlc.PLUGIN_ROOT, "bin", "sdlc"))
    if mode == "panel":
        return ("[SDLC panel] Show the read-only live panel only. Follow ai-sdlc:status. Run "
                + cli + " panel --session " + shlex.quote(sid) +
                " with an early yield. Do not start implementation or approve anything.")
    if mode == "widget":
        intent = "Show only the read-only snapshot. Do not start implementation or approve anything."
        fallback = "Use chat --text with the same session if inline display is unavailable."
    elif auto and not pending:
        intent = ("For this interactive Codex Desktop reply, answer the user first and append one compact "
                  "status widget at the bottom, even for a short reply. Skip for automation, terminals, "
                  "a full SDLC card, a constrained output format or if the user declines.")
        label = slug or "Open features · %d" % count
        local = slug and os.path.lexists(p.fdir(slug))
        if local:
            label += " · " + p.current_stage(slug)[0].title()
        if fast:
            label = (label + " · " if slug else "") + "Fast-track"
        fallback = ("If inline rendering is unavailable, use one localized status line "
                    "(SDLC · " + label + "). Refresh it if the task changed.")
        if slug and not local:
            fallback += " Include any read-only worktree notice and its stage from the SDLC context."
    else:
        return ""
    return ("[SDLC widget] " + intent + " Use workdir " + shlex.quote(p.root) + ". " +
            widget_output(p, data, cli) + "Never open a tab or start a listener. "
            "If the supplied directory is missing or mismatched, use text. " + fallback)


def prompt_context(p, sid, card=False):
    cli = shlex.quote(os.path.join(sdlc.PLUGIN_ROOT, "bin", "sdlc"))
    session = " --session " + shlex.quote(sid) if sid else ""
    hint = "[SDLC CLI] %s <command>%s (for every session command). " % (cli, session)
    if not card:
        return hint + "Use ai-sdlc:status at decision points or on request. Otherwise keep status brief."
    return (hint + "[SDLC chat UI] Run " + cli + " chat" + session + " --html"
            " (add --language uk or ru as appropriate). Save the exact output to a new file in the task's "
            "visualization directory or, only if Git ignores it, " + shlex.quote(os.path.join(p.art, "_ui")) +
            '. Otherwise use --text. Embed it as visualize{"path":"/absolute/path/sdlc-status.html"}. '
            "Never execute button prompts. Do not add cards to subagent reports. "
            "Without inline rendering use --text instead of --html.")
