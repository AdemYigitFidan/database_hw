import psycopg


class DemoFailure(Exception):
    pass


COUNTS = ("SELECT (SELECT COUNT(*) FROM lessons) AS lessons, "
          "(SELECT COUNT(*) FROM lesson_participants) AS participants")


def run_booking_demo(conn, student_id, teacher_id, subject_id, lesson_date, slot, classroom_id,
                     simulate_failure):
    """Run the booking transaction step by step and record every step for the demo page."""
    steps = []

    def step(label, sql, params=None):
        steps.append({"label": label, "sql": sql, "status": "ok", "note": ""})
        try:
            return conn.execute(sql, params)
        except psycopg.Error as exc:
            steps[-1].update(status="failed", note=exc.diag.message_primary or str(exc))
            raise

    before = conn.execute(COUNTS).fetchone()
    committed, message, lesson_id = False, "", None
    try:
        with conn.transaction():
            steps.append({"label": "Start transaction", "sql": "BEGIN", "status": "ok", "note": ""})
            step("Lock the student row",
                 "SELECT student_id FROM students WHERE student_id = %(sid)s FOR UPDATE",
                 {"sid": student_id})
            if step("Check the payment", "SELECT 1 FROM payments WHERE student_id = %(sid)s",
                    {"sid": student_id}).fetchone() is None:
                steps[-1].update(status="failed", note="The student has not paid the registration fee.")
                raise DemoFailure("No payment.")
            steps[-1]["note"] = "paid"
            lesson_id = step(
                "Insert the lesson",
                "INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, "
                "lesson_date, slot, is_public) VALUES (%(t)s, %(s)s, %(c)s, %(sid)s, %(d)s, %(slot)s, false) "
                "RETURNING lesson_id",
                {"t": teacher_id, "s": subject_id, "c": classroom_id, "sid": student_id,
                 "d": lesson_date, "slot": slot}).fetchone()["lesson_id"]
            steps[-1]["note"] = f"lesson_id = {lesson_id}"
            step("Insert the participant",
                 "INSERT INTO lesson_participants (lesson_id, student_id) VALUES (%(l)s, %(sid)s)",
                 {"l": lesson_id, "sid": student_id})
            inside = step("Count rows inside the transaction", COUNTS).fetchone()
            steps[-1]["note"] = (f"lessons = {inside['lessons']}, participants = {inside['participants']} "
                                 "(other sessions do not see these rows yet)")
            if simulate_failure:
                steps.append({"label": "Simulated failure", "sql": "-- after both INSERTs",
                              "status": "failed", "note": "Requested on the form"})
                raise DemoFailure("Simulated failure after both INSERTs.")
        steps.append({"label": "Commit", "sql": "COMMIT", "status": "ok", "note": "both rows are saved"})
        committed, message = True, "Both rows were saved together."
    except (DemoFailure, psycopg.Error) as exc:
        for s in steps:            # writes that did run are undone by the rollback
            if s["status"] == "ok" and s["sql"].startswith("INSERT"):
                s.update(status="undone", note=s["note"] + " (undone by ROLLBACK)")
        steps.append({"label": "Roll back", "sql": "ROLLBACK", "status": "ok", "note": "nothing is saved"})
        reason = exc.diag.message_primary if isinstance(exc, psycopg.Error) else str(exc)
        message = f"Nothing was saved. Reason: {reason}"
    return {"committed": committed, "message": message, "steps": steps,
            "lesson_id": lesson_id if committed else None,
            "before": before, "after": conn.execute(COUNTS).fetchone()}
