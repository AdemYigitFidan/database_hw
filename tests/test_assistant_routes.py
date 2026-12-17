"""Assistant chat box (no-JS path): routes /assistant/ask and /assistant/clear, the in-memory
history and the box in the page. llm.answer is replaced by a fake, Gemini is never called.
Run from the project root:
    .venv/bin/python tests/test_assistant_routes.py
Creates no rows."""
import os
import re
import sys
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

from app import create_app  # noqa: E402
from app.assistant import history, llm  # noqa: E402

PW = os.environ.get("DEMO_PASSWORD", "1234")
results = []
calls = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def fake_answer(question, user):
    calls.append((question, user["role"]))
    if question.startswith("ERR"):
        return {"status": "error", "text": "Sorry, something failed.", "sql": None, "params": {},
                "attempts": 2, "seconds": 1.0}
    if question.startswith("REFUSE"):
        return {"status": "refused", "text": "I cannot answer that.", "sql": None, "params": {},
                "attempts": 1, "seconds": 0.1}
    if question.startswith("BIG"):
        return {"status": "ok", "text": "Many rows.", "sql": "SELECT n FROM big", "params": {},
                "columns": ["n"], "rows": [[f"row-{i:03d}"] for i in range(60)], "attempts": 1, "seconds": 0.2}
    if question.startswith("XSS"):
        return {"status": "ok", "text": "xss", "sql": "SELECT '<script>sql()</script>'",
                "params": {"p": "<script>param()</script>"}, "columns": ["<script>col()</script>"],
                "rows": [["<script>cell()</script>"]], "attempts": 1, "seconds": 0.2}
    return {"status": "ok", "text": "Fake answer for: " + question,
            "sql": "SELECT 1 AS one", "params": {"x": 1}, "columns": ["one"], "rows": [[1]],
            "attempts": 1, "seconds": 0.5}


llm.answer = fake_answer      # routes call llm.answer(...), so this replaces Gemini
app = create_app()


