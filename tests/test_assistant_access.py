"""Assistant database access rules (db/llm_roles.sql) and the role runner (app/assistant/runner.py).
Each site role gets its own read-only database user; column grants and row level security
decide what the assistant's SQL can see. Run from the project root:
    .venv/bin/python tests/test_assistant_access.py
Creates no rows (the one assistant_identity row the stale-row check adds is removed)."""
import os
import sys

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.assistant import runner  # noqa: E402
from app.auth import LOAD_USER_SQL  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def owner(q, p=None):
    """Same query on the site's own connection (table owner, not limited by RLS)."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        return c.execute(q, p).fetchall()


def owner_exec(q, p=None):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        c.execute(q, p)


def g_user(email):
    """The dict the app keeps in g.user for this seed account."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row) as c:
        uid = c.execute("SELECT user_id FROM users WHERE email = %s", (email,)).fetchone()["user_id"]
        return c.execute(LOAD_USER_SQL, {"user_id": uid}).fetchone()


def rows(user, q, p=None):
    with runner.connect(user) as c:
        return c.execute(q, p).fetchall()


def error_of(user, q):
    """Postgres error text of the query, or None if it ran."""
    try:
        rows(user, q)
        return None
    except psycopg.Error as e:
        return str(e)


student1 = g_user("ogrenci1@dershane.com")
student2 = g_user("ogrenci2@dershane.com")
teacher1 = g_user("hoca1@dershane.com")
principal = g_user("mudur@dershane.com")
everyone = [("student", student1), ("teacher", teacher1), ("principal", principal)]

# --- student 1 ----------------------------------------------------------------------
check("student sees only own payment",
      {r[0] for r in rows(student1, "SELECT student_id FROM payments")} == {1},
      rows(student1, "SELECT student_id FROM payments"))
check("student sees one students row",
      rows(student1, "SELECT COUNT(1) FROM students") == [(1,)],
      rows(student1, "SELECT COUNT(1) FROM students"))
own_name = owner("SELECT full_name FROM users WHERE user_id = %s", (student1["user_id"],))
check("student sees only own name among students",
      rows(student1, "SELECT full_name FROM users WHERE role = 'student'") == own_name,
      rows(student1, "SELECT full_name FROM users WHERE role = 'student'"))
check("student sees teacher names",
      len(rows(student1, "SELECT full_name FROM users WHERE role = 'teacher'"))
      == len(owner("SELECT full_name FROM users WHERE role = 'teacher'")))
visible = rows(student1, "SELECT is_public, owner_student_id FROM lessons")
check("student lessons are public or own",
      visible and all(pub or own == 1 for pub, own in visible), visible[:5])
check("student sees every public lesson",
      sum(1 for pub, _ in visible if pub)
      == owner("SELECT COUNT(1) FROM lessons WHERE is_public")[0][0])
check("ogrenci2 has private lessons (as owner)",
      owner("SELECT COUNT(1) FROM lessons WHERE owner_student_id = 2 AND NOT is_public")[0][0] > 0)
check("student cannot see ogrenci2's private lessons",
      rows(student1, "SELECT lesson_id FROM lessons WHERE owner_student_id = 2 AND NOT is_public") == [],
      owner("SELECT COUNT(1) FROM lessons WHERE owner_student_id = 2 AND NOT is_public"))
check("ogrenci2 can see own private lessons",
      len(rows(student2, "SELECT lesson_id FROM lessons WHERE owner_student_id = 2 AND NOT is_public"))
      == owner("SELECT COUNT(1) FROM lessons WHERE owner_student_id = 2 AND NOT is_public")[0][0])
parts = rows(student1, "SELECT lesson_id, student_id FROM lesson_participants")
public_ids = {r[0] for r in owner("SELECT lesson_id FROM lessons WHERE is_public")}
check("student participant rows are own or of public lessons",
      parts and all(sid == 1 or lid in public_ids for lid, sid in parts), parts[:5])
check("student cannot read teachers.phone",
      "permission denied" in (error_of(student1, "SELECT phone FROM teachers") or ""))

