import re
from datetime import date, timedelta
from pathlib import Path

import psycopg
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from . import db
from . import page_queries as pq
from .analytics_charts import build_visual
from .auth_utils import role_required
from .services import MAX_ACTIVE_PARTICIPANTS

bp = Blueprint("admin", __name__, url_prefix="/admin")

# errors a form submission can cause in the database (constraint, too long value, bad type)
FORM_ERRORS = (psycopg.errors.IntegrityError, psycopg.errors.DataError)


class CapacityError(Exception):
    pass


QUERIES_FILE = Path(__file__).resolve().parent.parent / "db" / "queries.sql"

# English headings for the page; a query that is not listed shows the title from queries.sql
QUERY_TITLES = {
    "teacher_rank": "Top 3 teachers in each subject (CTE + RANK)",
    "daily_running_total": "Lessons per day: running total, overall average, change from the previous day "
                           "(CTE + window functions)",
    "classroom_utilization": "Classroom utilization: active lessons / (lesson days × 11 slots) (multi-step CTE)",
    "students_without_lessons": "Students without any active lesson (NOT EXISTS + UNION ALL)",
    "busy_teachers": "Teachers with more lessons than the average (CTE + HAVING + subquery)",
    "popular_public_lessons": "Public lessons that are at least 50% full (GROUP BY + HAVING)",
    "weekly_cancel_rate": "Weekly cancellation rate and change from the previous week, last 12 weeks (CTE + LAG)",
    "first_lesson_per_student": "Each student's first active lesson (CTE + ROW_NUMBER)",
}


# ---- Daily Schedule -------------------------------------------------------------

@bp.get("/")
@role_required("principal")
def program():
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        day = db.today()
    rows = db.query(pq.DAILY_PROGRAM, {"day": day})
    return render_template("admin/program.html", day=day, rows=rows,
                           prev=day - timedelta(days=1), next=day + timedelta(days=1))


# ---- Teachers -------------------------------------------------------------------

def _teacher_form_values():
    f = request.form
    return {
        "name": f.get("full_name", "").strip(),
        "email": f.get("email", "").strip().lower(),
        "password": f.get("password", ""),
        "phone": f.get("phone", "").strip() or None,
        "hired_raw": f.get("hired_on", "").strip(),
        "subject_ids": f.getlist("subject_ids", type=int),
    }


def _check_teacher_form(v, new):
    """Return an error message, or None. Also turns hired_on into a date (None when empty)."""
    if not v["name"] or not v["email"]:
        return "Full name and email are required."
    if (new or v["password"]) and len(v["password"]) < 8:
        return "The password must be at least 8 characters."
    try:
        v["hired_on"] = date.fromisoformat(v["hired_raw"]) if v["hired_raw"] else None
    except ValueError:
        return "Invalid hire date."
    return None


@bp.get("/teachers")
@role_required("principal")
def teachers():
    return render_template("admin/teachers.html", teachers=db.query(pq.TEACHERS_ADMIN))


@bp.route("/teachers/new", methods=["GET", "POST"])
@role_required("principal")
def teacher_new():
    subjects = db.query(pq.TEACHER_SUBJECT_LESSONS, {"teacher_id": None})
    if request.method == "GET":
        return render_template("admin/teacher_form.html", teacher=None, subjects=subjects,
                               form={}, chosen=set())
    v = _teacher_form_values()
    error = _check_teacher_form(v, new=True)
    if error is None:
        try:
            # users + teachers + teacher_subjects: all rows or none
            with db.get_conn().transaction():
                user_id = db.query_one(
                    "INSERT INTO users (email, password_hash, full_name, role) "
                    "VALUES (%(email)s, %(hash)s, %(name)s, 'teacher') RETURNING user_id",
                    {"email": v["email"], "hash": generate_password_hash(v["password"]),
                     "name": v["name"]})["user_id"]
                teacher_id = db.query_one(
                    "INSERT INTO teachers (user_id, phone, hired_on) "
                    "VALUES (%(user_id)s, %(phone)s, COALESCE(%(hired)s::date, CURRENT_DATE)) "
                    "RETURNING teacher_id",
                    {"user_id": user_id, "phone": v["phone"], "hired": v["hired_on"]})["teacher_id"]
                with db.get_conn().cursor() as cur:
                    cur.executemany(
                        "INSERT INTO teacher_subjects (teacher_id, subject_id) VALUES (%(t)s, %(s)s)",
                        [{"t": teacher_id, "s": sid} for sid in v["subject_ids"]])
        except FORM_ERRORS as exc:
            error = db.db_error_message(exc)
    if error:
        flash(error, "error")
        return render_template("admin/teacher_form.html", teacher=None, subjects=subjects,
                               form=request.form, chosen=set(v["subject_ids"])), 400
    flash(f"Teacher {v['name']} was added.", "success")
    return redirect(url_for("admin.teachers"))


