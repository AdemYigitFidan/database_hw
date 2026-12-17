"""Minimal CSRF protection (K26): every POST form carries a per-session token."""
import hmac
import secrets

from flask import abort, request, session


def csrf_token():
    """Used in templates: <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">"""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    if request.method != "POST":
        return
    expected = session.get("csrf_token")
    sent = request.form.get("csrf_token", "")
    if not expected or not hmac.compare_digest(sent, expected):
        abort(400, "Invalid or missing CSRF token.")


def init_csrf(app):
    app.before_request(check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token