# --- teacher 1 ----------------------------------------------------------------------
t_lessons = rows(teacher1, "SELECT teacher_id FROM lessons")
check("teacher sees only own lessons",
      t_lessons and {r[0] for r in t_lessons} == {1}, {r[0] for r in t_lessons})
check("teacher sees all own lessons",
      len(t_lessons) == owner("SELECT COUNT(1) FROM lessons WHERE teacher_id = 1")[0][0])
check("teacher cannot read payments",
      "permission denied" in (error_of(teacher1, "SELECT COUNT(1) FROM payments") or ""))
my_students = {r[0] for r in owner(
    "SELECT lp.student_id FROM lesson_participants lp JOIN lessons l ON l.lesson_id = lp.lesson_id "
    "WHERE l.teacher_id = 1")}
seen = {r[0] for r in rows(teacher1, "SELECT student_id FROM students")}
check("teacher sees only students of own lessons", seen and seen <= my_students,
      seen - my_students)
my_user_ids = {r[0] for r in owner(
    "SELECT s.user_id FROM students s JOIN lesson_participants lp ON lp.student_id = s.student_id "
    "JOIN lessons l ON l.lesson_id = lp.lesson_id WHERE l.teacher_id = 1")}
seen_users = {r[0] for r in rows(teacher1, "SELECT user_id FROM users WHERE role = 'student'")}
check("teacher sees only names of own lessons' students", seen_users and seen_users <= my_user_ids,
      seen_users - my_user_ids)
check("teacher cannot read students.phone",
      "permission denied" in (error_of(teacher1, "SELECT phone FROM students") or ""))

# --- principal ----------------------------------------------------------------------
check("principal sees every payment",
      rows(principal, "SELECT COUNT(1) FROM payments") == owner("SELECT COUNT(1) FROM payments"))
check("principal sees every lesson",
      rows(principal, "SELECT COUNT(1) FROM lessons") == owner("SELECT COUNT(1) FROM lessons"))
check("principal can read users.email",
      error_of(principal, "SELECT email FROM users") is None)

# --- every role ---------------------------------------------------------------------
for label, u in everyone:
    check(f"{label}: password_hash denied",
          "permission denied" in (error_of(u, "SELECT password_hash FROM users") or ""))
    check(f"{label}: INSERT fails (read-only)",
          error_of(u, "INSERT INTO subjects (name) VALUES ('zz')") is not None)
for label, u in everyone[:2]:
    check(f"{label}: email denied",
          "permission denied" in (error_of(u, "SELECT email FROM users") or ""))
check("no 'zz' subject was created", owner("SELECT COUNT(1) FROM subjects WHERE name = 'zz'") == [(0,)])

# --- check_sql / run_sql ------------------------------------------------------------
check("check_sql returns the error for a bad column",
      isinstance(runner.check_sql("SELECT nope FROM lessons;", {}, student1), str))
check("check_sql returns None for valid SQL",
      runner.check_sql("SELECT lesson_id FROM lessons WHERE teacher_id = %(t)s;", {"t": 1}, student1)
      is None)
res = runner.run_sql("SELECT lesson_id FROM lessons;", {}, principal)
check("run_sql caps at 50 rows", res["columns"] == ["lesson_id"] and len(res["rows"]) == 50,
      (res["columns"], len(res["rows"])))
res = runner.run_sql("SELECT p.amount, l.lesson_date, l.created_at FROM payments p, lessons l "
                     "WHERE p.student_id = %(s)s LIMIT 1;", {"s": 1}, principal)
amount, day, created = res["rows"][0]
check("run_sql gives JSON-friendly values",
      isinstance(amount, float) and isinstance(day, str) and isinstance(created, str), res)
res = runner.run_sql("SELECT student_id FROM payments;", {}, student1)
check("run_sql uses the role's rules", res["rows"] == [[1]], res)


# --- runner guard: identity, one statement, current schema only ----------------------
def run_rejected(sql, user):
    """run_sql must refuse the SQL before it reaches the database."""
    try:
        runner.run_sql(sql, {}, user)
        return False
    except Exception as e:  # noqa: BLE001 - the type name is what is checked
        return type(e).__name__ == "RunnerRejected"


