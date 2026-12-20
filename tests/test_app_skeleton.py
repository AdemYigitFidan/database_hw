"""Phase 2 checks: create_app, db.py, csrf.py, auth (login / register / logout), RBAC.
Run from the project root:  .venv/bin/python tests/test_app_skeleton.py
Uses DATABASE_URL from .env; creates test users with emails like skeleton-test-*@dershane.test
and deletes them at the end."""
import os
import re
import sys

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


def token(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, email, password=PW):
    return client.post("/login", data={"email": email, "password": password,
                                       "csrf_token": token(client)})


def sql(q, p=None):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        cur = c.execute(q, p)
        return cur.fetchall() if cur.description else None


sql("DELETE FROM users WHERE email LIKE 'skeleton-test-%%'")
app = create_app()
app.testing = True

# --- anonymous ----------------------------------------------------------------
c = app.test_client()
r = c.get("/")
check("anon / -> /login", r.status_code == 302 and r.location.endswith("/login"), r.location)
for path in ("/student/", "/teacher/", "/admin/"):
    r = c.get(path)
    check(f"anon {path} -> /login", r.status_code == 302 and r.location.endswith("/login"), r.status_code)
r = c.get("/login")
check("GET /login 200 with csrf field", r.status_code == 200 and b'name="csrf_token"' in r.data)
check("anon page has no menu", b"Log out" not in r.data)
r = c.post("/login", data={"email": "mudur@dershane.com", "password": PW})
check("POST /login without token -> 400", r.status_code == 400, r.status_code)
r = c.post("/login", data={"email": "mudur@dershane.com", "password": PW, "csrf_token": "wrong"})
check("POST /login with wrong token -> 400", r.status_code == 400, r.status_code)

r = login(c, "mudur@dershane.com", "wrong-password")
check("wrong password -> 401, generic message",
      r.status_code == 401 and b"Invalid email or password." in r.data, r.status_code)
r = login(c, "nobody@dershane.com")
check("unknown email -> 401, same message",
      r.status_code == 401 and b"Invalid email or password." in r.data, r.status_code)

# --- each role goes to its home; other areas give 403 -------------------------
cases = [("mudur@dershane.com", "/admin/", "Daily Schedule", ["/student/", "/teacher/"]),
         ("hoca1@dershane.com", "/teacher/", "My Lessons", ["/student/", "/admin/"]),
         ("ogrenci1@dershane.com", "/student/", "My Lessons", ["/teacher/", "/admin/"])]
for email, home, title, forbidden in cases:
    c = app.test_client()
    r = login(c, email)
    check(f"{email} login -> {home}", r.status_code == 302 and r.location == home, (r.status_code, r.location))
    r = c.get(home)
    check(f"{email} home 200 + title + logout", r.status_code == 200 and title.encode() in r.data
          and b"Log out" in r.data, r.status_code)
    r = c.get("/")
    check(f"{email} / -> {home}", r.status_code == 302 and r.location == home, r.location)
    for path in forbidden:
        r = c.get(path)
        check(f"{email} {path} -> 403 Access denied", r.status_code == 403 and b"Access denied" in r.data,
              r.status_code)

# principal menu shows only pages that exist (Daily Schedule now)
c = app.test_client()
login(c, "mudur@dershane.com")
html = c.get("/admin/").get_data(as_text=True)
check("principal menu has Daily Schedule", "Daily Schedule" in html)
check("principal menu has all 7 pages", all(x in html for x in [
    "Daily Schedule", "Teachers", "Subjects", "Classrooms", "Students", "Analytics", "Transaction Demo"]))
s_client = app.test_client()
login(s_client, "ogrenci1@dershane.com")
s_html = s_client.get("/student/").get_data(as_text=True)
check("student menu has all 3 pages, no principal pages",
      all(x in s_html for x in ["My Lessons", "Book a Lesson", "Registration Fee"]) and "Analytics" not in s_html)

# email is normalised on login
c = app.test_client()
r = login(c, "  MUDUR@Dershane.com ")
check("login with spaces + upper case works", r.status_code == 302 and r.location == "/admin/", r.location)

# --- logout -------------------------------------------------------------------
r = c.get("/logout")
check("GET /logout -> 405", r.status_code == 405, r.status_code)
r = c.post("/logout", data={"csrf_token": token(c, "/admin/")})
check("POST /logout -> /login", r.status_code == 302 and r.location.endswith("/login"), r.location)
r = c.get("/admin/")
check("after logout /admin/ -> /login", r.status_code == 302 and r.location.endswith("/login"), r.status_code)

# --- register -----------------------------------------------------------------
def register(client, **over):
    data = {"full_name": "Test Ogrenci", "email": "skeleton-test-1@dershane.test", "password": "secret123",
            "phone": "", "grade_level": "10", "csrf_token": token(client, "/register")}
    data.update(over)
    return client.post("/register", data=data)


c = app.test_client()
r = c.get("/register")
check("GET /register 200", r.status_code == 200 and b"Sign up" in r.data)
r = register(c, password="short")
check("short password -> 400, values kept", r.status_code == 400 and b"Test Ogrenci" in r.data, r.status_code)
r = register(c, full_name="")
check("empty name -> 400", r.status_code == 400, r.status_code)

r = register(c, email="skeleton-test-2@dershane.test", grade_level="13")
check("grade 13 -> 400 DB message", r.status_code == 400 and b"Grade level must be between 1 and 12." in r.data,
      r.status_code)
rows = sql("SELECT 1 FROM users WHERE email = 'skeleton-test-2@dershane.test'")
check("grade 13 -> ROLLBACK, no orphan users row", rows == [], rows)

