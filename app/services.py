"""Student booking transactions. Lock order everywhere: student -> lesson -> classroom."""


class BookingError(Exception):
    pass


FREE_SLOTS = """
SELECT t.teacher_id, u.full_name AS teacher_name, s.slot
FROM teacher_subjects ts
JOIN teachers t ON t.teacher_id = ts.teacher_id
JOIN users u    ON u.user_id = t.user_id
CROSS JOIN generate_series(9, 19) AS s(slot)
WHERE ts.subject_id = %(subject_id)s
  AND %(lesson_date)s::date + make_interval(hours => s.slot) > localtimestamp
  AND NOT EXISTS (SELECT 1 FROM lessons l
                  WHERE l.teacher_id = t.teacher_id AND l.lesson_date = %(lesson_date)s
                    AND l.slot = s.slot AND l.status = 'active')
  AND NOT EXISTS (SELECT 1 FROM lessons l
                  JOIN lesson_participants p ON p.lesson_id = l.lesson_id
                  WHERE p.student_id = %(student_id)s AND l.lesson_date = %(lesson_date)s
                    AND l.slot = s.slot AND l.status = 'active')
  AND EXISTS (SELECT 1 FROM classrooms c
              WHERE NOT EXISTS (SELECT 1 FROM lessons l
                                WHERE l.classroom_id = c.classroom_id
                                  AND l.lesson_date = %(lesson_date)s
                                  AND l.slot = s.slot AND l.status = 'active'))
ORDER BY u.full_name, s.slot;
"""

OPEN_LESSONS = """
SELECT l.lesson_id, l.slot, u.full_name AS teacher_name, c.name AS classroom,
       c.capacity, COUNT(p.student_id) AS participants
FROM lessons l
JOIN teachers t   ON t.teacher_id = l.teacher_id
JOIN users u      ON u.user_id = t.user_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE l.subject_id = %(subject_id)s AND l.lesson_date = %(lesson_date)s
  AND l.status = 'active' AND l.is_public
  AND l.lesson_date + make_interval(hours => l.slot) > localtimestamp
  AND NOT EXISTS (SELECT 1 FROM lesson_participants me
                  WHERE me.lesson_id = l.lesson_id AND me.student_id = %(student_id)s)
GROUP BY l.lesson_id, u.full_name, c.name, c.capacity
HAVING COUNT(p.student_id) < c.capacity
ORDER BY l.slot;
"""

FREE_CLASSROOMS = """
SELECT c.classroom_id, c.name, c.capacity
FROM classrooms c
WHERE NOT EXISTS (SELECT 1 FROM lessons l
                  WHERE l.classroom_id = c.classroom_id AND l.lesson_date = %(lesson_date)s
                    AND l.slot = %(slot)s AND l.status = 'active')
ORDER BY c.name;
"""

STUDENT_BUSY = """
SELECT 1 FROM lessons l JOIN lesson_participants p ON p.lesson_id = l.lesson_id
WHERE p.student_id = %(sid)s AND l.lesson_date = %(d)s AND l.slot = %(slot)s AND l.status = 'active';
"""


def _lock_paid_student(conn, student_id, action):
    conn.execute("SELECT student_id FROM students WHERE student_id = %(sid)s FOR UPDATE",
                 {"sid": student_id})
    if not conn.execute("SELECT 1 FROM payments WHERE student_id = %(sid)s",
                        {"sid": student_id}).fetchone():
        raise BookingError(f"You must pay the registration fee before {action}.")