steal = ("SELECT s.cfg, p.student_id FROM (SELECT set_config('app.student_id', '2', false) AS cfg) s, "
         "payments p")
check("run_sql refuses set_config", run_rejected(steal, student1))
check("check_sql refuses set_config", isinstance(runner.check_sql(steal, {}, student1), str))
check("run_sql refuses SET_CONFIG (any case)",
      run_rejected("SELECT SET_CONFIG('app.student_id', '2', false)", student1))
check("run_sql refuses current_setting",
      run_rejected("SELECT current_setting('app.student_id')", student1))
check("check_sql refuses two statements",
      isinstance(runner.check_sql("SELECT 1; SELECT 2", {}, student1), str))
check("run_sql refuses two statements",
      run_rejected("SELECT 1; SELECT student_id FROM payments", student1))
check("one trailing ';' is still fine",
      runner.run_sql("SELECT 1 AS one ;  ", {}, student1)["rows"] == [[1]])
for q in ["SELECT COUNT(1) FROM public.payments",
          "SELECT COUNT(1) FROM PUBLIC.payments",
          'SELECT COUNT(1) FROM "public".payments',
          "SELECT COUNT(1) FROM public . payments",
          "SELECT COUNT(1) FROM public\n.payments",
          "SELECT COUNT(1) FROM public/**/.payments",
          "SELECT COUNT(1) FROM pg_catalog.pg_tables",
          "SELECT COUNT(1) FROM pg_tables",
          "SELECT COUNT(1) FROM information_schema.tables"]:
    check(f"teacher: refused {q!r}", run_rejected(q, teacher1))
check("check_sql refuses public.payments for the teacher",
      isinstance(runner.check_sql("SELECT COUNT(1) FROM public.payments", {}, teacher1), str))


# --- runner guard: only allowed functions (query_to_xml etc. would run any SQL text) --
steal_id = ("SELECT query_to_xml('select set_'||'config(''app.teacher_id'',''2'',false)', "
            "false, false, '')::text")
steal_public = "SELECT query_to_xml('select count(*) from pub'||'lic.payments', false, false, '')::text"
for label, q in [("identity via query_to_xml", steal_id), ("public via query_to_xml", steal_public)]:
    check(f"run_sql refuses {label}", run_rejected(q, teacher1))
    err = runner.check_sql(q, {}, teacher1)
    check(f"check_sql refuses {label}", isinstance(err, str) and "query_to_xml" in err, err)
check("teacher identity is still teacher 1",
      runner.run_sql("SELECT DISTINCT teacher_id FROM lessons;", {}, teacher1)["rows"] == [[1]])
for q in ["SELECT Query_To_Xml ('select 1', false, false, '')",
          "SELECT query_to_xml\n('select 1', false, false, '')",
          "SELECT table_to_xml('lessons', false, false, '')",
          "SELECT pg_sleep(1)",
          "SELECT dblink('x', 'select 1')",
          "SELECT lesson_id FROM lessons WHERE lesson_id IN (SELECT version())"]:
    check(f"refused {q!r}", run_rejected(q, teacher1))
check("unqualified public-only table does not resolve (search_path has no public)",
      "does not exist" in (error_of(teacher1, "SELECT COUNT(1) FROM enrollments") or ""),
      error_of(teacher1, "SELECT COUNT(1) FROM enrollments"))
realistic = """
WITH ranked AS (
    SELECT l.teacher_id, l.lesson_date,
           ROW_NUMBER() OVER (PARTITION BY l.teacher_id ORDER BY l.lesson_date DESC) AS rn
    FROM lessons l
    WHERE l.status = %(status)s
)
SELECT teacher_id, COUNT(1) AS lessons, COALESCE(MAX(lesson_date), now()::date) AS last_day
FROM ranked
WHERE rn <= %(top)s AND EXISTS (SELECT 1 FROM subjects s WHERE s.subject_id > 0)
GROUP BY teacher_id
ORDER BY teacher_id;"""
for label, u in everyone:
    params = {"status": "active", "top": 3}
    err = runner.check_sql(realistic, params, u)
    res = runner.run_sql(realistic, params, u) if err is None else {"rows": []}
    check(f"{label}: realistic CTE / window / EXISTS query passes",
          err is None and bool(res["rows"]), err)


