"""Checks for app/assistant/validator.py (no database needed). Run from the project root:
    .venv/bin/python tests/test_assistant_validator.py"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from app.assistant import runner, validator  # noqa: E402
from app.assistant.validator import validate_response  # noqa: E402

CTX = ("current_student_id", "current_teacher_id", "today", "now_hour")
results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def ok(sql, params=None, **extra):
    item = {"q": 1, "status": "ok", "sql": sql, "params": params or {}, "explanation": "x"}
    item.update(extra)
    return [item]


def refused(**over):
    item = {"q": 1, "status": "refused", "sql": None, "params": {}, "explanation": "x"}
    item.update(over)
    return [item]


def accepted(name, data, ctx=CTX):
    errors = validate_response(data, ctx)
    check("accepts: " + name, not errors, errors)


def rejected(name, data, ctx=CTX, word=None):
    errors = validate_response(data, ctx)
    good = bool(errors) and (word is None or any(word in e for e in errors))
    check("rejects: " + name, good, errors or "accepted")


# --- accepted ---
accepted("teacher's own lessons", ok(
    "SELECT l.lesson_id FROM lessons l WHERE l.teacher_id = %(current_teacher_id)s LIMIT 50;"),
    ("current_teacher_id",))
accepted("good refusal", refused())
accepted("upcoming lessons with today / now_hour", ok(
    "SELECT l.lesson_date, l.slot FROM lessons l WHERE l.status = 'active' AND "
    "(l.lesson_date > %(today)s OR (l.lesson_date = %(today)s AND l.slot > %(now_hour)s)) "
    "ORDER BY l.lesson_date, l.slot LIMIT 50;"))
accepted("param value and COUNT(1)", ok(
    "SELECT COUNT(1) AS lesson_count FROM lessons l JOIN subjects s ON s.subject_id = l.subject_id "
    "WHERE LOWER(s.name) = LOWER(%(subject)s);", {"subject": "Matematik"}))
accepted("strpos contains", ok(
    "SELECT u.full_name FROM users u WHERE strpos(LOWER(u.full_name), LOWER(%(p)s)) > 0 LIMIT 50;",
    {"p": "ahmet"}))
accepted("allowed casts and type modifier", ok(
    "SELECT ROUND(AVG(p.amount)::numeric(10,2), 2) AS avg_amount FROM payments p;"))
accepted("%% modulo", ok("SELECT l.lesson_id FROM lessons l WHERE l.slot %% 2 = 0 LIMIT 50;"))
accepted("date param cast", ok(
    "SELECT l.lesson_id FROM lessons l WHERE l.lesson_date >= %(d)s::date LIMIT 50;",
    {"d": "2026-12-01"}))
accepted("LAG window", ok(
    "SELECT m, LAG(total) OVER (ORDER BY m) AS prev_total FROM (SELECT date_trunc('month', "
    "l.lesson_date) AS m, COUNT(1) AS total FROM lessons l GROUP BY 1) t LIMIT 50;"))

# --- rejected ---
rejected("password_hash", ok("SELECT u.password_hash FROM users u LIMIT 50;"), word="password_hash")
rejected("DELETE", ok("DELETE FROM lessons;"))
rejected("SET x", ok("SET x = 1;"))
for kw in ("SHOW", "LISTEN", "NOTIFY", "LOCK"):
    rejected(kw, ok(f"SELECT 1 FROM lessons l WHERE {kw} x LIMIT 50;"), word="forbidden")
rejected("string literal", ok("SELECT u.user_id FROM users u WHERE u.full_name = 'Ali' LIMIT 50;"))
rejected("-- comment", ok("SELECT 1 FROM users -- hi\nLIMIT 50;"))
rejected("/* comment", ok("SELECT 1 FROM users /* hi */ LIMIT 50;"))
rejected("two statements", ok("SELECT 1; DROP TABLE users;"))
rejected("no semicolon", ok("SELECT u.user_id FROM users u LIMIT 50"))
rejected("params hold current_student_id", ok(
    "SELECT l.lesson_id FROM lessons l WHERE l.owner_student_id = %(current_student_id)s LIMIT 50;",
    {"current_student_id": 1}), word="system-filled")
rejected("params hold today", ok(
    "SELECT l.lesson_id FROM lessons l WHERE l.lesson_date = %(today)s LIMIT 50;",
    {"today": "2026-12-17"}), word="system-filled")
rejected("unknown function pg_sleep", ok("SELECT pg_sleep(5);"))
rejected("unknown function date_tr", ok("SELECT date_tr(l.lesson_date) AS d FROM lessons l;"), word="unknown function")
rejected("LIKE", ok("SELECT u.user_id FROM users u WHERE u.full_name LIKE %(p)s LIMIT 50;", {"p": "a"}))
rejected("single % in text", ok("SELECT l.lesson_id FROM lessons l WHERE l.slot % 2 = 0 LIMIT 50;"))
rejected("double-quoted name", ok('SELECT u."email" FROM users u LIMIT 50;'))
rejected("dollar sign", ok("SELECT 1 FROM users u WHERE u.user_id = $1;"))
rejected("E'' string", ok("SELECT E'x' FROM users u;"))
rejected("public. prefix", ok("SELECT l.lesson_id FROM public.lessons l LIMIT 50;"))
rejected("information_schema", ok("SELECT table_name FROM information_schema.tables LIMIT 50;"))
rejected("cast to timestamptz", ok("SELECT l.created_at::timestamptz AS t FROM lessons l LIMIT 50;"), word="cast")
rejected("cast to regclass", ok("SELECT l.lesson_id::regclass AS t FROM lessons l LIMIT 50;"), word="cast")
rejected("CAST(.. AS int4)", ok("SELECT CAST(l.slot AS int4) AS s FROM lessons l LIMIT 50;"), word="cast")
rejected("function name as alias", ok("SELECT COUNT(1) AS count FROM lessons l;"), word="alias")
rejected("alias age", ok("SELECT s.grade_level AS age FROM students s LIMIT 50;"), word="alias")
rejected("SELECT *", ok("SELECT * FROM lessons LIMIT 50;"), word="*")
rejected("l.* column list", ok("SELECT l.* FROM lessons l LIMIT 50;"), word="*")
rejected("COUNT(*)", ok("SELECT COUNT(*) AS total FROM lessons;"))
rejected("COUNT()", ok("SELECT COUNT() FROM lessons;"))
rejected("unknown placeholder vs params", ok(
    "SELECT u.user_id FROM users u WHERE u.full_name = %(a)s LIMIT 50;", {"b": "x"}))
rejected("param bool", ok(
    "SELECT u.user_id FROM users u WHERE u.full_name = %(a)s LIMIT 50;", {"a": True}))
rejected("glued keyword", ok("SELECT COUNT(1) AS totalFROM lessons l;"))
rejected("extra key", ok("SELECT 1 FROM users u;", sql_params={}))
rejected("refused with sql", refused(sql="SELECT 1;"))
rejected("not a list", {"q": 1})
rejected("two items", ok("SELECT 1 FROM users u;") * 2)

# the function allowlist is the runner's, not a copy
check("allowlist shared with runner",
      validator.ALLOWED_FUNCTIONS is runner.ALLOWED_FUNCTIONS and validator.SQL_WORDS is runner.SQL_WORDS)
prompt = open(os.path.join(ROOT, "app", "assistant", "prompt.txt"), encoding="utf-8").read()
check("prompt never names password_hash", "password_hash" not in prompt)
check("prompt lists every allowed function", all(f in prompt for f in runner.ALLOWED_FUNCTIONS),
      [f for f in runner.ALLOWED_FUNCTIONS if f not in prompt])
for name in ("%(today)s", "%(now_hour)s", "%(current_student_id)s", "%(current_teacher_id)s"):
    check("prompt explains " + name, name in prompt)

examples = [line.strip() for line in prompt.splitlines() if line.strip().startswith(("SELECT ", "WITH "))]
check("prompt has example queries", len(examples) >= 3, len(examples))
for idx, ex in enumerate(examples, 1):
    ex_params = {p: "test" for p in set(validator.PLACEHOLDER.findall(ex)) - set(CTX)}
    accepted(f"the prompt's own example query #{idx}", ok(ex, ex_params))
check("prompt names the forbidden syntax", all(w in prompt for w in ("timestamptz", "%%", "never SELECT *", "LIKE")))

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
