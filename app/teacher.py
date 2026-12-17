import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db
from . import page_queries as pq
from .auth_utils import role_required
from .teacher_subject_service import LESSONS_OF_PAIR, add_subject_by_name, drop_subject

bp = Blueprint("teacher", __name__, url_prefix="/teacher")


@bp.get("/")
@role_required("teacher")
def lessons():
    # teacher_id always comes from the session, never from the URL or a form
    rows = db.query(pq.TEACHER_LESSONS, {"teacher_id": g.user["teacher_id"]})
    upcoming = [r for r in rows if r["status"] == "active" and r["is_upcoming"]]
    upcoming.sort(key=lambda r: (r["lesson_date"], r["slot"]))       # soonest first
    past = [r for r in rows if r["status"] == "active" and not r["is_upcoming"]]
    cancelled = [r for r in rows if r["status"] == "cancelled"]
    return render_template("teacher/lessons.html", upcoming=upcoming, past=past, cancelled=cancelled)


@bp.route("/subjects", methods=["GET", "POST"])
@role_required("teacher")
def subjects():
    tid = g.user["teacher_id"]
    if request.method == "POST":
        try:
            if request.form.get("action") == "new":          # type a new subject name
                name = request.form.get("name", "").strip()
                if not name:
                    flash("Enter a subject name.", "error")
                else:
                    add_subject_by_name(db.get_conn(), tid, name)
                    flash(f"{name} was added to your subjects.", "success")
            else:                                              # choose an existing subject
                subject_id = request.form.get("subject_id", type=int)
                if subject_id is None:
                    flash("Choose a subject.", "error")
                else:
                    db.execute("INSERT INTO teacher_subjects (teacher_id, subject_id) "
                               "VALUES (%(t)s, %(s)s) ON CONFLICT DO NOTHING", {"t": tid, "s": subject_id})
                    flash("The subject was added to your subjects.", "success")
        except (psycopg.errors.IntegrityError, psycopg.errors.DataError) as exc:
            flash(db.db_error_message(exc), "error")
        return redirect(url_for("teacher.subjects"))
    return render_template("teacher/subjects.html",
                           mine=db.query(pq.TEACHER_SUBJECTS, {"teacher_id": tid}),
                           others=db.query(pq.SUBJECTS_NOT_TAUGHT, {"teacher_id": tid}))


@bp.route("/subjects/<int:subject_id>/drop", methods=["GET", "POST"], endpoint="drop_subject")
@role_required("teacher")
def drop_subject_view(subject_id):
    tid = g.user["teacher_id"]
    subject = db.query_one(
        "SELECT s.subject_id, s.name FROM teacher_subjects ts JOIN subjects s ON s.subject_id = ts.subject_id "
        "WHERE ts.teacher_id = %(t)s AND ts.subject_id = %(s)s", {"t": tid, "s": subject_id})
    if subject is None:
        abort(404)
    counts = db.query_one(LESSONS_OF_PAIR, {"t": tid, "s": subject_id})
    if request.method == "POST":
        try:
            drop_subject(db.get_conn(), tid, subject_id)
        except psycopg.errors.ForeignKeyViolation:      # fk_lessons_teacher_subject (RESTRICT)
            flash(f"You cannot drop {subject['name']}: you have {counts['lessons']} lessons in it.", "error")
        else:
            flash(f"{subject['name']} was removed from your subjects.", "success")
        return redirect(url_for("teacher.subjects"))
    return render_template("teacher/drop.html", subject=subject, counts=counts)
