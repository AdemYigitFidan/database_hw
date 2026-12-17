from datetime import date, timedelta

import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db, services
from . import page_queries as pq
from .auth_utils import role_required

bp = Blueprint("student", __name__, url_prefix="/student")

FEE = 1500
BOOK_AHEAD_DAYS = 60


def safe_next(value):
    """Only return to in-app student pages (no open redirect)."""
    return value if value and value.startswith("/student") and "//" not in value else None


def has_paid(student_id):
    return db.query_one("SELECT 1 FROM payments WHERE student_id = %(sid)s", {"sid": student_id}) is not None


def back_to_book(form):
    """After a failed booking or join, go back to the same subject and day."""
    return redirect(url_for("student.book", subject_id=form.get("subject_id"), date=form.get("lesson_date")))


# ---- My Lessons -----------------------------------------------------------------

@bp.get("/")
@role_required("student")
def lessons():
    rows = db.query(pq.MY_LESSONS, {"student_id": g.user["student_id"]})
    upcoming = [r for r in rows if r["status"] == "active" and r["is_upcoming"]]
    upcoming.reverse()                                  # soonest first
    past = [r for r in rows if r["status"] == "active" and not r["is_upcoming"]]
    cancelled = [r for r in rows if r["status"] == "cancelled"]
    return render_template("student/lessons.html", upcoming=upcoming, past=past, cancelled=cancelled,
                           paid=has_paid(g.user["student_id"]))


# ---- Registration Fee ---------------------------------------------------------------

@bp.route("/payment", methods=["GET", "POST"])
@role_required("student")
def payment():
    sid = g.user["student_id"]
    paid = db.query_one("SELECT amount FROM payments WHERE student_id = %(sid)s", {"sid": sid})
    next_url = safe_next(request.values.get("next"))
    if request.method == "POST":
        if paid is None:
            try:
                db.execute("INSERT INTO payments (student_id, amount) VALUES (%(sid)s, %(fee)s)",
                           {"sid": sid, "fee": FEE})
                flash("Payment received (simulation, 1500 TL).", "success")
            except psycopg.errors.UniqueViolation:   # double click: the payment already exists
                pass
        return redirect(next_url or url_for("student.lessons"))
    return render_template("student/payment.html", paid=paid, next=next_url, fee=FEE)


# ---- Book a Lesson ------------------------------------------------------------------

@bp.get("/book")
@role_required("student")
def book():
    sid = g.user["student_id"]
    if not has_paid(sid):                               # K24: payment is asked here, not at sign-up
        flash("Pay the registration fee to book a lesson.", "info")
        return redirect(url_for("student.payment", next=request.full_path))
    today = db.today()
    subject_id = request.args.get("subject_id", type=int)
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        day = None
    ctx = {"subjects": db.query(pq.BOOKABLE_SUBJECTS), "subject_id": subject_id, "day": day,
           "today": today, "last_day": today + timedelta(days=BOOK_AHEAD_DAYS),
           "notice": None, "slots": [], "open_lessons": []}
    if subject_id and day:
        if day.isoweekday() == 7:
            ctx["notice"] = "There are no lessons on Sundays."
        elif not today <= day <= ctx["last_day"]:
            ctx["notice"] = f"Choose a day between today and {ctx['last_day'].strftime('%d.%m.%Y')}."
        else:
            p = {"subject_id": subject_id, "lesson_date": day, "student_id": sid}
            ctx["slots"] = db.query(services.FREE_SLOTS, p)
            ctx["open_lessons"] = db.query(services.OPEN_LESSONS, p)
    return render_template("student/book.html", **ctx)


@bp.route("/book/confirm", methods=["GET", "POST"])
@role_required("student")
def book_confirm():
    if request.method == "POST":
        f = request.form
        try:
            services.book_lesson(
                db.get_conn(), g.user["student_id"],
                f.get("teacher_id", type=int), f.get("subject_id", type=int),
                date.fromisoformat(f.get("lesson_date", "")), f.get("slot", type=int),
                f.get("classroom_id", type=int) or None,      # empty = any classroom
                f.get("is_public") == "on")
        except services.BookingError as exc:
            flash(str(exc), "error")
            return back_to_book(f)
        except (psycopg.errors.IntegrityError, ValueError) as exc:
            flash(db.db_error_message(exc) if isinstance(exc, psycopg.Error) else "Invalid form.", "error")
            return back_to_book(f)
        flash("Your lesson has been booked.", "success")
        return redirect(url_for("student.lessons"))

    a = request.args
    teacher_id, subject_id, slot = (a.get("teacher_id", type=int), a.get("subject_id", type=int),
                                    a.get("slot", type=int))
    try:
        day = date.fromisoformat(a.get("lesson_date", ""))
    except ValueError:
        day = None
    names = db.query_one(pq.PAIR_NAMES, {"teacher_id": teacher_id, "subject_id": subject_id})
    if names is None or day is None or slot is None:
        flash("Choose a subject, a day and a time first.", "error")
        return redirect(url_for("student.book"))
    classrooms = db.query(services.FREE_CLASSROOMS, {"lesson_date": day, "slot": slot})
    return render_template("student/confirm.html", names=names, teacher_id=teacher_id,
                           subject_id=subject_id, day=day, slot=slot, classrooms=classrooms)


@bp.post("/lessons/<int:lesson_id>/join")
@role_required("student")
def join(lesson_id):
    try:
        services.join_lesson(db.get_conn(), g.user["student_id"], lesson_id)
    except services.BookingError as exc:
        flash(str(exc), "error")
        return back_to_book(request.form)
    except psycopg.errors.IntegrityError as exc:
        flash(db.db_error_message(exc), "error")
        return back_to_book(request.form)
    flash("You joined the lesson.", "success")
    return redirect(url_for("student.lessons"))


# ---- Cancel / Leave ---------------------------------------------------------------

@bp.post("/lessons/<int:lesson_id>/cancel")
@role_required("student")
def cancel(lesson_id):
    sid = g.user["student_id"]
    message, category = "The lesson has been cancelled.", "success"
    with db.get_conn().transaction():
        # lock order: student -> lesson
        db.query_one("SELECT student_id FROM students WHERE student_id = %(sid)s FOR UPDATE", {"sid": sid})
        lesson = db.query_one(pq.CANCEL_LOCK, {"lesson_id": lesson_id})
        if lesson is None:
            abort(404)
        if lesson["owner_student_id"] != sid:           # only the student who opened it
            abort(403)
        if lesson["status"] != "active":
            message, category = "This lesson is already cancelled.", "info"
        elif not lesson["can_cancel"]:
            message, category = "Lessons can only be cancelled more than 24 hours in advance.", "error"
        else:
            db.execute(pq.CANCEL_UPDATE, {"lesson_id": lesson_id})
    flash(message, category)
    return redirect(url_for("student.lessons"))


@bp.post("/lessons/<int:lesson_id>/leave")
@role_required("student")
def leave(lesson_id):
    # one statement: every condition (participant, not the owner, active, 24 hours) is in the WHERE
    if db.execute(pq.LEAVE_DELETE, {"lesson_id": lesson_id, "student_id": g.user["student_id"]}):
        flash("You left the lesson.", "success")
    else:
        flash("You cannot leave this lesson (24-hour rule, or you opened it).", "error")
    return redirect(url_for("student.lessons"))
