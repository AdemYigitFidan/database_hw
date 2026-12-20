"""SQL used by the student, teacher and principal pages (tested against db/schema.sql + db/seed.sql)."""

# ---- student ------------------------------------------------------------------
BOOKABLE_SUBJECTS = """
SELECT s.subject_id, s.name FROM subjects s
WHERE EXISTS (SELECT 1 FROM teacher_subjects ts WHERE ts.subject_id = s.subject_id)
ORDER BY s.name;
"""

MY_LESSONS = """
SELECT l.lesson_id, l.lesson_date, l.slot, l.status, l.is_public,
       sub.name AS subject, tu.full_name AS teacher, c.name AS classroom,
       (l.owner_student_id = %(student_id)s) AS is_owner,
       l.lesson_date + make_interval(hours => l.slot) > localtimestamp AS is_upcoming,
       l.lesson_date + make_interval(hours => l.slot) - localtimestamp > interval '24 hours' AS can_cancel
FROM lesson_participants p
JOIN lessons l    ON l.lesson_id = p.lesson_id
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN teachers t   ON t.teacher_id = l.teacher_id
JOIN users tu     ON tu.user_id = t.user_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
WHERE p.student_id = %(student_id)s
ORDER BY l.lesson_date DESC, l.slot DESC;
"""

CANCEL_LOCK = """
SELECT lesson_id, owner_student_id, status,
       lesson_date + make_interval(hours => slot) - localtimestamp > interval '24 hours' AS can_cancel
FROM lessons WHERE lesson_id = %(lesson_id)s FOR UPDATE;
"""

CANCEL_UPDATE = """
UPDATE lessons SET status = 'cancelled', cancelled_at = CURRENT_TIMESTAMP
WHERE lesson_id = %(lesson_id)s AND status = 'active';
"""

LEAVE_DELETE = """
DELETE FROM lesson_participants p USING lessons l
WHERE p.lesson_id = l.lesson_id AND p.lesson_id = %(lesson_id)s AND p.student_id = %(student_id)s
  AND l.owner_student_id <> %(student_id)s AND l.status = 'active'
  AND l.lesson_date + make_interval(hours => l.slot) - localtimestamp > interval '24 hours';
"""

# ---- teacher ------------------------------------------------------------------
TEACHER_LESSONS = """
SELECT l.lesson_id, l.lesson_date, l.slot, l.status, l.is_public, sub.name AS subject, c.name AS classroom,
       c.capacity, COUNT(p.student_id) AS participant_count,
       l.lesson_date + make_interval(hours => l.slot) > localtimestamp AS is_upcoming,
       string_agg(su.full_name, ', ' ORDER BY su.full_name) AS students
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
LEFT JOIN students st ON st.student_id = p.student_id
LEFT JOIN users su    ON su.user_id = st.user_id
WHERE l.teacher_id = %(teacher_id)s
GROUP BY l.lesson_id, sub.name, c.name, c.capacity
ORDER BY l.lesson_date DESC, l.slot;
"""

# ---- principal ----------------------------------------------------------------
DAILY_PROGRAM = """
SELECT l.slot, l.lesson_id, l.status, l.is_public, sub.name AS subject,
       tu.full_name AS teacher, c.name AS classroom, c.capacity,
       COUNT(p.student_id) AS participant_count,
       string_agg(su.full_name, ', ' ORDER BY su.full_name) AS students
FROM lessons l
JOIN subjects sub ON sub.subject_id = l.subject_id
JOIN teachers t   ON t.teacher_id = l.teacher_id
JOIN users tu     ON tu.user_id = t.user_id
JOIN classrooms c ON c.classroom_id = l.classroom_id
LEFT JOIN lesson_participants p ON p.lesson_id = l.lesson_id
LEFT JOIN students st ON st.student_id = p.student_id
LEFT JOIN users su    ON su.user_id = st.user_id
WHERE l.lesson_date = %(day)s
GROUP BY l.lesson_id, sub.name, tu.full_name, c.name, c.capacity
ORDER BY l.slot, c.name;
"""

