"""Phase 3 checks: student flows (payment, Book a Lesson, confirm, join, leave, cancel, My Lessons)
and teacher pages (My Lessons, My Subjects, drop). Run from the project root:
    .venv/bin/python tests/test_student_teacher.py
Creates zz-test students / subjects and removes them (and their lessons) at the end."""
import html as htmllib
import os
import re
import sys
from datetime import date, timedelta
from urllib.parse import parse_qsl, quote, urlsplit

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

import psycopg  # noqa: E402

from app import create_app  # noqa: E402

PW = os.environ.get("DEMO_PASSWORD", "1234")
results = []
added_pairs = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def sql(q, p=None):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        cur = c.execute(q, p)
        return cur.fetchall() if cur.description else None


def one(q, p=None):
    rows = sql(q, p)
    return rows[0][0] if rows else None


def cleanup():
    sql("DELETE FROM lessons WHERE owner_student_id IN (SELECT s.student_id FROM students s "
        "JOIN users u USING (user_id) WHERE u.email LIKE 'zz-test%%')")
    sql("DELETE FROM users WHERE email LIKE 'zz-test%%'")
    sql("DELETE FROM subjects WHERE name LIKE 'zz-test%%'")
    sql("DELETE FROM classrooms WHERE name LIKE 'zz-test%%'")
    for t, s in added_pairs:
        sql("DELETE FROM teacher_subjects WHERE teacher_id = %s AND subject_id = %s", (t, s))


