"""Phase 4 checks: principal panel (Daily Schedule, Teachers, Subjects, Classrooms, Students).
Run from the project root:  .venv/bin/python tests/test_admin.py
Uses DATABASE_URL from .env; test rows are named zz-test* and removed at the end."""
import os
import re
import sys
from datetime import date, timedelta

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

import psycopg  # noqa: E402

from app import create_app  # noqa: E402

PW = os.environ.get("DEMO_PASSWORD", "1234")
results = []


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
    # lessons first: a test student who still owns a lesson cannot be deleted (fk_lessons_owner)
    sql("DELETE FROM lessons WHERE owner_student_id IN (SELECT s.student_id FROM students s "
        "JOIN users u USING (user_id) WHERE u.email LIKE 'zz-test%%')")
    sql("DELETE FROM users WHERE email LIKE 'zz-test%%'")
    sql("DELETE FROM subjects WHERE name LIKE 'zz-test%%'")
    sql("DELETE FROM classrooms WHERE name LIKE 'zz-test%%'")


def client_for(email):
    c = app.test_client()
    html = c.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = c.post("/login", data={"email": email, "password": PW, "csrf_token": tok})
    # login clears the session, so the page after it carries a new token
    html = c.get(r.location).get_data(as_text=True)
    c.tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    return c


def post(c, url, **data):
    data.setdefault("csrf_token", c.tok)
    return c.post(url, data=data, follow_redirects=True)


cleanup()
app = create_app()
app.testing = True
c = client_for("mudur@dershane.com")

# ---- Daily Schedule ----------------------------------------------------------
busy_day = one("SELECT lesson_date FROM lessons GROUP BY lesson_date ORDER BY count(*) DESC LIMIT 1")
n_busy = one("SELECT count(*) FROM lessons WHERE lesson_date = %s", (busy_day,))
r = c.get(f"/admin/?date={busy_day.isoformat()}")
html = r.get_data(as_text=True)
check("schedule busy day 200 + lesson count", r.status_code == 200 and f"{n_busy} lessons" in html, n_busy)
check("schedule has prev/next links",
      f"date={(busy_day - timedelta(days=1)).isoformat()}" in html
      and f"date={(busy_day + timedelta(days=1)).isoformat()}" in html)
sunday = busy_day + timedelta(days=(6 - busy_day.weekday()))
r = c.get(f"/admin/?date={sunday.isoformat()}")
check("schedule Sunday message", b"There are no lessons on Sundays." in r.data, sunday)
r = c.get("/admin/?date=not-a-date")
check("schedule bad date -> today", r.status_code == 200 and date.today().strftime("%d.%m.%Y").encode() in r.data)
if one("SELECT count(*) FROM lessons WHERE lesson_date = %s AND status = 'cancelled'", (busy_day,)):
    check("cancelled lessons shown faded", b'class="cancelled"' in c.get(f"/admin/?date={busy_day}").data)

# ---- Teachers ----------------------------------------------------------------
r = c.get("/admin/teachers")
n_teachers = one("SELECT count(*) FROM teachers")
check("teachers list 200 with every teacher",
      r.status_code == 200 and r.get_data(as_text=True).count("/edit") == n_teachers, n_teachers)
check("GET /admin/teachers/new 200", c.get("/admin/teachers/new").status_code == 200)

subj = sql("SELECT subject_id FROM subjects ORDER BY subject_id LIMIT 3")
s1, s2, s3 = (row[0] for row in subj)
users_before = one("SELECT count(*) FROM users")

r = post(c, "/admin/teachers/new", full_name="zz-test Teacher", email=" ZZ-Test-T1@dershane.com ",
         password="secret123", phone="555", hired_on="", subject_ids=[str(s1), str(s2)])