def token_of(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(email):
    c = app.test_client()
    t = token_of(c.get("/login").get_data(as_text=True))
    r = c.post("/login", data={"email": email, "password": PW, "csrf_token": t})
    assert r.status_code == 302, (email, r.status_code)
    return c


def page(c, path="/"):
    return c.get(path, follow_redirects=True).get_data(as_text=True)


def ask(c, question, next_="/", **extra):
    t = token_of(page(c))
    return c.post("/assistant/ask", data={"question": question, "next": next_, "csrf_token": t}, **extra)


def sid_of(c):
    with c.session_transaction() as s:
        return s.get("assistant_id")


EMPTY_MSG = "Please type a question (max 500 characters)."

# --- not logged in / CSRF ----------------------------------------------------------------
c = app.test_client()
t = token_of(c.get("/login").get_data(as_text=True))
r = c.post("/assistant/ask", data={"question": "hi", "next": "/", "csrf_token": t})
check("not logged in -> redirect to login", r.status_code == 302 and "/login" in r.location, (r.status_code, r.location))
r = c.post("/assistant/clear", data={"next": "/", "csrf_token": t})
check("clear: not logged in -> redirect to login", r.status_code == 302 and "/login" in r.location, r.location)
check("box absent on /login", 'class="assistant"' not in c.get("/login").get_data(as_text=True))

c = login("ogrenci1@dershane.com")
r = c.post("/assistant/ask", data={"question": "hi", "next": "/"})
check("missing CSRF token on /ask -> 400", r.status_code == 400, r.status_code)
r = c.post("/assistant/clear", data={"next": "/"})
check("missing CSRF token on /clear -> 400", r.status_code == 400, r.status_code)

# --- the box is rendered for every role ----------------------------------------------------
for email in ("ogrenci1@dershane.com", "hoca1@dershane.com", "mudur@dershane.com"):
    cc = login(email)
    html = page(cc)
    check(f"box rendered for {email}",
          '<details class="assistant"' in html and 'action="/assistant/ask"' in html
          and 'maxlength="500"' in html and 'action="/assistant/clear"' in html and "Ask AI" in html)

# --- empty / too long question: bot message, llm not called -----------------------------------
c = login("ogrenci1@dershane.com")
before = len(calls)
r = ask(c, "   ")
check("empty question -> 302", r.status_code == 302, r.status_code)
html = page(c)
check("empty question -> hint message", EMPTY_MSG in html)
r = ask(c, "x" * 501)
html = page(c)
check("501-char question -> hint message (2 now: empty + too long)", html.count(EMPTY_MSG) == 2, html.count(EMPTY_MSG))
check("too long question is stored truncated (500 chars + ellipsis)",
      "x" * 500 + "\u2026" in html and "x" * 501 not in html)
check("empty / too long question: llm.answer not called", len(calls) == before, calls[before:])
ask(c, "y" * 500)
check("500-char question is accepted (llm.answer called once)", len(calls) == before + 1, len(calls))

# --- valid question ---------------------------------------------------------------------------
c = login("ogrenci1@dershane.com")
r = ask(c, "What lessons do I have?", next_="/student/lessons")
check("valid POST -> 302 to next", r.status_code == 302 and r.location.endswith("/student/lessons"), r.location)
html = c.get("/student/lessons").get_data(as_text=True)
check("page shows the question", "What lessons do I have?" in html)
check("page shows the answer", "Fake answer for: What lessons do I have?" in html)
check("page has a details with the SQL", "<details" in html and "SELECT 1 AS one" in html)
check("box opens once after asking", '<details class="assistant" open' in html, re.findall(r'<details class="assistant"[^>]*>', html))
html2 = c.get("/student/lessons").get_data(as_text=True)
check("open flag is consumed (second render closed)", '<details class="assistant" open' not in html2)
check("history still shown on the next page", "Fake answer for: What lessons do I have?" in html2)
check("fake got the logged-in user's role", calls[-1][1] == "student", calls[-1])

# --- open redirect --------------------------------------------------------------------------
for bad in ("https://evil.com", "//evil.com", "/\\evil.com", "evil.com", "", "/\t/evil.com", "/\n/evil.com",
            "/\x7f", "\t//evil.com", "/\r/evil.com"):
    r = ask(c, "hi", next_=bad)
    check(f"next={bad!r} -> redirect to /", r.status_code == 302 and urlsplit(r.location).path == "/"
          and urlsplit(r.location).netloc in ("", "localhost"), (r.status_code, r.location))

# --- JSON ------------------------------------------------------------------------------------
r = ask(c, "json please", headers={"Accept": "application/json"})
js = r.get_json(silent=True)
check("JSON request -> 200 JSON", r.status_code == 200 and js is not None, (r.status_code, r.data[:100]))
check("JSON has user and bot messages",
      js and js["user"]["text"] == "json please" and js["bot"]["text"] == "Fake answer for: json please"
      and js["bot"]["sql"] == "SELECT 1 AS one", js)
r = ask(c, "", headers={"Accept": "application/json"})
js = r.get_json(silent=True)
check("JSON empty question -> hint, no llm call", r.status_code == 200 and js["bot"]["text"] == EMPTY_MSG, js)

# --- escaping --------------------------------------------------------------------------------
c = login("ogrenci1@dershane.com")
ask(c, "<script>alert(1)</script>")
html = page(c)
check("question text is HTML-escaped", "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>alert(1)" not in html)

# --- error / refused / big / escaping ----------------------------------------------------------------
c = login("ogrenci1@dershane.com")
ask(c, "ERR now")
html = page(c)
check("error result: text shown, no SQL details", "Sorry, something failed." in html and "SQL and table" not in html)
check("error result: no 'Attempts: None'", "Attempts: None" not in html)
ask(c, "REFUSE now")
html = page(c)
check("refused result: text shown, no SQL details", "I cannot answer that." in html and "SQL and table" not in html)
ask(c, "BIG")
html = page(c)
check("60-row result shows exactly 50 rows", html.count("row-0") == 50 and "row-049" in html and "row-050" not in html,
      html.count("row-0"))
ask(c, "XSS")
html = page(c)
for what, raw in (("SQL", "<script>sql()"), ("param", "<script>param()"), ("column", "<script>col()"), ("cell", "<script>cell()")):
    check(f"{what} is escaped", raw not in html and raw.replace("<", "&lt;").replace("()", "()") .replace("script>", "script&gt;") in html)
without_assistant_js = re.sub(r'<script src="/static/assistant\.js" defer></script>', "", html, count=1)
check("no injected script tag in the page", "<script" not in without_assistant_js)

# --- history keeps the last 10 -----------------------------------------------------------------
c = login("ogrenci1@dershane.com")
for i in range(6):
    ask(c, f"question number {i}")
sid = sid_of(c)
msgs = history.get(sid)
check("6 questions -> history holds exactly 10 messages", len(msgs) == 10, len(msgs))
check("history keeps the newest ones", msgs[-2]["text"] == "question number 5" and msgs[0]["text"] == "question number 1",
      [m["text"] for m in msgs])
html = page(c)
check("oldest question dropped from the page", "question number 0" not in html and "question number 5" in html)
check("history.get returns a copy", history.get(sid) is not history.get(sid))

# --- clear ---------------------------------------------------------------------------------------
t = token_of(page(c))
r = c.post("/assistant/clear", data={"next": "/student/lessons", "csrf_token": t})
check("clear -> 302 to next", r.status_code == 302 and r.location.endswith("/student/lessons"), r.location)
html = c.get("/student/lessons").get_data(as_text=True)
check("clear -> box empty", "question number" not in html and history.get(sid) == [])

# --- logout then login ----------------------------------------------------------------------------
ask(c, "before logout")
old_sid = sid_of(c)
t = token_of(page(c))
c.post("/logout", data={"csrf_token": t})
check("logout clears the history", history.get(old_sid) == [])
t = token_of(c.get("/login").get_data(as_text=True))
c.post("/login", data={"email": "ogrenci1@dershane.com", "password": PW, "csrf_token": t})
check("login after logout -> box empty", "before logout" not in page(c))

# --- two users do not share history ----------------------------------------------------------------
a, b = login("ogrenci1@dershane.com"), login("hoca1@dershane.com")
ask(a, "secret of a")
check("history is per session", "secret of a" in page(a) and "secret of a" not in page(b))

check("history.get('unknown') -> []", history.get("unknown") == [])

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
