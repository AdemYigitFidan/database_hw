from datetime import date, timedelta

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from . import db
from .auth_utils import role_required
from .demo_service import run_booking_demo

bp = Blueprint("demo", __name__)

STUDENT_OPTIONS = """
SELECT st.student_id, u.full_name,
       EXISTS (SELECT 1 FROM payments p WHERE p.student_id = st.student_id) AS has_paid
FROM students st JOIN users u ON u.user_id = st.user_id
ORDER BY u.full_name;
"""

PAIR_OPTIONS = """
SELECT ts.teacher_id, ts.subject_id, u.full_name AS teacher, s.name AS subject
FROM teacher_subjects ts
JOIN teachers t ON t.teacher_id = ts.teacher_id
JOIN users u    ON u.user_id = t.user_id
JOIN subjects s ON s.subject_id = ts.subject_id
ORDER BY u.full_name, s.name;
"""

# every classroom; the ones that already have a lesson at the chosen time are marked busy
# (choosing one is allowed: uq_classroom_slot then rolls the transaction back)
CLASSROOM_OPTIONS = """
SELECT c.classroom_id, c.name, c.capacity,
       EXISTS (SELECT 1 FROM lessons l
               WHERE l.classroom_id = c.classroom_id AND l.lesson_date = %(d)s
                 AND l.slot = %(slot)s AND l.status = 'active') AS busy
FROM classrooms c
ORDER BY c.name;
"""

# Ready-made inputs for the four scenarios (same order as db/transaction_demo.sql, plus D) (computed from the current data)
PRESET_BASE = """
SELECT (SELECT MIN(student_id) FROM payments) AS paid_student,
       (SELECT MIN(st.student_id) FROM students st
        WHERE NOT EXISTS (SELECT 1 FROM payments p WHERE p.student_id = st.student_id)) AS unpaid_student,
       (SELECT MAX(lesson_date) FROM lessons) AS last_day,
       (SELECT classroom_id FROM classrooms ORDER BY name LIMIT 1) AS classroom_id;
"""

FIRST_PAIR = "SELECT teacher_id, subject_id FROM teacher_subjects ORDER BY teacher_id, subject_id LIMIT 1;"

# an upcoming lesson whose teacher is busy, a classroom that is free then, and a paid student who is free then
PRESET_BUSY_TEACHER = """
SELECT * FROM (
    SELECT l.teacher_id, l.subject_id, l.lesson_date, l.slot,
           (SELECT c.classroom_id FROM classrooms c
            WHERE NOT EXISTS (SELECT 1 FROM lessons x WHERE x.classroom_id = c.classroom_id
                                AND x.lesson_date = l.lesson_date AND x.slot = l.slot AND x.status = 'active')
            ORDER BY c.name LIMIT 1) AS classroom_id,
           (SELECT MIN(p.student_id) FROM payments p
            WHERE NOT EXISTS (SELECT 1 FROM lesson_participants lp JOIN lessons y ON y.lesson_id = lp.lesson_id
                              WHERE lp.student_id = p.student_id AND y.lesson_date = l.lesson_date
                                AND y.slot = l.slot AND y.status = 'active')) AS student_id
    FROM lessons l
    WHERE l.status = 'active' AND l.lesson_date + make_interval(hours => l.slot) > localtimestamp
    ORDER BY l.lesson_date, l.slot
) AS candidates
WHERE classroom_id IS NOT NULL AND student_id IS NOT NULL
LIMIT 1;
"""


def _presets():
    base = db.query_one(PRESET_BASE)
    pair = db.query_one(FIRST_PAIR)
    today = db.today()
    day = max(base["last_day"] or today, today) + timedelta(days=1)
    if day.isoweekday() == 7:                       # no lessons on Sundays
        day += timedelta(days=1)
    free = {"pair": f"{pair['teacher_id']}-{pair['subject_id']}", "lesson_date": day.isoformat(),
            "slot": "10", "classroom_id": str(base["classroom_id"])}
    presets = [
        {"label": "A. Paid student, free slot → COMMIT",
         "args": {**free, "student_id": str(base["paid_student"])}},
        {"label": "B. Student who has not paid → ROLLBACK (business rule)",
         "args": {**free, "student_id": str(base["unpaid_student"])}},
    ]
    busy = db.query_one(PRESET_BUSY_TEACHER)
    if busy:
        presets.append({
            "label": "C. Teacher already has a lesson then → ROLLBACK (uq_teacher_slot)",
            "args": {"student_id": str(busy["student_id"]),
                     "pair": f"{busy['teacher_id']}-{busy['subject_id']}",
                     "lesson_date": busy["lesson_date"].isoformat(), "slot": str(busy["slot"]),
                     "classroom_id": str(busy["classroom_id"])}})
    presets.append({"label": "D. Paid student, failure after both INSERTs → ROLLBACK (atomicity)",
                    "args": {**free, "student_id": str(base["paid_student"]), "simulate": "on"}})
    return presets


def _parse(form):
    """Return the transaction inputs from the form, or None when something is missing or invalid."""
    try:
        teacher_id, subject_id = (int(x) for x in form.get("pair", "").split("-"))
        return {"student_id": int(form["student_id"]), "teacher_id": teacher_id, "subject_id": subject_id,
                "lesson_date": date.fromisoformat(form["lesson_date"]), "slot": int(form["slot"]),
                "classroom_id": int(form["classroom_id"]), "simulate_failure": form.get("simulate") == "on"}
    except (KeyError, ValueError):
        return None


def _chosen_time(form):
    try:
        return date.fromisoformat(form.get("lesson_date", "")), int(form.get("slot", ""))
    except ValueError:
        return None, None


@bp.route("/admin/transaction-demo", methods=["GET", "POST"])
@role_required("principal")
def transaction():
    form = request.form if request.method == "POST" else request.args
    result = None
    if request.method == "POST":
        inputs = _parse(form)
        if inputs is None:
            flash("Fill in every field.", "error")
        else:
            result = run_booking_demo(db.get_conn(), **inputs)
            if result["lesson_id"]:                     # remember it so it can be undone
                session["demo_lessons"] = session.get("demo_lessons", []) + [result["lesson_id"]]
    day, slot = _chosen_time(form)
    return render_template("demo/transaction.html", form=form, result=result, presets=_presets(),
                           students=db.query(STUDENT_OPTIONS), pairs=db.query(PAIR_OPTIONS),
                           classrooms=db.query(CLASSROOM_OPTIONS, {"d": day, "slot": slot}),
                           time_known=day is not None, slots=range(9, 20),
                           saved=len(session.get("demo_lessons", [])))


@bp.post("/admin/transaction-demo/undo")
@role_required("principal")
def undo():
    """Delete the lessons this page saved in this session (participants go with them: CASCADE)."""
    ids = session.pop("demo_lessons", [])
    deleted = db.execute("DELETE FROM lessons WHERE lesson_id = ANY(%(ids)s)", {"ids": ids}) if ids else 0
    flash(f"Removed {deleted} lesson(s) saved by the demo.", "success")
    return redirect(url_for("demo.transaction"))
