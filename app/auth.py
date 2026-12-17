import os

import psycopg
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .assistant import history

bp = Blueprint("auth", __name__)

HOME = {"student": "student.lessons", "teacher": "teacher.lessons", "principal": "admin.program"}

# Role switcher for the demo: one click logs in as a seed account. It still checks the
# account's password against DEMO_PASSWORD (.env), so it only works while that password is set.
DEMO_ACCOUNTS = {
    "principal": ("Principal", "mudur@dershane.com"),
    "teacher": ("Teacher", "hoca1@dershane.com"),
    "student": ("Student (paid)", "ogrenci1@dershane.com"),
    "unpaid": ("Student (not paid)", "ogrenci7@dershane.com"),
}

LOAD_USER_SQL = """
SELECT u.user_id, u.full_name, u.role, s.student_id, t.teacher_id
FROM users u
LEFT JOIN students s ON s.user_id = u.user_id
LEFT JOIN teachers t ON t.user_id = u.user_id
WHERE u.user_id = %(user_id)s;
"""


@bp.before_app_request
def load_user():
    user_id = session.get("user_id")
    g.user = db.query_one(LOAD_USER_SQL, {"user_id": user_id}) if user_id else None


@bp.get("/")
def index():
    if g.user is None:
        return redirect(url_for("auth.login"))
    return redirect(url_for(HOME[g.user["role"]]))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = db.query_one(
            "SELECT user_id, role, password_hash FROM users WHERE email = %(email)s",
            {"email": email})
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "error")   # do not reveal which one was wrong
            return render_template("auth/login.html", email=email, demo=_demo_accounts()), 401
        return _log_in(user)
    return render_template("auth/login.html", demo=_demo_accounts())


def _log_in(user):
    session.clear()
    session["user_id"] = user["user_id"]
    return redirect(url_for(HOME[user["role"]]))


def _demo_accounts():
    return DEMO_ACCOUNTS if os.environ.get("DEMO_PASSWORD") else {}


@bp.post("/login/demo")
def demo_login():
    account = DEMO_ACCOUNTS.get(request.form.get("account", ""))
    password = os.environ.get("DEMO_PASSWORD")
    user = account and password and db.query_one(
        "SELECT user_id, role, password_hash FROM users WHERE email = %(email)s", {"email": account[1]})
    if not user or not check_password_hash(user["password_hash"], password):
        flash("This demo account is not available.", "error")
        return redirect(url_for("auth.login"))
    return _log_in(user)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        form = request.form
        name = form.get("full_name", "").strip()
        email = form.get("email", "").strip().lower()      # stored in lower case
        password, phone = form.get("password", ""), form.get("phone", "").strip() or None
        grade = form.get("grade_level", type=int)
        if not name or not email or len(password) < 8 or grade is None:
            flash("Fill in all fields; the password must be at least 8 characters.", "error")
            return render_template("auth/register.html", form=form), 400
        try:
            with db.get_conn().transaction():          # users + students together, or nothing
                user_id = db.query_one(
                    "INSERT INTO users (email, password_hash, full_name, role) "
                    "VALUES (%(email)s, %(hash)s, %(name)s, 'student') RETURNING user_id",
                    {"email": email, "hash": generate_password_hash(password), "name": name},
                )["user_id"]
                db.execute(
                    "INSERT INTO students (user_id, phone, grade_level) "
                    "VALUES (%(user_id)s, %(phone)s, %(grade)s)",
                    {"user_id": user_id, "phone": phone, "grade": grade})
        except psycopg.errors.IntegrityError as exc:
            flash(db.db_error_message(exc), "error")
            return render_template("auth/register.html", form=form), 400
        session.clear()
        session["user_id"] = user_id
        # K24: the student browses freely; "Book a lesson" asks for the payment
        flash("Your account has been created. Pay the registration fee when you book your first lesson.",
              "info")
        return redirect(url_for("student.lessons"))
    return render_template("auth/register.html", form={})


@bp.post("/logout")
def logout():
    history.clear(session.get("assistant_id", ""))      # the chat history goes with the session
    session.clear()
    return redirect(url_for("auth.login"))