@bp.route("/teachers/<int:teacher_id>/edit", methods=["GET", "POST"])
@role_required("principal")
def teacher_edit(teacher_id):
    teacher = db.query_one(pq.TEACHER_ONE, {"teacher_id": teacher_id})
    if teacher is None:
        abort(404)
    subjects = db.query(pq.TEACHER_SUBJECT_LESSONS, {"teacher_id": teacher_id})
    if request.method == "GET":
        return render_template("admin/teacher_form.html", teacher=teacher, subjects=subjects,
                               form={**teacher, "hired_on": teacher["hired_on"].isoformat()},
                               chosen={s["subject_id"] for s in subjects if s["assigned"]})
    v = _teacher_form_values()
    error = _check_teacher_form(v, new=False)
    if error is None:
        p = {"t": teacher_id, "name": v["name"], "email": v["email"], "phone": v["phone"],
             "hired": v["hired_on"], "keep": v["subject_ids"]}
        try:
            with db.get_conn().transaction():
                db.execute("UPDATE users SET full_name = %(name)s, email = %(email)s "
                           "WHERE user_id = (SELECT user_id FROM teachers WHERE teacher_id = %(t)s)", p)
                if v["password"]:
                    db.execute("UPDATE users SET password_hash = %(hash)s "
                               "WHERE user_id = (SELECT user_id FROM teachers WHERE teacher_id = %(t)s)",
                               {"t": teacher_id, "hash": generate_password_hash(v["password"])})
                # an empty hire date keeps the current one
                db.execute("UPDATE teachers SET phone = %(phone)s, "
                           "hired_on = COALESCE(%(hired)s::date, hired_on) "
                           "WHERE teacher_id = %(t)s", p)
                # removing a subject that still has lessons fails (RESTRICT) -> the whole edit rolls back
                db.execute("DELETE FROM teacher_subjects WHERE teacher_id = %(t)s "
                           "AND NOT (subject_id = ANY(%(keep)s))", p)
                with db.get_conn().cursor() as cur:
                    cur.executemany(
                        "INSERT INTO teacher_subjects (teacher_id, subject_id) VALUES (%(t)s, %(s)s) "
                        "ON CONFLICT DO NOTHING",
                        [{"t": teacher_id, "s": sid} for sid in v["subject_ids"]])
        except FORM_ERRORS as exc:
            error = db.db_error_message(exc)
    if error:
        flash(error, "error")
        return render_template("admin/teacher_form.html", teacher=teacher, subjects=subjects,
                               form=request.form, chosen=set(v["subject_ids"])), 400
    flash(f"Teacher {v['name']} was updated.", "success")
    return redirect(url_for("admin.teachers"))


@bp.post("/teachers/<int:teacher_id>/delete")
@role_required("principal")
def teacher_delete(teacher_id):
    try:
        # CASCADE removes teachers + teacher_subjects; lessons stop it (RESTRICT)
        deleted = db.execute(
            "DELETE FROM users WHERE user_id = (SELECT user_id FROM teachers WHERE teacher_id = %(t)s)",
            {"t": teacher_id})
    except psycopg.errors.ForeignKeyViolation:
        flash("This teacher has lessons, so they cannot be deleted.", "error")
    else:
        flash("The teacher was deleted." if deleted else "Teacher not found.",
              "success" if deleted else "error")
    return redirect(url_for("admin.teachers"))


# ---- Subjects -------------------------------------------------------------------

@bp.route("/subjects", methods=["GET", "POST"])
@role_required("principal")
def subjects():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("Enter a subject name.", "error")
        else:
            try:
                db.execute("INSERT INTO subjects (name) VALUES (%(name)s)", {"name": name})
                flash(f"Subject {name} was added.", "success")
            except FORM_ERRORS as exc:
                flash(db.db_error_message(exc), "error")
        return redirect(url_for("admin.subjects"))
    return render_template("admin/subjects.html", subjects=db.query(pq.SUBJECTS_ADMIN))


@bp.post("/subjects/<int:subject_id>/rename")
@role_required("principal")
def subject_rename(subject_id):
    name = request.form.get("name", "").strip()
    if not name:
        flash("Enter a subject name.", "error")
        return redirect(url_for("admin.subjects"))
    try:
        db.execute("UPDATE subjects SET name = %(name)s WHERE subject_id = %(id)s",
                   {"name": name, "id": subject_id})
        flash(f"The subject was renamed to {name}.", "success")
    except FORM_ERRORS as exc:
        flash(db.db_error_message(exc), "error")
    return redirect(url_for("admin.subjects"))


