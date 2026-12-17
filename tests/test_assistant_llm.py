"""Gemini pipeline (app/assistant/llm.py) with a fake model: question -> SQL -> rows -> answer.
Never calls the real API. Run from the project root:
    .venv/bin/python tests/test_assistant_llm.py
Creates no rows."""
import json
import logging
import os
import sys

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.assistant import llm  # noqa: E402
from app.auth import LOAD_USER_SQL  # noqa: E402

results = []
logging.disable(logging.CRITICAL)  # the expected failures below would fill the output with tracebacks


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def owner(q, p=None):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row) as c:
        return c.execute(q, p).fetchall()


def user_with_role(role):
    uid = owner("SELECT user_id FROM users WHERE role = %s ORDER BY user_id LIMIT 1", (role,))[0]["user_id"]
    return owner(LOAD_USER_SQL, {"user_id": uid})[0]


def item(status="ok", sql=None, params=None, explanation="Test."):
    return json.dumps([{"q": 1, "status": status, "sql": sql, "params": params or {},
                        "explanation": explanation}])


GOOD_SQL = "SELECT COUNT(1) AS total FROM teachers;"
STUDENT_SQL = ("SELECT COUNT(1) AS total FROM lesson_participants "
               "WHERE student_id = %(current_student_id)s;")

queue, calls = [], []


def fake_generate(contents, config, **kw):
    calls.append(contents)
    nxt = queue.pop(0)
    if isinstance(nxt, Exception):
        raise nxt
    return nxt


real_generate = llm._generate
llm._generate = fake_generate
principal = user_with_role("principal")
student = user_with_role("student")
teacher = user_with_role("teacher")


def run(replies, question="How many teachers are there?", user=principal):
    queue[:] = list(replies)
    calls.clear()
    return llm.answer(question, user)


# 1 valid JSON -> rows from the DB, compose text
n_teachers = owner("SELECT COUNT(1) AS n FROM teachers")[0]["n"]
r = run([item(sql=GOOD_SQL), "There are some teachers."])
check("ok status", r["status"] == "ok", r)
check("rows from the database", r["rows"] == [[n_teachers]] and r["columns"] == ["total"], r)
check("text is the compose output", r["text"] == "There are some teachers.", r)
check("one attempt, sql kept", r["attempts"] == 1 and r["sql"] == GOOD_SQL and r["seconds"] >= 0, r)

# 2 repair: first answer is rejected, second is valid
r = run([item(sql="SELECT * FROM users;"), item(sql=GOOD_SQL), "Done."])
check("repair gives ok after 2 attempts", r["status"] == "ok" and r["attempts"] == 2, r)
check("repair message lists the problems",
      len(calls) == 3 and "rejected" in calls[1][-1].parts[0].text, calls)

# 3 two invalid answers
r = run([item(sql="SELECT * FROM users;"), "not json at all"])
check("two invalid -> error", r["status"] == "error" and r["attempts"] == 2, r)
check("error text is polite", r["text"] == llm.SORRY and r["sql"] is None, r)

# 4 refused
r = run([item(status="refused", explanation="I cannot change data.")], "Delete all lessons")
check("refused uses the explanation", r["status"] == "refused" and r["text"] == "I cannot change data."
      and r["sql"] is None, r)

# 5 API failure and missing key
r = run([RuntimeError("boom")])
check("_generate raising -> error", r["status"] == "error"
      and r["text"] == "The assistant is not available right now.", r)
saved = os.environ.pop("GEMINI_API_KEY", None)
llm._generate = real_generate
try:
    r = llm.answer("How many teachers are there?", principal)
    check("no GEMINI_API_KEY -> error, no exception", r["status"] == "error"
          and r["text"] == "The assistant is not available right now.", r)
except Exception as exc:
    check("no GEMINI_API_KEY -> error, no exception", False, repr(exc))
finally:
    llm._generate = fake_generate
    if saved is not None:
        os.environ["GEMINI_API_KEY"] = saved

# 6 first user message
run([item(sql=GOOD_SQL), "ok"])
first = calls[0][0].parts[0].text
subjects = [s["name"] for s in owner("SELECT name FROM subjects ORDER BY name")]
today = owner("SELECT to_char(current_date, 'FMDay, YYYY-MM-DD') AS d")[0]["d"]
check("first message has Today is + date", f"Today is {today}." in first and "Current hour:" in first, first)
check("first message lists every subject", all(s in first for s in subjects), first)
check("first message ends with the question", first.rstrip().endswith("How many teachers are there?"), first)
check("principal note", "principal" in first.lower(), first)

# 7 student: identity param filled by the server
r = run([item(sql=STUDENT_SQL), "You have some lessons."], "How many lessons do I have?", student)
mine = owner("SELECT COUNT(1) AS n FROM lesson_participants WHERE student_id = %s", (student["student_id"],))[0]["n"]
check("student: current_student_id filled in", r["status"] == "ok"
      and r["params"].get("current_student_id") == student["student_id"], r)
