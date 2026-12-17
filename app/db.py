import os

import psycopg
from flask import g
from psycopg.rows import dict_row


def get_conn():
    """One connection per request. Autocommit is on; multi-step writes go inside
    a `with get_conn().transaction():` block (BEGIN / COMMIT / ROLLBACK)."""
    if "conn" not in g:
        g.conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
                                 row_factory=dict_row)
    return g.conn


def close_conn(exc=None):
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


def query(sql, params=None):
    return get_conn().execute(sql, params).fetchall()


def query_one(sql, params=None):
    return get_conn().execute(sql, params).fetchone()


def execute(sql, params=None):
    return get_conn().execute(sql, params).rowcount


def today():
    """"Today" comes from the database, like every other time rule (24 hours, past lessons)."""
    return query_one("SELECT current_date AS today")["today"]


# constraint name (db/schema.sql) -> message shown to the user
MESSAGES = {
    "uq_users_email": "A user with this email address already exists.",
    "uq_subjects_name": "A subject with this name already exists.",
    "uq_classrooms_name": "A classroom with this name already exists.",
    "uq_payments_student": "The registration fee has already been paid.",
    "uq_teacher_slot": "The teacher already has another lesson at this time.",
    "uq_classroom_slot": "The selected classroom is already booked at this time.",
    "pk_lesson_participants": "You are already registered for this lesson.",
    "pk_teacher_subjects": "The teacher already teaches this subject.",
    # the composite FK protects both directions: a lesson needs a valid teacher-subject
    # pair, and a pair (or a teacher / subject) that still has lessons cannot be removed
    "fk_lessons_teacher_subject": "Not possible: this teacher-subject pair has lessons "
                                  "(or the teacher does not teach this subject).",
    "fk_lessons_classroom": "This classroom has lessons, so it cannot be deleted.",
    "fk_lessons_owner": "This student has opened lessons, so they cannot be deleted.",
    "chk_users_role": "Invalid role.",
    "chk_grade_level": "Grade level must be between 1 and 12.",
    "chk_capacity": "Capacity must be at least 1.",
    "chk_lessons_slot": "Lessons must start between 09:00 and 19:00.",
    "chk_lessons_not_sunday": "There are no lessons on Sundays.",
    "chk_lessons_status": "Invalid lesson status.",
    "chk_cancel_time": "Invalid lesson status.",
    "chk_payments_amount": "The payment amount must be positive.",
}


def db_error_message(exc):
    """Turn a psycopg error into a message that can be shown to the user."""
    name = getattr(exc.diag, "constraint_name", None)
    return MESSAGES.get(name, "The operation violates a database rule.")