def token_of(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(email, password=PW):
    c = app.test_client()
    r = c.post("/login", data={"email": email, "password": password,
                               "csrf_token": token_of(c.get("/login").get_data(as_text=True))})
    c.tok = token_of(c.get(r.location).get_data(as_text=True))
    return c


def register(n):
    c = app.test_client()
    r = c.post("/register", data={"full_name": f"zz-test Student {n}", "email": f"zz-test-s{n}@dershane.test",
                                  "password": "secret123", "grade_level": "11",
                                  "csrf_token": token_of(c.get("/register").get_data(as_text=True))})
    c.tok = token_of(c.get(r.location).get_data(as_text=True))
    c.sid = one("SELECT s.student_id FROM students s JOIN users u USING (user_id) WHERE u.email = %s",
                (f"zz-test-s{n}@dershane.test",))
    return c


def post(c, url, **data):
    return c.post(url, data={"csrf_token": c.tok, **data}, follow_redirects=True)


def text(r):
    return r.get_data(as_text=True)


def next_weekday(days_ahead):
    d = date.today() + timedelta(days=days_ahead)
    return d + timedelta(days=1) if d.isoweekday() == 7 else d


cleanup()
app = create_app()

# ---- sign up and payment (K24) -----------------------------------------------------
s1 = register(1)
r = s1.get("/student/")
check("new student: My Lessons 200 + not paid banner", r.status_code == 200 and "You have not paid" in text(r))
check("student menu has Book a Lesson and Registration Fee",
      ">Book a Lesson</a>" in text(r) and ">Registration Fee</a>" in text(r))
r = s1.get("/student/book")
check("unpaid -> Book a Lesson redirects to payment with next",
      r.status_code == 302 and r.location.startswith("/student/payment?next="), r.location)
r = s1.get(r.location)
check("payment page shows 1500 TL and Pay later", "1500 TL" in text(r) and "Pay later" in text(r))
r = s1.post("/student/payment", data={"csrf_token": s1.tok, "next": "/student/book?"})
check("pay -> back to Book a Lesson", r.status_code == 302 and r.location.startswith("/student/book"), r.location)
s1.post("/student/payment", data={"csrf_token": s1.tok})
check("double payment -> still one row of 1500",
      sql("SELECT amount FROM payments WHERE student_id = %s", (s1.sid,)) == [(1500,)])
r = s1.post("/student/payment", data={"csrf_token": s1.tok, "next": "https://evil.example"})
check("open redirect blocked", r.location == "/student/", r.location)
check("paid student: no banner", "You have not paid" not in text(s1.get("/student/")))

# ---- Book a Lesson --------------------------------------------------------------------
day = next_weekday(3)
subject_id = one("SELECT MIN(subject_id) FROM teacher_subjects")
r = s1.get(f"/student/book?subject_id={subject_id}&date={day.isoformat()}")
page = text(r)
links = [htmllib.unescape(h) for h in re.findall(r'href="(/student/book/confirm\?[^"]+)"', page)]
check("free slots listed", r.status_code == 200 and len(links) > 0, len(links))
args = dict(parse_qsl(urlsplit(links[0]).query))
r = s1.get(links[0])
check("confirm page: summary + Any classroom", "Confirm Booking" in text(r) and "Any classroom" in text(r))
before = one("SELECT count(*) FROM lessons")
r = post(s1, "/student/book/confirm", **args, classroom_id="", is_public="on")
check("book -> success message", "Your lesson has been booked." in text(r))
lesson = sql("SELECT lesson_id, is_public, status, owner_student_id FROM lessons "
             "WHERE owner_student_id = %s", (s1.sid,))
check("lesson + owner participant saved together",
      len(lesson) == 1 and lesson[0][1] is True and one("SELECT count(*) FROM lessons") == before + 1
      and one("SELECT count(*) FROM lesson_participants WHERE lesson_id = %s AND student_id = %s",
              (lesson[0][0], s1.sid)) == 1, lesson)
lid = lesson[0][0]
check("My Lessons lists it with Cancel lesson", "Cancel lesson" in text(s1.get("/student/")))
r = post(s1, "/student/book/confirm", **args, classroom_id="")
check("same time again -> 'already have a lesson'", "You already have a lesson at this time." in text(r))

r = s1.get(f"/student/book?subject_id={subject_id}&date={next_weekday(3 + (7 - next_weekday(3).isoweekday()))}")
sunday = date.today() + timedelta(days=(7 - date.today().isoweekday()) or 7)
r = s1.get(f"/student/book?subject_id={subject_id}&date={sunday.isoformat()}")
check("Sunday -> no lessons message", "There are no lessons on Sundays." in text(r))
r = s1.get(f"/student/book?subject_id={subject_id}&date={(date.today() + timedelta(days=61)).isoformat()}")
check("61 days ahead -> range message", "Choose a day between" in text(r))
past = date.today() - timedelta(days=2)
past = past - timedelta(days=1) if past.isoweekday() == 7 else past
r = post(s1, "/student/book/confirm", **{**args, "lesson_date": past.isoformat()}, classroom_id="")
check("POST a past day -> 'cannot be booked in the past'", "Lessons cannot be booked in the past." in text(r))
r = s1.get("/student/book/confirm?teacher_id=1&subject_id=999999&lesson_date=2026-12-21&slot=10")
check("confirm with a pair the teacher does not teach -> back to book", r.status_code == 302)

# ---- another student joins the public lesson ------------------------------------------
s2 = register(2)
r = post(s2, f"/student/lessons/{lid}/join", subject_id=str(subject_id), lesson_date=day.isoformat())
check("unpaid student cannot join", "You must pay the registration fee before joining a lesson." in text(r))
s2.post("/student/payment", data={"csrf_token": s2.tok})
r = s2.get(f"/student/book?subject_id={subject_id}&date={day.isoformat()}")
check("public lesson shown under Join", f"/student/lessons/{lid}/join" in text(r))
r = post(s2, f"/student/lessons/{lid}/join", subject_id=str(subject_id), lesson_date=day.isoformat())
check("join -> success", "You joined the lesson." in text(r))
check("2 participants now", one("SELECT count(*) FROM lesson_participants WHERE lesson_id = %s", (lid,)) == 2)
r = post(s2, f"/student/lessons/{lid}/join", subject_id=str(subject_id), lesson_date=day.isoformat())
check("join twice -> refused", "You already have a lesson at this time." in text(r))
check("joined lesson no longer offered to s2",
      f"/student/lessons/{lid}/join" not in text(s2.get(f"/student/book?subject_id={subject_id}&date={day}")))
check("s2 My Lessons shows Leave lesson", "Leave lesson" in text(s2.get("/student/")))

r = s2.post(f"/student/lessons/{lid}/cancel", data={"csrf_token": s2.tok})
check("participant cannot cancel someone else's lesson -> 403", r.status_code == 403, r.status_code)
r = post(s1, f"/student/lessons/{lid}/leave")
check("owner cannot leave own lesson", "You cannot leave this lesson" in text(r))
r = post(s2, f"/student/lessons/{lid}/leave")
check("participant leaves", "You left the lesson." in text(r)
      and one("SELECT count(*) FROM lesson_participants WHERE lesson_id = %s", (lid,)) == 1)

# ---- teacher sees the lesson --------------------------------------------------------
tid = one("SELECT teacher_id FROM lessons WHERE lesson_id = %s", (lid,))
temail = one("SELECT u.email FROM teachers t JOIN users u USING (user_id) WHERE t.teacher_id = %s", (tid,))
t = login(temail)
r = t.get("/teacher/")
check("teacher My Lessons shows the student", r.status_code == 200 and "zz-test Student 1" in text(r))
check("teacher menu has My Subjects", ">My Subjects</a>" in text(r))

# ---- cancel ---------------------------------------------------------------------------
r = post(s1, f"/student/lessons/{lid}/cancel")
check("owner cancels (> 24 h) -> cancelled",
      "The lesson has been cancelled." in text(r)
      and sql("SELECT status, cancelled_at IS NOT NULL FROM lessons WHERE lesson_id = %s", (lid,)) == [("cancelled", True)])
check("My Lessons: cancelled section has it", "Cancelled (1)" in text(s1.get("/student/")))
r = post(s1, f"/student/lessons/{lid}/cancel")
check("cancel again -> already cancelled", "already cancelled" in text(r))
check("cancel missing lesson -> 404", s1.post("/student/lessons/99999999/cancel",
                                               data={"csrf_token": s1.tok}).status_code == 404)

# 24-hour rule: a lesson that starts in less than 24 hours (tomorrow morning or later today)
soon = sql("""SELECT ts.teacher_id, ts.subject_id, d::date, s.slot
              FROM teacher_subjects ts
              CROSS JOIN generate_series(current_date, current_date + 1, interval '1 day') AS d
              CROSS JOIN generate_series(9, 19) AS s(slot)
              WHERE extract(isodow FROM d) <> 7
                AND d::date + make_interval(hours => s.slot) > localtimestamp + interval '1 hour'
                AND d::date + make_interval(hours => s.slot) < localtimestamp + interval '23 hours'
                AND NOT EXISTS (SELECT 1 FROM lessons l WHERE l.teacher_id = ts.teacher_id
                                  AND l.lesson_date = d::date AND l.slot = s.slot AND l.status = 'active')
                AND EXISTS (SELECT 1 FROM classrooms c WHERE NOT EXISTS (SELECT 1 FROM lessons l
                              WHERE l.classroom_id = c.classroom_id AND l.lesson_date = d::date
                                AND l.slot = s.slot AND l.status = 'active'))
              ORDER BY d, s.slot LIMIT 1""")
if soon:
    st, ss, sd, sslot = soon[0]
    r = post(s1, "/student/book/confirm", teacher_id=str(st), subject_id=str(ss), lesson_date=sd.isoformat(),
             slot=str(sslot), classroom_id="")
    soon_id = one("SELECT lesson_id FROM lessons WHERE owner_student_id = %s AND status = 'active'", (s1.sid,))
    check("book a lesson < 24 h away", soon_id is not None, text(r)[:200])
    check("My Lessons: 'Less than 24 hours left' instead of the button",
          "Less than 24 hours left" in text(s1.get("/student/")))
    r = post(s1, f"/student/lessons/{soon_id}/cancel")
    check("cancel < 24 h -> refused", "more than 24 hours in advance" in text(r)
          and one("SELECT status FROM lessons WHERE lesson_id = %s", (soon_id,)) == "active")
else:
    check("found a free slot less than 24 h away", False, "no slot")

# full lesson: a public lesson in a classroom with capacity 1
sql("INSERT INTO classrooms (name, capacity) VALUES ('zz-test Tiny', 1)")
tiny = one("SELECT classroom_id FROM classrooms WHERE name = 'zz-test Tiny'")
day2 = next_weekday(4)
page = text(s1.get(f"/student/book?subject_id={subject_id}&date={day2.isoformat()}"))
link = htmllib.unescape(re.findall(r'href="(/student/book/confirm\?[^"]+)"', page)[0])
r = post(s1, "/student/book/confirm", **dict(parse_qsl(urlsplit(link).query)), classroom_id=str(tiny),
         is_public="on")
full_id = one("SELECT lesson_id FROM lessons WHERE classroom_id = %s", (tiny,))
check("book a public lesson in the chosen classroom", full_id is not None, text(r)[:300])
check("full lesson is not offered under Join",
      f"/student/lessons/{full_id}/join" not in text(s2.get(f"/student/book?subject_id={subject_id}&date={day2}")))
r = post(s2, f"/student/lessons/{full_id}/join", subject_id=str(subject_id), lesson_date=day2.isoformat())
check("join a full lesson -> 'This lesson is full.'", "This lesson is full." in text(r)
      and one("SELECT count(*) FROM lesson_participants WHERE lesson_id = %s", (full_id,)) == 1)

# ---- teacher subjects -------------------------------------------------------------------
r = t.get("/teacher/subjects")
check("My Subjects 200", r.status_code == 200)
other = one("SELECT MIN(s.subject_id) FROM subjects s WHERE NOT EXISTS (SELECT 1 FROM teacher_subjects ts "
            "WHERE ts.subject_id = s.subject_id AND ts.teacher_id = %s)", (tid,))
if other:
    added_pairs.append((tid, other))
    r = post(t, "/teacher/subjects", action="existing", subject_id=str(other))
    check("add an existing subject", "was added" in text(r)
          and one("SELECT count(*) FROM teacher_subjects WHERE teacher_id = %s AND subject_id = %s", (tid, other)) == 1)
n_subjects = one("SELECT count(*) FROM subjects")
r = post(t, "/teacher/subjects", action="new", name="zz-test Astronomi")
check("type a new subject -> created and linked", "was added" in text(r)
      and one("SELECT count(*) FROM subjects") == n_subjects + 1
      and one("SELECT count(*) FROM teacher_subjects ts JOIN subjects s USING (subject_id) "
              "WHERE ts.teacher_id = %s AND s.name = 'zz-test Astronomi'", (tid,)) == 1)
existing_name = one("SELECT name FROM subjects WHERE subject_id = %s", (subject_id,))
post(t, "/teacher/subjects", action="new", name=existing_name)
check("typing an existing name does not duplicate it", one("SELECT count(*) FROM subjects") == n_subjects + 1)

busy_sid = one("SELECT subject_id FROM lessons WHERE teacher_id = %s LIMIT 1", (tid,))
r = t.get(f"/teacher/subjects/{busy_sid}/drop")
check("drop page for a subject with lessons explains why not", "You cannot drop" in text(r)
      and "<button" not in text(r).split("You cannot drop")[1].split("</div>")[0])
r = post(t, f"/teacher/subjects/{busy_sid}/drop")
check("POST drop with lessons -> refused with count", re.search(r"you have \d+ lessons in it", text(r)) is not None
      and one("SELECT count(*) FROM teacher_subjects WHERE teacher_id = %s AND subject_id = %s", (tid, busy_sid)) == 1)
astro = one("SELECT subject_id FROM subjects WHERE name = 'zz-test Astronomi'")
r = post(t, f"/teacher/subjects/{astro}/drop")
check("drop a subject without lessons", "was removed from your subjects" in text(r)
      and one("SELECT count(*) FROM teacher_subjects WHERE teacher_id = %s AND subject_id = %s", (tid, astro)) == 0)
check("drop a subject that is not mine -> 404", t.get(f"/teacher/subjects/{astro}/drop").status_code == 404)

# ---- RBAC --------------------------------------------------------------------------------
STUDENT_URLS = ["/student/", "/student/book", "/student/payment", "/student/book/confirm"]
TEACHER_URLS = ["/teacher/", "/teacher/subjects", f"/teacher/subjects/{busy_sid}/drop"]
check("teacher -> student pages 403", all(t.get(u).status_code == 403 for u in STUDENT_URLS))
check("student -> teacher pages 403", all(s1.get(u).status_code == 403 for u in TEACHER_URLS))
m = login("mudur@dershane.com")
check("principal -> student and teacher pages 403",
      all(m.get(u).status_code == 403 for u in STUDENT_URLS + TEACHER_URLS))
anon = app.test_client()
check("anonymous -> /login", all(anon.get(u).status_code == 302 for u in STUDENT_URLS + TEACHER_URLS))
r = s1.post(f"/student/lessons/{lid}/leave")
check("POST without token -> 400", r.status_code == 400)

cleanup()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
