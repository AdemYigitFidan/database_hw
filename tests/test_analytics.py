"""Phase 6 checks: /admin/analytics runs every query in db/queries.sql.
Run from the project root:  .venv/bin/python tests/test_analytics.py"""
import os
import re
import sys

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

import psycopg  # noqa: E402

from app import create_app  # noqa: E402
from app.admin import QUERY_TITLES, load_queries  # noqa: E402

PW = os.environ.get("DEMO_PASSWORD", "1234")
results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def login(c, email):
    tok = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)).group(1)
    return c.post("/login", data={"email": email, "password": PW, "csrf_token": tok})


queries = load_queries()
check("queries.sql has 8 queries", len(queries) == 8, [q["key"] for q in queries])
check("every query has an English title", all(q["key"] in QUERY_TITLES for q in queries))

# expected row counts straight from the database
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    expected = {q["key"]: len(conn.execute(q["sql"]).fetchall()) for q in queries}

app = create_app()
c = app.test_client()
login(c, "mudur@dershane.com")
r = c.get("/admin/analytics")
html = r.get_data(as_text=True)
check("GET /admin/analytics 200", r.status_code == 200, r.status_code)
check("no query error on the page", 'class="flash error"' not in html)
for q in queries:
    sec = html.split(f'id="{q["key"]}"', 1)[1].split("</section>", 1)[0]
    check(f"{q['key']}: {expected[q['key']]} rows shown",
          f"{expected[q['key']]} rows" in sec and sec.count("<tr>") == expected[q["key"]] + 1,
          (expected[q["key"]], sec.count("<tr>")))
    check(f"{q['key']}: has rows", expected[q["key"]] > 0)
check("each query shows its key and title from queries.sql",
      all(f"queries.sql · <code>{q['key']}</code>" in html for q in queries)
      and "Branş içinde en çok ders veren ilk 3 öğretmen" in html)
check("8 Show SQL blocks", html.count("<summary>Show SQL</summary>") == 8)
check("8 collapsible accordion cards (collapsed by default)",
      html.count('<details class="analytics-accordion">') == 8)
check("8 inline SVG charts rendered", html.count('<svg class="analytics-svg"') == 8)
check("OLS forecast present on time-series charts", html.count("OLS Forecast") == 2)
for word in ("RANK()", "LAG(", "ROW_NUMBER()", "HAVING", "NOT EXISTS", "WITH "):
    check(f"SQL shown contains {word}", word in html)
check("menu has Analytics", '>Analytics</a>' in html)

for email in ("ogrenci1@dershane.com", "hoca1@dershane.com"):
    o = app.test_client()
    login(o, email)
    check(f"{email} -> 403", o.get("/admin/analytics").status_code == 403)
check("anonymous -> /login", app.test_client().get("/admin/analytics").status_code == 302)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