@bp.post("/subjects/<int:subject_id>/delete")
@role_required("principal")
def subject_delete(subject_id):
    try:
        # CASCADE removes it from the teachers; lessons in it stop the delete (RESTRICT)
        deleted = db.execute("DELETE FROM subjects WHERE subject_id = %(id)s", {"id": subject_id})
    except psycopg.errors.ForeignKeyViolation:
        flash("This subject has lessons, so it cannot be deleted.", "error")
    else:
        flash("The subject was deleted." if deleted else "Subject not found.",
              "success" if deleted else "error")
    return redirect(url_for("admin.subjects"))


# ---- Classrooms -----------------------------------------------------------------

@bp.route("/classrooms", methods=["GET", "POST"])
@role_required("principal")
def classrooms():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        capacity = request.form.get("capacity", type=int)
        if not name or capacity is None:
            flash("Enter a name and a capacity.", "error")
        else:
            try:
                db.execute("INSERT INTO classrooms (name, capacity) VALUES (%(name)s, %(capacity)s)",
                           {"name": name, "capacity": capacity})
                flash(f"Classroom {name} was added.", "success")
            except FORM_ERRORS as exc:
                flash(db.db_error_message(exc), "error")
        return redirect(url_for("admin.classrooms"))
    return render_template("admin/classrooms.html", classrooms=db.query(pq.CLASSROOMS_ADMIN))


@bp.route("/classrooms/<int:classroom_id>/edit", methods=["GET", "POST"])
@role_required("principal")
def classroom_edit(classroom_id):
    room = db.query_one(pq.CLASSROOM_ONE, {"classroom_id": classroom_id})
    if room is None:
        abort(404)
    if request.method == "GET":
        return render_template("admin/classroom_form.html", room=room, form=room)
    p = {"classroom_id": classroom_id, "name": request.form.get("name", "").strip(),
         "capacity": request.form.get("capacity", type=int)}
    error = None
    if not p["name"] or p["capacity"] is None:
        error = "Enter a name and a capacity."
    else:
        try:
            with db.get_conn().transaction():
                # FOR UPDATE waits for a student who is joining a lesson here (FOR SHARE)
                db.query_one("SELECT capacity FROM classrooms WHERE classroom_id = %(classroom_id)s "
                             "FOR UPDATE", p)
                most = db.query_one(MAX_ACTIVE_PARTICIPANTS, p)["max_participants"]
                if p["capacity"] < most:
                    raise CapacityError(f"An upcoming lesson in this classroom has {most} participants; "
                                        f"the capacity cannot go below that.")
                db.execute("UPDATE classrooms SET name = %(name)s, capacity = %(capacity)s "
                           "WHERE classroom_id = %(classroom_id)s", p)
        except CapacityError as exc:
            error = str(exc)
        except FORM_ERRORS as exc:
            error = db.db_error_message(exc)
    if error:
        flash(error, "error")
        return render_template("admin/classroom_form.html", room=room, form=request.form), 400
    flash(f"Classroom {p['name']} was updated.", "success")
    return redirect(url_for("admin.classrooms"))


@bp.post("/classrooms/<int:classroom_id>/delete")
@role_required("principal")
def classroom_delete(classroom_id):
    try:
        deleted = db.execute("DELETE FROM classrooms WHERE classroom_id = %(id)s", {"id": classroom_id})
    except psycopg.errors.ForeignKeyViolation:
        flash("This classroom has lessons, so it cannot be deleted.", "error")
    else:
        flash("The classroom was deleted." if deleted else "Classroom not found.",
              "success" if deleted else "error")
    return redirect(url_for("admin.classrooms"))


# ---- Students (read only) -------------------------------------------------------

@bp.get("/students")
@role_required("principal")
def students():
    return render_template("admin/students.html", students=db.query(pq.STUDENTS_ADMIN))


# ---- Analytics ------------------------------------------------------------------

def load_queries():
    """Split db/queries.sql at its "-- name: key | title" lines."""
    text = QUERIES_FILE.read_text(encoding="utf-8")
    queries = []
    for block in re.split(r"(?m)^-- name: ", text)[1:]:
        head, sql = block.split("\n", 1)
        key, title = [part.strip() for part in head.split("|", 1)]
        queries.append({"key": key, "title": QUERY_TITLES.get(key, title), "file_title": title,
                        "sql": sql.strip()})
    return queries


@bp.get("/analytics")
@role_required("principal")
def analytics():
    results = []
    for q in load_queries():
        try:
            cur = db.get_conn().execute(q["sql"])      # fixed query from the file, no user input
            rows = cur.fetchall()
            results.append({**q, "columns": [c.name for c in cur.description], "rows": rows,
                            "visual": build_visual(q["key"], rows)})
        except psycopg.Error as exc:
            results.append({**q, "columns": [], "rows": [], "visual": None, "error": exc.diag.message_primary})
    return render_template("admin/analytics.html", results=results)
