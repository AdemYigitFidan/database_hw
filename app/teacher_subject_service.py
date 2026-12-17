LESSONS_OF_PAIR = """
SELECT COUNT(*) AS lessons,
       COUNT(*) FILTER (WHERE status = 'active'
                          AND lesson_date + make_interval(hours => slot) > localtimestamp) AS upcoming
FROM lessons WHERE teacher_id = %(t)s AND subject_id = %(s)s;
"""


def add_subject_by_name(conn, teacher_id, name):
    """A teacher types a subject name: the subject is created if missing, then linked to the teacher."""
    with conn.transaction():
        row = conn.execute(
            "INSERT INTO subjects (name) VALUES (%(name)s) ON CONFLICT DO NOTHING RETURNING subject_id",
            {"name": name.strip()}).fetchone()
        if row is None:  # a subject with exactly this name already exists
            row = conn.execute("SELECT subject_id FROM subjects WHERE name = %(name)s",
                               {"name": name.strip()}).fetchone()
        conn.execute(
            "INSERT INTO teacher_subjects (teacher_id, subject_id) VALUES (%(t)s, %(s)s) "
            "ON CONFLICT DO NOTHING", {"t": teacher_id, "s": row["subject_id"]})
    return row["subject_id"]


def drop_subject(conn, teacher_id, subject_id):
    """Remove a subject from a teacher. If the teacher has lessons in it (past or upcoming),
    the composite foreign key (ON DELETE RESTRICT) refuses it and psycopg raises
    ForeignKeyViolation (fk_lessons_teacher_subject). Show LESSONS_OF_PAIR in the message."""
    return conn.execute("DELETE FROM teacher_subjects WHERE teacher_id = %(t)s AND subject_id = %(s)s",
                        {"t": teacher_id, "s": subject_id}).rowcount
