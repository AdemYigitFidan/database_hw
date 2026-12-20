"""The assistant chat box: routes for the plain HTML form (and the fetch call made by static/assistant.js)."""
import secrets
from urllib.parse import urlsplit

from flask import Blueprint, g, jsonify, redirect, request, session

from . import history, llm
from ..auth_utils import role_required

bp = Blueprint("assistant", __name__, url_prefix="/assistant")

MAX_QUESTION = 500
MAX_ROWS = 50
HINT = "Please type a question (max 500 characters)."
ALL_ROLES = ("student", "teacher", "principal")


def _session_id():
    if "assistant_id" not in session:
        session["assistant_id"] = secrets.token_urlsafe(16)
    return session["assistant_id"]


def _safe_next(value):
    """Only a path on this site: starts with "/", not "//", no backslash tricks, no control
    characters (browsers drop tabs/newlines, so "/\\t/evil.com" would become "//evil.com")."""
    if (value and value.startswith("/") and not value.startswith(("//", "/\\"))
            and not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)):
        parts = urlsplit(value)
        if not parts.scheme and not parts.netloc:
            return value
    return "/"


def _bot_message(text, result=None):
    result = result or {}
    rows = result.get("rows")
    seconds = result.get("seconds")
    return {"who": "bot", "text": text, "sql": result.get("sql"), "params": result.get("params") or {},
            "columns": result.get("columns"), "rows": rows[:MAX_ROWS] if rows else rows,
            "attempts": result.get("attempts"),
            "seconds": round(seconds, 2) if isinstance(seconds, (int, float)) else seconds}


@bp.post("/ask")
@role_required(*ALL_ROLES)
def ask():
    question = request.form.get("question", "").strip()
    if not question or len(question) > MAX_QUESTION:
        bot = _bot_message(HINT)                       # no model call for an unusable question
    else:
        bot = _bot_message(*_answer(question))
    shown = question if len(question) <= MAX_QUESTION else question[:MAX_QUESTION] + "\u2026"
    user_msg = {"who": "user", "text": shown}      # rejected long input is kept short
    sid = _session_id()
    history.add(sid, user_msg)
    history.add(sid, bot)
    if "application/json" in request.headers.get("Accept", ""):
        return jsonify({"user": user_msg, "bot": bot})
    session["assistant_open"] = True                   # the next page shows the box open, once
    return redirect(_safe_next(request.form.get("next", "")))


def _answer(question):
    result = llm.answer(question, g.user)
    return result["text"], result


@bp.post("/clear")
@role_required(*ALL_ROLES)
def clear():
    history.clear(_session_id())
    session["assistant_open"] = True
    return redirect(_safe_next(request.form.get("next", "")))