check("add teacher -> success message", b"was added" in r.data, r.status_code)
row = sql("SELECT u.email, u.role, t.hired_on, u.password_hash <> 'secret123', "
          "(SELECT count(*) FROM teacher_subjects ts WHERE ts.teacher_id = t.teacher_id) "
          "FROM users u JOIN teachers t USING (user_id) WHERE u.email = 'zz-test-t1@dershane.com'")
check("users + teachers + 2 teacher_subjects in one go",
      row == [("zz-test-t1@dershane.com", "teacher", date.today(), True, 2)], row)
tid = one("SELECT teacher_id FROM teachers t JOIN users u USING (user_id) WHERE u.email = 'zz-test-t1@dershane.com'")

r = post(c, "/admin/teachers/new", full_name="zz-test Dup", email="zz-test-t1@dershane.com",
         password="secret123", subject_ids=[str(s1)])
check("duplicate email -> 400 already exists", r.status_code == 400 and b"already exists" in r.data, r.status_code)
r = post(c, "/admin/teachers/new", full_name="zz-test Short", email="zz-test-t2@dershane.com", password="123")
check("short password -> 400", r.status_code == 400 and b"at least 8" in r.data, r.status_code)
r = post(c, "/admin/teachers/new", full_name="zz-test BadSubj", email="zz-test-t3@dershane.com",
         password="secret123", subject_ids=[str(s1), "999999"])
check("unknown subject -> 400", r.status_code == 400, r.status_code)
check("unknown subject -> ROLLBACK (no users row)",
      one("SELECT count(*) FROM users WHERE email = 'zz-test-t3@dershane.com'") == 0)
check("failed adds left users unchanged", one("SELECT count(*) FROM users") == users_before + 1)

# edit: rename, add a subject, new password
r = c.get(f"/admin/teachers/{tid}/edit")
check("GET edit 200 with current values", r.status_code == 200 and b"zz-test Teacher" in r.data)
r = post(c, f"/admin/teachers/{tid}/edit", full_name="zz-test Teacher Edited", email="zz-test-t1@dershane.com",
         password="newsecret1", phone="", hired_on="2024-09-01", subject_ids=[str(s1), str(s3)])
check("edit -> success", b"was updated" in r.data, r.status_code)
row = sql("SELECT u.full_name, t.phone, t.hired_on, array_agg(ts.subject_id ORDER BY ts.subject_id) "
          "FROM teachers t JOIN users u USING (user_id) JOIN teacher_subjects ts USING (teacher_id) "
          "WHERE t.teacher_id = %s GROUP BY 1, 2, 3", (tid,))
check("edit saved name, phone NULL, date, subjects {s1, s3}",
      row == [("zz-test Teacher Edited", None, date(2024, 9, 1), sorted([s1, s3]))], row)
r = post(c, f"/admin/teachers/{tid}/edit", full_name="zz-test Teacher Edited", email="zz-test-t1@dershane.com",
         password="", phone="", hired_on="", subject_ids=[str(s1), str(s3)])
check("edit with empty hire date keeps the current one",
      one("SELECT hired_on FROM teachers WHERE teacher_id = %s", (tid,)) == date(2024, 9, 1))
c2 = app.test_client()
tok = re.search(r'name="csrf_token" value="([^"]+)"', c2.get("/login").get_data(as_text=True)).group(1)
r = c2.post("/login", data={"email": "zz-test-t1@dershane.com", "password": "newsecret1", "csrf_token": tok})
check("new password works", r.status_code == 302 and r.location == "/teacher/", r.status_code)

# a teacher with lessons: the subject with lessons is locked, removing it rolls the whole edit back
busy = sql("SELECT l.teacher_id, l.subject_id, u.full_name FROM lessons l "
           "JOIN teachers t ON t.teacher_id = l.teacher_id JOIN users u ON u.user_id = t.user_id LIMIT 1")[0]