TEACHERS_ADMIN = """
SELECT t.teacher_id, u.full_name, u.email, t.phone, t.hired_on,
       string_agg(s.name, ', ' ORDER BY s.name) AS subjects,
       (SELECT COUNT(*) FROM lessons l WHERE l.teacher_id = t.teacher_id) AS lesson_count
FROM teachers t JOIN users u ON u.user_id = t.user_id
LEFT JOIN teacher_subjects ts ON ts.teacher_id = t.teacher_id
LEFT JOIN subjects s ON s.subject_id = ts.subject_id
GROUP BY t.teacher_id, u.full_name, u.email, t.phone, t.hired_on
ORDER BY u.full_name;
"""

# lessons per subject for one teacher: shown next to the checkboxes on the edit form,
# because a subject that still has lessons cannot be removed (fk_lessons_teacher_subject, RESTRICT)
TEACHER_SUBJECT_LESSONS = """
SELECT s.subject_id, s.name,
       (ts.teacher_id IS NOT NULL) AS assigned,
       (SELECT COUNT(*) FROM lessons l
        WHERE l.teacher_id = %(teacher_id)s AND l.subject_id = s.subject_id) AS lessons
FROM subjects s
LEFT JOIN teacher_subjects ts ON ts.subject_id = s.subject_id AND ts.teacher_id = %(teacher_id)s
ORDER BY s.name;
"""

SUBJECTS_ADMIN = """
SELECT s.subject_id, s.name,
       COUNT(ts.teacher_id) AS teacher_count,
       COUNT(ts.teacher_id) = 0 AS not_selectable,
       (SELECT COUNT(*) FROM lessons l WHERE l.subject_id = s.subject_id) AS lesson_count
FROM subjects s LEFT JOIN teacher_subjects ts ON ts.subject_id = s.subject_id
GROUP BY s.subject_id, s.name ORDER BY s.name;
"""

CLASSROOMS_ADMIN = """
SELECT c.classroom_id, c.name, c.capacity,
       COUNT(l.lesson_id) FILTER (WHERE l.status = 'active'
                                    AND l.lesson_date >= current_date) AS upcoming_lessons
FROM classrooms c
LEFT JOIN lessons l ON l.classroom_id = c.classroom_id
GROUP BY c.classroom_id
ORDER BY c.name;
"""

STUDENTS_ADMIN = """
SELECT st.student_id, u.full_name, u.email, st.grade_level,
       EXISTS (SELECT 1 FROM payments pay WHERE pay.student_id = st.student_id) AS has_paid,
       (SELECT COUNT(*) FROM lesson_participants p JOIN lessons l ON l.lesson_id = p.lesson_id
        WHERE p.student_id = st.student_id AND l.status = 'active'
          AND l.lesson_date + make_interval(hours => l.slot) > localtimestamp) AS active_upcoming_lessons
FROM students st JOIN users u ON u.user_id = st.user_id
ORDER BY u.full_name;
"""

TEACHER_ONE = """
SELECT t.teacher_id, u.full_name, u.email, t.phone, t.hired_on
FROM teachers t JOIN users u ON u.user_id = t.user_id
WHERE t.teacher_id = %(teacher_id)s;
"""

CLASSROOM_ONE = """
SELECT classroom_id, name, capacity FROM classrooms WHERE classroom_id = %(classroom_id)s;
"""

# ---- teacher subjects ---------------------------------------------------------
TEACHER_SUBJECTS = """
SELECT s.subject_id, s.name,
       (SELECT COUNT(*) FROM lessons l
        WHERE l.teacher_id = ts.teacher_id AND l.subject_id = s.subject_id) AS lessons
FROM teacher_subjects ts JOIN subjects s ON s.subject_id = ts.subject_id
WHERE ts.teacher_id = %(teacher_id)s
ORDER BY s.name;
"""

SUBJECTS_NOT_TAUGHT = """
SELECT s.subject_id, s.name FROM subjects s
WHERE NOT EXISTS (SELECT 1 FROM teacher_subjects ts
                  WHERE ts.subject_id = s.subject_id AND ts.teacher_id = %(teacher_id)s)
ORDER BY s.name;
"""

# booking confirm page: the teacher must give the subject
PAIR_NAMES = """
SELECT u.full_name AS teacher, s.name AS subject
FROM teacher_subjects ts
JOIN teachers t ON t.teacher_id = ts.teacher_id
JOIN users u    ON u.user_id = t.user_id
JOIN subjects s ON s.subject_id = ts.subject_id
WHERE ts.teacher_id = %(teacher_id)s AND ts.subject_id = %(subject_id)s;
"""