r = register(c, email="  Skeleton-Test-1@Dershane.TEST ")
check("register -> /student/", r.status_code == 302 and r.location == "/student/", (r.status_code, r.location))
r = c.get("/student/")
check("after register: logged in, payment info message",
      r.status_code == 200 and b"Pay the registration fee" in r.data and b"Test Ogrenci" in r.data, r.status_code)
rows = sql("SELECT u.email, u.role, s.grade_level, s.phone, u.password_hash <> 'secret123' "
           "FROM users u JOIN students s USING (user_id) WHERE u.email LIKE 'skeleton-test-%%'")
check("users + students rows, lower-case email, hashed password, phone NULL",
      rows == [("skeleton-test-1@dershane.test", "student", 10, None, True)], rows)

c2 = app.test_client()
r = register(c2, email="SKELETON-TEST-1@dershane.test")
check("duplicate email (other case) -> 400 already exists",
      r.status_code == 400 and b"already exists" in r.data, r.status_code)

c3 = app.test_client()
r = login(c3, "skeleton-test-1@dershane.test", "secret123")
check("new student can log in", r.status_code == 302 and r.location == "/student/", r.location)

# --- error pages -------------------------------------------------------------
c = app.test_client()
r = c.get("/no-such-page")
check("404 page", r.status_code == 404 and b"Page not found" in r.data and b"Go to your home page" in r.data)
r = c.get("/logout")
check("405 page", r.status_code == 405 and b"Not allowed" in r.data)
r = c.post("/login", data={"email": "x"})
check("400 page (no CSRF token)", r.status_code == 400 and b"Bad request" in r.data)

# --- role switcher (demo accounts) ---------------------------------------------
html = c.get("/login").get_data(as_text=True)
check("login page shows the 4 demo role buttons", html.count('name="account"') == 4 and "Switch role" in html)
for account, home in (("principal", "/admin/"), ("teacher", "/teacher/"), ("student", "/student/"),
                      ("unpaid", "/student/")):
    c = app.test_client()
    r = c.post("/login/demo", data={"account": account, "csrf_token": token(c)})
    check(f"demo login as {account} -> {home}", r.status_code == 302 and r.location == home, r.location)
r = c.get("/student/")
check("unpaid demo student sees the fee notice", b"You have not paid" in r.data)
c = app.test_client()
r = c.post("/login/demo", data={"account": "admin", "csrf_token": token(c)}, follow_redirects=True)
check("unknown demo account -> refused", b"not available" in r.data)
check("demo login without token -> 400", app.test_client().post("/login/demo", data={"account": "principal"})
      .status_code == 400)
saved = os.environ.pop("DEMO_PASSWORD")
try:
    c = app.test_client()
    check("no DEMO_PASSWORD -> no role buttons", b'name="account"' not in c.get("/login").data)
    r = c.post("/login/demo", data={"account": "principal", "csrf_token": token(c)})
    check("no DEMO_PASSWORD -> demo login refused", r.location.endswith("/login"), r.location)
finally:
    os.environ["DEMO_PASSWORD"] = saved

# --- plain HTML: only app/static/assistant.js is allowed, no inline JS or external links --
ALLOWED_JS = os.path.join("app", "static", "assistant.js")
ALLOWED_SCRIPT_TAG = '<script src="{{ url_for(\'static\', filename=\'assistant.js\') }}" defer></script>'
js_or_external = []
assistant_js_found = False
base_script_ok = False
for folder, _, files in os.walk(os.path.join(ROOT, "app")):
    for name in files:
        path = os.path.join(folder, name)
        rel = os.path.relpath(path, ROOT)
        if name.endswith(".js"):
            if rel != ALLOWED_JS:
                js_or_external.append(rel)
            else:
                assistant_js_found = True
                src = open(path, encoding="utf-8").read()
                if re.search(r"https?://|innerHTML|outerHTML|insertAdjacentHTML", src):
                    js_or_external.append(f"{rel} (forbidden construct)")
        elif name.endswith((".html", ".css")):
            text = open(path, encoding="utf-8").read()
            if rel == os.path.join("app", "templates", "base.html"):
                base_script_ok = text.count(ALLOWED_SCRIPT_TAG) == 1
                text = text.replace(ALLOWED_SCRIPT_TAG, "", 1)
            if (re.search(r"<script|\bon[a-z]+\s*=|javascript:", text, re.I)
                    or re.search(r"(href|src)=\"https?://|url\(['\"]?https?://", text, re.I)):
                js_or_external.append(rel)
check("only assistant.js allowed; no inline JS or external links",
      assistant_js_found and base_script_ok and not js_or_external,
      {"assistant_js_found": assistant_js_found, "base_script_ok": base_script_ok, "bad": js_or_external})
check("guest /login page has no <script> tag", "<script" not in app.test_client().get("/login").get_data(as_text=True))
check("logged-in page includes assistant.js with defer and empty body",
      '<script src="/static/assistant.js" defer></script>' in s_html
      and "<script" not in s_html.replace('<script src="/static/assistant.js" defer></script>', "", 1))

# --- no f-string / concatenated SQL in app code -----------------------------------
bad = []
for folder, _, names in os.walk(os.path.join(ROOT, "app")):  # app/ and its packages (app/assistant/)
    for name in names:
        if name.endswith(".py"):
            path = os.path.join(folder, name)
            src = open(path, encoding="utf-8").read()
            if re.search(r'f"""\s*(SELECT|INSERT|UPDATE|DELETE)|f"(SELECT|INSERT|UPDATE|DELETE)', src):
                bad.append(os.path.relpath(path, ROOT))
check("no f-string SQL in app/", not bad, bad)

sql("DELETE FROM users WHERE email LIKE 'skeleton-test-%%'")
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