def book_lesson(conn, student_id, teacher_id, subject_id, lesson_date, slot, classroom_id, is_public):
    """Booking transaction: lessons + lesson_participants together, or nothing."""
    with conn.transaction():
        _lock_paid_student(conn, student_id, "booking a lesson")
        ok = conn.execute(
            "SELECT %(d)s::date + make_interval(hours => %(slot)s) > localtimestamp AS future, "
            "%(d)s::date <= current_date + 60 AS in_range, "
            "extract(isodow FROM %(d)s::date) <> 7 AS not_sunday",
            {"d": lesson_date, "slot": slot}).fetchone()
        if not ok["not_sunday"]:
            raise BookingError("There are no lessons on Sundays.")   # friendly message; chk_lessons_not_sunday also blocks it
        if not ok["future"]:
            raise BookingError("Lessons cannot be booked in the past.")
        if not ok["in_range"]:
            raise BookingError("Lessons can be booked at most 60 days in advance.")
        if conn.execute(STUDENT_BUSY, {"sid": student_id, "d": lesson_date, "slot": slot}).fetchone():
            raise BookingError("You already have a lesson at this time.")
        if classroom_id is None:  # "any classroom": the first free classroom by name
            row = conn.execute(FREE_CLASSROOMS, {"lesson_date": lesson_date, "slot": slot}).fetchone()
            if row is None:
                raise BookingError("No classroom is free at this time.")
            classroom_id = row["classroom_id"]
        lesson_id = conn.execute(
            "INSERT INTO lessons (teacher_id, subject_id, classroom_id, owner_student_id, "
            "lesson_date, slot, is_public) VALUES (%(t)s, %(s)s, %(c)s, %(sid)s, %(d)s, %(slot)s, %(pub)s) "
            "RETURNING lesson_id",
            {"t": teacher_id, "s": subject_id, "c": classroom_id, "sid": student_id,
             "d": lesson_date, "slot": slot, "pub": is_public}).fetchone()["lesson_id"]
        conn.execute("INSERT INTO lesson_participants (lesson_id, student_id) VALUES (%(l)s, %(sid)s)",
                     {"l": lesson_id, "sid": student_id})
    return lesson_id


def join_lesson(conn, student_id, lesson_id, pause=None):
    """Join a public lesson. The lesson row is locked so two students cannot take the last seat;
    the classroom row is share-locked so the principal cannot lower the capacity meanwhile.
    `pause` exists only for the race test."""
    with conn.transaction():
        _lock_paid_student(conn, student_id, "joining a lesson")
        lesson = conn.execute(
            "SELECT l.lesson_id, l.lesson_date, l.slot, l.status, l.is_public, c.capacity, "
            "l.lesson_date + make_interval(hours => l.slot) > localtimestamp AS future "
            "FROM lessons l JOIN classrooms c ON c.classroom_id = l.classroom_id "
            "WHERE l.lesson_id = %(l)s FOR UPDATE OF l FOR SHARE OF c", {"l": lesson_id}).fetchone()
        if pause:
            pause()
        if (lesson is None or lesson["status"] != "active" or not lesson["is_public"]
                or not lesson["future"]):
            raise BookingError("You cannot join this lesson.")
        if conn.execute(STUDENT_BUSY, {"sid": student_id, "d": lesson["lesson_date"],
                                       "slot": lesson["slot"]}).fetchone():
            raise BookingError("You already have a lesson at this time.")
        count = conn.execute("SELECT COUNT(*) AS n FROM lesson_participants WHERE lesson_id = %(l)s",
                             {"l": lesson_id}).fetchone()["n"]
        if count >= lesson["capacity"]:
            raise BookingError("This lesson is full.")
        conn.execute("INSERT INTO lesson_participants (lesson_id, student_id) VALUES (%(l)s, %(sid)s)",
                     {"l": lesson_id, "sid": student_id})


MAX_ACTIVE_PARTICIPANTS = """
SELECT COALESCE(MAX(cnt), 0) AS max_participants
FROM (SELECT COUNT(*) AS cnt
      FROM lessons l JOIN lesson_participants p ON p.lesson_id = l.lesson_id
      WHERE l.classroom_id = %(classroom_id)s AND l.status = 'active'
        AND l.lesson_date + make_interval(hours => l.slot) > localtimestamp
      GROUP BY l.lesson_id) AS x;
"""