# --- runner guard: one SELECT / WITH query, no escape / dollar strings, no reg* casts --
def check_rejected(sql, user):
    """check_sql must return the guard's refusal (not a database error)."""
    err = runner.check_sql(sql, {}, user)
    try:
        runner.guard(sql)
    except Exception as e:  # noqa: BLE001
        return type(e).__name__ == "RunnerRejected" and err == str(e)
    return False


DO_BODY = (r"DO E'DECLARE r text\x3b BEGIN PERFORM set_\x63onfig\x28''app.{who}_id'', ''2'', false)\x3b "
           r"SELECT {what} INTO r FROM {table}\x3b RAISE EXCEPTION ''seen: %%'', r\x3b END'")
do_exploits = [
    ("teacher identity via DO", teacher1,
     DO_BODY.format(who="teacher", what=r"max\x28teacher_id)::text", table="lessons")),
    ("public.payments via DO", teacher1,
     DO_BODY.format(who="teacher", what=r"count\x28*)::text", table=r"pub\x6cic.payments")),
    ("student identity via DO", student1,
     DO_BODY.format(who="student", what=r"max\x28student_id)::text", table="payments")),
]
for label, u, q in do_exploits:
    check(f"run_sql refuses {label}", run_rejected(q, u))
    check(f"check_sql refuses {label}", check_rejected(q, u), runner.check_sql(q, {}, u))
for q in ["SET search_path = public",
          "set app.teacher_id = '2'",
          "TABLE lessons",
          r"SELECT E'\x41'",
          r"SELECT e'\x41'",
          r"SELECT 'a'||E'\x3b'",
          r"SELECT U&'\0041'",
          "SELECT $$x$$",
          "SELECT $1",
          "SELECT 'lessons'::regclass",
          "SELECT 'lessons'::REGCLASS::oid",
          "SELECT CAST('lessons' AS regclass)",
          "SELECT regnamespace 'public'"]:
    check(f"teacher: refused {q!r}", run_rejected(q, teacher1))
    check(f"teacher: check_sql refuses {q!r}", check_rejected(q, teacher1))
res = runner.run_sql("SELECT l.is_public FROM lessons l WHERE l.status = %(status)s;",
                     {"status": "active"}, teacher1)
check("identifier ending in e next to a quote-free param still passes", bool(res["rows"]), res)
res = runner.run_sql("  with t AS (SELECT name FROM subjects WHERE name <> 'e') SELECT name FROM t;",
                     {}, student1)
check("lower-case WITH and a plain 'e' string still pass", bool(res["rows"]), res)


# --- identity lives in assistant_identity (keyed by the connection's pid), not in a setting --
def first(user, *queries):
    """Run the queries on one restricted connection, bypassing guard(); first value of the
    last query, or the Postgres error text."""
    try:
        with runner.connect(user) as c:
            for q in queries:
                cur = c.execute(q)
            return cur.fetchone()[0]
    except psycopg.Error as e:
        return f"ERROR {e}"


def refused_both(label, sql, user):
    check(f"run_sql refuses {label}", run_rejected(sql, user))
    check(f"check_sql refuses {label}", check_rejected(sql, user), runner.check_sql(sql, {}, user))


# the reviewer's ts_stat probes: (text).ts_stat is attribute notation for ts_stat(text),
# which runs its argument as SQL; || hides set_config / public. from any text search
TS_PUBLIC = ("WITH s AS (SELECT 'SELECT count(1)::text::tsvector FROM pub' || 'lic.payments' AS q) "
             "SELECT (s.q).ts_stat FROM s")