check("student: only own rows", r["rows"] == [[mine]], r)
check("student note mentions placeholder", "current_student_id" in calls[0][0].parts[0].text, calls[0])

# 8 teacher note
r = run([item(sql="SELECT COUNT(1) AS total FROM lessons WHERE teacher_id = %(current_teacher_id)s;"), "x"],
        "How many lessons do I teach?", teacher)
check("teacher: current_teacher_id filled in", r["status"] == "ok"
      and r["params"].get("current_teacher_id") == teacher["teacher_id"], r)
check("teacher note mentions placeholder", "current_teacher_id" in calls[0][0].parts[0].text, calls[0])

# 9 compose failure -> fallback text
r = run([item(sql=GOOD_SQL), RuntimeError("compose down")])
check("compose failure -> fallback, still ok", r["status"] == "ok" and r["text"] == str(n_teachers), r)

# 10 system-filled today / now_hour work in a real query (upcoming lessons)
UPCOMING = ("SELECT COUNT(1) AS total FROM lessons WHERE lesson_date > %(today)s "
            "OR (lesson_date = %(today)s AND slot > %(now_hour)s);")
r = run([item(sql=UPCOMING), "Some."], "How many upcoming lessons are there?")
check("today / now_hour params run against the DB", r["status"] == "ok" and len(r["rows"]) == 1
      and "today" in r["params"] and isinstance(r["params"]["now_hour"], int), r)

# 11 real _generate with a fake client and a fake clock: deadline, one compose try
from google.genai import errors  # noqa: E402


class FakeClock:
    def __init__(self):
        self.now, self.slept = 1000.0, 0.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.slept += seconds
        self.now += seconds


class Reply:
    def __init__(self, text):
        self.text = text


class FakeClient:
    """Answers `script` in order; after that every call is a 429. Each call takes 1 s."""
    def __init__(self, script, clock):
        self.script, self.clock, self.calls = list(script), clock, 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls += 1
        self.last_timeout = config.http_options.timeout if config.http_options else None
        self.clock.now += 1
        if self.script:
            return Reply(self.script.pop(0))
        raise errors.APIError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                              "message": "quota, retry in 8s"}})


real_time, real_get_client = llm.time, llm._get_client
llm._generate = real_generate
try:
    clock = FakeClock()
    client = FakeClient([], clock)
    llm.time, llm._get_client = clock, lambda: client
    r = llm.answer("How many teachers are there?", principal)
    check("429 storm: error with the exact unavailable text",
          r["status"] == "error" and r["text"] == llm.UNAVAILABLE, r)
    check("429 storm: ends within the 30 s deadline", clock.now - 1000.0 <= 30, clock.now - 1000.0)
    check("HTTP timeout stays >= 10000 ms (Gemini minimum)", client.last_timeout >= 10000, client.last_timeout)

    clock = FakeClock()
    client = FakeClient([item(sql=GOOD_SQL)], clock)
    llm.time, llm._get_client = clock, lambda: client
    r = llm.answer("How many teachers are there?", principal)
    check("compose failing: fallback text, still ok", r["status"] == "ok" and r["text"] == str(n_teachers), r)
    check("compose is tried exactly once (1 generation + 1 compose)", client.calls == 2, client.calls)
    check("compose failure does not sleep", clock.slept == 0, clock.slept)

    # 12 daily quota 429 fails over immediately to fallback model without sleeping
    class DailyQuotaClient:
        def __init__(self, clock):
            self.clock, self.models_called = clock, []
            self.models = self

        def generate_content(self, model, contents, config):
            self.models_called.append(model)
            self.clock.now += 1
            if model == "gemini-3.5-flash-lite":
                raise errors.APIError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                                      "message": "PerDay quota, retry in 32000s"}})
            return Reply(item(sql=GOOD_SQL) if len(self.models_called) <= 2 else "Fallback ok.")

    llm._daily_exhausted.clear()
    clock = FakeClock()
    dq_client = DailyQuotaClient(clock)
    llm.time, llm._get_client = clock, lambda: dq_client
    r = llm.answer("How many teachers are there?", principal)
    check("daily quota fails over to fallback model", r["status"] == "ok" and r["text"] == "Fallback ok.", r)
    check("daily quota failover does not sleep", clock.slept == 0, clock.slept)
    check("daily quota failover switches model", "gemini-3.1-flash-lite" in dq_client.models_called, dq_client.models_called)
    llm._daily_exhausted.clear()
finally:
    llm._daily_exhausted.clear()
    llm.time, llm._get_client, llm._generate = real_time, real_get_client, fake_generate

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