btid, bsid, bname = busy
r = c.get(f"/admin/teachers/{btid}/edit")
check("edit form marks subject with lessons as locked", b"cannot be removed" in r.data)
bemail = one("SELECT email FROM users u JOIN teachers t USING (user_id) WHERE t.teacher_id = %s", (btid,))
r = post(c, f"/admin/teachers/{btid}/edit", full_name="zz-should-not-save", email=bemail,
         password="", phone="", hired_on="2020-01-01", subject_ids=[])
check("removing a subject with lessons -> 400 message", r.status_code == 400 and b"has lessons" in r.data,
      r.status_code)
check("... and the name change was rolled back",
      one("SELECT full_name FROM users u JOIN teachers t USING (user_id) WHERE t.teacher_id = %s", (btid,)) == bname)
check("... and the pair is still there",
      one("SELECT count(*) FROM teacher_subjects WHERE teacher_id = %s AND subject_id = %s", (btid, bsid)) == 1)

# delete
r = post(c, f"/admin/teachers/{btid}/delete")
check("delete teacher with lessons -> blocked message", b"has lessons" in r.data)
check("... teacher still exists", one("SELECT count(*) FROM teachers WHERE teacher_id = %s", (btid,)) == 1)
r = post(c, f"/admin/teachers/{tid}/delete")
check("delete teacher without lessons -> deleted", b"was deleted" in r.data)
check("... users, teachers, teacher_subjects rows gone",
      one("SELECT count(*) FROM teachers WHERE teacher_id = %s", (tid,)) == 0
      and one("SELECT count(*) FROM teacher_subjects WHERE teacher_id = %s", (tid,)) == 0
      and one("SELECT count(*) FROM users WHERE email = 'zz-test-t1@dershane.com'") == 0)
check("GET edit of a missing teacher -> 404", c.get(f"/admin/teachers/{tid}/edit").status_code == 404)

# ---- Subjects ----------------------------------------------------------------
r = c.get("/admin/subjects")
check("subjects list 200", r.status_code == 200)
r = post(c, "/admin/subjects", name="zz-test Astronomi")
check("add subject", b"was added" in r.data)
check("new subject marked not bookable",
      re.search(r"zz-test Astronomi\s*<span class=\"tag\">not bookable", c.get("/admin/subjects").get_data(as_text=True))
      is not None)
r = post(c, "/admin/subjects", name="zz-test Astronomi")
check("duplicate subject -> message", b"already exists" in r.data)
new_sid = one("SELECT subject_id FROM subjects WHERE name = 'zz-test Astronomi'")
existing = one("SELECT name FROM subjects WHERE subject_id = %s", (s1,))
r = post(c, f"/admin/subjects/{new_sid}/rename", name=existing)
check("rename to existing name -> message", b"already exists" in r.data)
r = post(c, f"/admin/subjects/{new_sid}/rename", name="zz-test Uzay")
check("rename", b"renamed to zz-test Uzay" in r.data)
r = post(c, f"/admin/subjects/{bsid}/delete")
check("delete subject with lessons -> blocked", b"has lessons" in r.data
      and one("SELECT count(*) FROM subjects WHERE subject_id = %s", (bsid,)) == 1)
free_teacher = one("SELECT teacher_id FROM teachers ORDER BY teacher_id LIMIT 1")
sql("INSERT INTO teacher_subjects VALUES (%s, %s)", (free_teacher, new_sid))
r = post(c, f"/admin/subjects/{new_sid}/delete")
check("delete subject without lessons (removed from teacher too)", b"was deleted" in r.data
      and one("SELECT count(*) FROM teacher_subjects WHERE subject_id = %s", (new_sid,)) == 0)

# ---- Classrooms --------------------------------------------------------------
check("classrooms list 200", c.get("/admin/classrooms").status_code == 200)
r = post(c, "/admin/classrooms", name="zz-test Room", capacity="5")
check("add classroom", b"was added" in r.data)
r = post(c, "/admin/classrooms", name="zz-test Room", capacity="5")
check("duplicate classroom -> message", b"already exists" in r.data)
r = post(c, "/admin/classrooms", name="zz-test Zero", capacity="0")
check("capacity 0 -> chk_capacity message", b"Capacity must be at least 1." in r.data
      and one("SELECT count(*) FROM classrooms WHERE name = 'zz-test Zero'") == 0)