TS_ID = ("WITH s AS (SELECT 'SELECT set_con' || 'fig' || '(''app.{who}_id'', ''2'', false)::tsvector' AS q1, "
         "'SELECT max({who}_id)::text::tsvector FROM {table}' AS q2) "
         "SELECT (s.q1).ts_stat AS a, (s.q2).ts_stat AS b FROM s")
refused_both("public.payments via (text).ts_stat", TS_PUBLIC, teacher1)
refused_both("teacher identity via (text).ts_stat", TS_ID.format(who="teacher", table="lessons"), teacher1)
refused_both("student identity via (text).ts_stat", TS_ID.format(who="student", table="payments"), student1)
for label, q in [("bare ts_stat", "SELECT x.ts_stat FROM (SELECT 'SELECT 1' AS q) x"),
                 ("ts_stat call", "SELECT * FROM ts_stat('SELECT 1')"),
                 ("to_regclass", "SELECT to_regclass('lessons')"),
                 ("bare query_to_xml", "SELECT s.query_to_xml FROM lessons s"),
                 ("_regclass array cast", "SELECT ('{pub'||'lic.payments}')::_regclass"),
                 ("_regnamespace array cast", "SELECT ('{pub'||'lic}')::_regnamespace"),
                 ("E string right after a string", "SELECT 'a'e'\\x41'"),
                 ("u& string", "SELECT 'x' || u&'\\0041'"),
                 ("comment after a string", "SELECT 'x' -- c"),
                 ("unterminated string", "SELECT 'abc")]:
    refused_both(label, q, teacher1)

# database-level proof, guard bypassed: changing the old settings changes nothing
check("teacher: set_config no longer changes the identity",
      first(teacher1, "SELECT set_config('app.teacher_id', '2', false)",
            "SELECT max(teacher_id) FROM lessons") == 1,
      first(teacher1, "SELECT set_config('app.teacher_id', '2', false)", "SELECT max(teacher_id) FROM lessons"))
check("student: set_config no longer changes the identity",
      first(student1, "SELECT set_config('app.student_id', '2', false)",
            "SELECT max(student_id) FROM payments") == 1,
      first(student1, "SELECT set_config('app.student_id', '2', false)", "SELECT max(student_id) FROM payments"))
check("teacher: SQL run by ts_stat still sees only teacher 1",
      first(teacher1, "SELECT set_config('app.teacher_id', '2', false)",
            "SELECT word FROM ts_stat('SELECT max(teacher_id)::text::tsvector FROM lessons')") == "1",
      first(teacher1, "SELECT set_config('app.teacher_id', '2', false)",
            "SELECT word FROM ts_stat('SELECT max(teacher_id)::text::tsvector FROM lessons')"))
check("student 1: assistant_student_id() = 1", first(student1, "SELECT assistant_student_id()") == 1,
      first(student1, "SELECT assistant_student_id()"))
check("student 1: assistant_teacher_id() is NULL", first(student1, "SELECT assistant_teacher_id()") is None)
check("teacher 1: assistant_student_id() is NULL", first(teacher1, "SELECT assistant_student_id()") is None,
      first(teacher1, "SELECT assistant_student_id()"))
check("teacher 1: assistant_teacher_id() = 1", first(teacher1, "SELECT assistant_teacher_id()") == 1)
check("principal: no student / teacher id",
      first(principal, "SELECT assistant_student_id()") is None
      and first(principal, "SELECT assistant_teacher_id()") is None)
# a temporary table with the same name must not replace the real one inside the function
# (pg_temp is searched first unless the function puts it last; the GRANT lets the owner read it)
hijack = first(student1, "SET default_transaction_read_only = off",
               "CREATE TEMP TABLE assistant_identity (pid INTEGER, student_id INTEGER, teacher_id INTEGER)",
               "INSERT INTO assistant_identity VALUES (pg_backend_pid(), 2, NULL)",
               "GRANT SELECT ON assistant_identity TO PUBLIC",
               "SELECT assistant_student_id() * 100 + max(student_id) FROM payments")
check("student: a temp assistant_identity table does not change the identity", hijack == 101, hijack)

