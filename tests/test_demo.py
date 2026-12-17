"""Phase 5 checks: /admin/transaction-demo (COMMIT, business-rule ROLLBACK, constraint ROLLBACK,
simulated failure ROLLBACK). Run from the project root:  .venv/bin/python tests/test_demo.py
The lesson created by scenario A is deleted at the end."""
import html as htmllib
import os
import re
import sys
from datetime import date, timedelta
from urllib.parse import parse_qsl, urlsplit

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

import psycopg  # noqa: E402

from app import create_app  # noqa: E402

PW = os.environ.get("DEMO_PASSWORD", "1234")
URL = "/admin/transaction-demo"
results = []
created = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def one(q, p=None):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        return c.execute(q, p).fetchone()[0]


def counts():
    return (one("SELECT count(*) FROM lessons"), one("SELECT count(*) FROM lesson_participants"))


def login(email):
    c = app.test_client()
    tok = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)).group(1)
    r = c.post("/login", data={"email": email, "password": PW, "csrf_token": tok})
    page = c.get(r.location).get_data(as_text=True)
    c.tok = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    return c


def presets(c):
    page = c.get(URL).get_data(as_text=True)
    links = re.findall(r'<a href="(/admin/transaction-demo\?[^"]+)">([^<]+)</a>', page)
    return {htmllib.unescape(label)[0]: dict(parse_qsl(urlsplit(htmllib.unescape(href)).query))
            for href, label in links}


def run(c, args):
    r = c.post(URL, data={**args, "csrf_token": c.tok})
    return r, r.get_data(as_text=True)


app = create_app()
c = login("mudur@dershane.com")
r = c.get(URL)
check("GET demo 200", r.status_code == 200, r.status_code)
check("no undo button before anything is saved", "Remove them" not in r.get_data(as_text=True))
p = presets(c)
check("4 scenario links (A-D)", sorted(p) == ["A", "B", "C", "D"], sorted(p))
check("menu has Transaction Demo", ">Transaction Demo</a>" in r.get_data(as_text=True))
check("preset date is not a Sunday", date.fromisoformat(p["A"]["lesson_date"]).isoweekday() != 7)

# A: COMMIT
before = counts()
r, page = run(c, p["A"])
check("A: COMMIT shown", "<strong>COMMIT:</strong> Both rows were saved together." in page)
check("A: lessons +1, participants +1", counts() == (before[0] + 1, before[1] + 1), (before, counts()))
m = re.search(r"lesson_id = (\d+)", page)
if m:
    created.append(int(m.group(1)))
check("A: lesson row saved with its participant",
      m is not None and one("SELECT count(*) FROM lesson_participants WHERE lesson_id = %s", (created[-1],)) == 1)
check("A: before/after table shows +1", page.count("<td>+1</td>") == 2)
check("A: page offers to remove the saved lesson", "This page saved 1 lesson(s)" in page)

# running A again with the same inputs: the teacher is now busy -> constraint ROLLBACK
before = counts()
r, page = run(c, p["A"])
check("A again: ROLLBACK by uq_teacher_slot", "ROLLBACK:" in page and "uq_teacher_slot" in page)
check("A again: counts unchanged", counts() == before)
check("A preset moves to a new free day", presets(c)["A"]["lesson_date"] != p["A"]["lesson_date"])

# B: unpaid student
before = counts()
r, page = run(c, p["B"])
check("B: ROLLBACK, reason No payment", "Nothing was saved. Reason: No payment." in page)
check("B: no INSERT step ran", "Insert the lesson" not in page)
check("B: counts unchanged", counts() == before)
check("B: student really has not paid",
      one("SELECT count(*) FROM payments WHERE student_id = %s", (int(p["B"]["student_id"]),)) == 0)

# C: teacher already has a lesson at that time
before = counts()
check("C link: busy classrooms are marked", "busy at this time" in c.get(
    URL + "?" + "&".join(f"{k}={v}" for k, v in p["C"].items())).get_data(as_text=True))
r, page = run(c, p["C"])
check("C: ROLLBACK by uq_teacher_slot", "ROLLBACK:" in page and "uq_teacher_slot" in page)
check("C: the failed INSERT is marked failed", 'class="badge failed">failed' in page)
check("C: counts unchanged", counts() == before)

# D: simulated failure after both INSERTs (links are recomputed on every page load)
before = counts()
r, page = run(c, presets(c)["D"])
check("D: ROLLBACK, simulated failure", "Simulated failure after both INSERTs." in page)
check("D: both INSERTs shown as undone", page.count('class="badge undone">undone') == 2)
check("D: rows were visible inside the transaction",
      f"lessons = {before[0] + 1}, participants = {before[1] + 1}" in page)
check("D: counts unchanged after ROLLBACK", counts() == before and page.count("<td>+0</td>") == 2)

# Sunday: the CHECK constraint stops it
sunday = date.today() + timedelta(days=(7 - date.today().isoweekday()) or 7)
before = counts()
r, page = run(c, {**p["A"], "lesson_date": sunday.isoformat()})
check("Sunday: ROLLBACK by chk_lessons_not_sunday", "chk_lessons_not_sunday" in page and counts() == before)

r, page = run(c, {"student_id": "1"})
check("missing fields -> message, no result", "Fill in every field." in page and "Steps" not in page)
r = c.post(URL, data=p["A"])
check("POST without token -> 400", r.status_code == 400)

for email in ("ogrenci1@dershane.com", "hoca1@dershane.com"):
    o = login(email)
    check(f"{email}: GET -> 403", o.get(URL).status_code == 403)
    check(f"{email}: POST -> 403", o.post(URL, data={**p["A"], "csrf_token": o.tok}).status_code == 403)
check("anonymous -> /login", app.test_client().get(URL).status_code == 302)

# undo: the lesson saved by A is removed again
before = counts()
r = c.post(URL + "/undo", data={"csrf_token": c.tok}, follow_redirects=True)
check("undo removes the lesson saved by A", "Removed 1 lesson(s)" in r.get_data(as_text=True)
      and counts() == (before[0] - 1, before[1] - 1)
      and one("SELECT count(*) FROM lessons WHERE lesson_id = %s", (created[0],)) == 0)
check("undo button gone afterwards", "Remove them" not in c.get(URL).get_data(as_text=True))
m2 = login("hoca1@dershane.com")
check("teacher cannot undo -> 403", m2.post(URL + "/undo", data={"csrf_token": m2.tok}).status_code == 403)

for lesson_id in created:
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute("DELETE FROM lessons WHERE lesson_id = %s", (lesson_id,))
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