cid = one("SELECT classroom_id FROM classrooms WHERE name = 'zz-test Room'")
r = post(c, f"/admin/classrooms/{cid}/edit", name="zz-test Room 2", capacity="8")
check("edit classroom", b"was updated" in r.data
      and sql("SELECT name, capacity FROM classrooms WHERE classroom_id = %s", (cid,)) == [("zz-test Room 2", 8)])

full = sql("""SELECT l.classroom_id, c.capacity, count(*) AS n FROM lessons l
              JOIN lesson_participants p ON p.lesson_id = l.lesson_id
              JOIN classrooms c ON c.classroom_id = l.classroom_id
              WHERE l.status = 'active' AND l.lesson_date + make_interval(hours => l.slot) > localtimestamp
              GROUP BY l.lesson_id, l.classroom_id, c.capacity HAVING count(*) >= 2
              ORDER BY n DESC LIMIT 1""")
if full:
    fcid, fcap, fn = full[0]
    fname = one("SELECT name FROM classrooms WHERE classroom_id = %s", (fcid,))
    r = post(c, f"/admin/classrooms/{fcid}/edit", name=fname, capacity=str(fn - 1))
    check("capacity below participants -> 400 rule message",
          r.status_code == 400 and b"cannot go below" in r.data, r.status_code)
    check("... capacity unchanged", one("SELECT capacity FROM classrooms WHERE classroom_id = %s", (fcid,)) == fcap)
    r = post(c, f"/admin/classrooms/{fcid}/delete")
    check("delete classroom with lessons -> blocked", b"has lessons" in r.data)
else:
    check("found a classroom with a 2+ participant upcoming lesson", False, "no data")
r = post(c, f"/admin/classrooms/{cid}/delete")
check("delete empty classroom", b"was deleted" in r.data)

# ---- Students ----------------------------------------------------------------
r = c.get("/admin/students")
n_students = one("SELECT count(*) FROM students")
n_paid = one("SELECT count(*) FROM payments")
check("students list with paid count",
      r.status_code == 200 and f"{n_students} students · {n_paid} paid".encode() in r.data, (n_students, n_paid))
check("students list shows Not paid", b"Not paid" in r.data)

# ---- menu, RBAC, CSRF ----------------------------------------------------------
html = c.get("/admin/").get_data(as_text=True)
check("principal menu has the 5 panel pages",
      all(x in html for x in ["Daily Schedule", "Teachers", "Subjects", "Classrooms", "Students"]))
ADMIN_GET = ["/admin/", "/admin/teachers", "/admin/teachers/new", f"/admin/teachers/{btid}/edit",
             "/admin/subjects", "/admin/classrooms", f"/admin/classrooms/{fcid if full else 1}/edit",
             "/admin/students"]
for email in ("ogrenci1@dershane.com", "hoca1@dershane.com"):
    other = client_for(email)
    codes = {u: other.get(u).status_code for u in ADMIN_GET}
    check(f"{email}: every admin GET -> 403", set(codes.values()) == {403}, codes)
    r = other.post(f"/admin/teachers/{btid}/delete", data={"csrf_token": other.tok})
    check(f"{email}: admin POST -> 403", r.status_code == 403, r.status_code)
anon = app.test_client()
check("anonymous admin GET -> /login", all(anon.get(u).status_code == 302 for u in ADMIN_GET))
r = c.post("/admin/subjects", data={"name": "zz-test NoToken"})
check("POST without token -> 400, nothing saved", r.status_code == 400
      and one("SELECT count(*) FROM subjects WHERE name = 'zz-test NoToken'") == 0)

cleanup()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