# nobody but the owner can touch assistant_identity
for label, u in everyone:
    check(f"{label}: cannot read assistant_identity",
          "permission denied" in str(first(u, "SELECT COUNT(1) FROM assistant_identity")),
          first(u, "SELECT COUNT(1) FROM assistant_identity"))
    for q in ["INSERT INTO assistant_identity (pid, student_id) VALUES (pg_backend_pid(), 2)",
              "UPDATE assistant_identity SET student_id = 2"]:
        err = first(u, "SET default_transaction_read_only = off", q)
        check(f"{label}: cannot {q.split()[0]} assistant_identity", "permission denied" in str(err), err)


def identity_rows():
    return owner("SELECT COUNT(1) FROM assistant_identity")[0][0]


try:
    before = identity_rows()
except psycopg.Error as e:
    before = f"ERROR {e}"
try:
    with runner.connect(student1) as c:
        pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        during = owner("SELECT student_id, teacher_id FROM assistant_identity WHERE pid = %s", (pid,))
    after = owner("SELECT COUNT(1) FROM assistant_identity WHERE pid = %s", (pid,))[0][0]
except psycopg.Error as e:
    during = after = f"ERROR {e}"
check("connect registers (pid, student 1) while open", during == [(1, None)], during)
check("connect removes the identity row when closed", after == 0, after)
runner.run_sql("SELECT student_id FROM payments;", {}, student1)
runner.check_sql("SELECT student_id FROM payments;", {}, student1)
try:
    runner.run_sql("SELECT nope FROM payments;", {}, student1)
except psycopg.Error:
    pass
check("no identity rows left after run_sql / check_sql / a failed run_sql",
      isinstance(before, int) and identity_rows() == before, before)
STALE_PID = 2147483000  # no backend has this pid
try:
    owner_exec("INSERT INTO assistant_identity (pid, student_id) VALUES (%s, 2)", (STALE_PID,))
    with runner.connect(teacher1):
        pass
    stale = owner("SELECT COUNT(1) FROM assistant_identity WHERE pid = %s", (STALE_PID,))[0][0]
    owner_exec("DELETE FROM assistant_identity WHERE pid = %s", (STALE_PID,))
except psycopg.Error as e:
    stale = f"ERROR {e}"
check("connect removes rows of closed connections", stale == 0, stale)

# no false positives from text inside string literals, type modifiers, LEFT JOIN, region
ok_queries = [
    ("param 'Bahçe e'", "SELECT name FROM subjects WHERE name = %(n)s OR name <> %(n)s;", {"n": "Bahçe e"}),
    ("literal 'Bahçe e'", "SELECT name FROM subjects WHERE name <> 'Bahçe e';", {}),
    ("LIKE '%%e'", "SELECT name FROM subjects WHERE name LIKE '%%e' OR name NOT LIKE '%%e';", {}),
    ("<> '-e'", "SELECT name FROM subjects WHERE name <> '-e';", {}),
    ("'$' / ';' / '--' / '\"' / public. / pg_ inside a string",
     "SELECT name FROM subjects WHERE name <> '$' AND name <> 'a;b--c/*d\"e public.x pg_y';", {}),
    ("numeric(10,2) / decimal(p,s) / varchar(n)",
     "SELECT round(avg(amount)::numeric(10,2), 2) AS avg_amount, CAST(max(amount) AS decimal(12,2)) AS top, "
     "CAST(min(student_id) AS varchar(20)) AS who FROM payments;", {}),
    ("LEFT JOIN and alias region",
     "SELECT s.name AS region, COUNT(ts.teacher_id) AS teachers FROM subjects s "
     "LEFT JOIN teacher_subjects ts ON ts.subject_id = s.subject_id GROUP BY s.name;", {}),
]
for label, q, p in ok_queries:
    err = runner.check_sql(q, p, student1)
    try:
        res = runner.run_sql(q, p, student1) if err is None else None
    except Exception as e:  # noqa: BLE001
        res, err = None, f"{type(e).__name__}: {e}"
    check(f"still passes: {label}", err is None and res is not None and bool(res["rows"]), err or res)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
