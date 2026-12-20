"""Run the assistant's SQL as a role-specific, read-only database user.

What each role can see is enforced by PostgreSQL (db/llm_roles.sql: column grants and
row level security), not by this code. The site's own connection (DATABASE_URL) never runs
the assistant's SQL; it is only used to register who is behind a restricted connection.

Identity: connect() reads the restricted connection's pg_backend_pid() and, on the owner
connection, writes (pid, student_id, teacher_id) into assistant_identity. The policies read
it through assistant_student_id() / assistant_teacher_id(). The restricted users have no
rights on that table, so no SQL they run (even SQL hidden inside a string and run by a
built-in) can change who they are.

guard() is a second layer in front of the database: one SELECT / WITH query, current schema
only, and only the functions in CALLABLE. It looks at the code of the query, not inside
its string literals."""
import os
import re
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from functools import cache

import psycopg

MAX_ROWS = 50

URL_BY_ROLE = {
    "principal": "ASSISTANT_DB_URL_PRINCIPAL",
    "teacher": "ASSISTANT_DB_URL_TEACHER",
    "student": "ASSISTANT_DB_URL_STUDENT",
}

# (pattern, reason) - checked case-insensitively on the code outside string literals
FORBIDDEN = [
    # one query: no DO / SET / TABLE / ... statements
    (r"\A(?!\s*(select|with)\b)", "Only SELECT / WITH queries are allowed."),
    # $$...$$ is a string too, and $1 a parameter the runner does not send
    (r"\$", "The $ character (dollar quoting, $1) is not allowed."),
    # 'public.payments'::regclass (or ::_regclass, the array type) finds objects in any schema
    (r"\b_?reg(class|collation|config|dictionary|namespace|oper|operator|proc|procedure|role|type)\b",
     "reg* types (regclass, ...) are not allowed."),
    # the old identity settings; harmless now, still refused
    (r"\b(set_config|current_setting)\b", "set_config / current_setting are not allowed."),
    # only the current schema: the roles may have grants in other schemas (public)
    (r"\bpublic\s*\.", "Only the tables of the current schema can be used (no public.)."),
    (r"\bpg_", "System catalogs (pg_...) cannot be used."),
    (r"\binformation_schema\b", "information_schema cannot be used."),
    (r'"', "Double-quoted names are not allowed."),
    # a comment can hide a name: public/**/.payments
    (r"--|/\*", "SQL comments are not allowed."),
]

# A name followed by "(" must be in CALLABLE. Without this list, built-ins such as
# query_to_xml('...') could run any SQL text.
# app/assistant/validator.py imports these sets from here.
ALLOWED_FUNCTIONS = frozenset("""
    count sum avg min max lower upper strpos starts_with right length coalesce nullif
    date_trunc row_number rank dense_rank round abs now greatest least extract date_part
    cast to_char trim lag lead first_value last_value ntile percent_rank cume_dist
""".split())
SQL_WORDS = frozenset("""
    exists in and or not as on over from where join select with by when then else case
    distinct having limit union values any all between using filter partition like left
""".split())
# numeric(10,2), decimal(10,2), varchar(20): type modifiers, not function calls
TYPE_MODIFIERS = frozenset("numeric decimal varchar".split())
CALLABLE = ALLOWED_FUNCTIONS | SQL_WORDS | TYPE_MODIFIERS
# type names that are also names of (harmless cast) functions: now()::date, interval '1 day'
SAFE_TYPES = frozenset("""
    date time timestamp interval text numeric decimal integer int bigint smallint boolean
    varchar char
""".split())
CALL = re.compile(r"(\w+)\s*\(")
NAME = re.compile(r"[^\W\d]\w*")                  # a word that does not start with a digit
PLACEHOLDER = re.compile(r"%%|%(\(\w+\))?[sbt]")  # psycopg: %(name)s, %s, %% (a literal %)
# E'..' / U&'..' strings know backslash escapes (E'\x28' is "("), which would hide a call.
# The prefix starts a new token unless a letter or _ comes before it (then it ends a name).
ESCAPE_PREFIX = re.compile(r"(?<![^\W\d])(e|u&)\Z", re.IGNORECASE)


class RunnerRejected(ValueError):
    """The SQL was refused before it was sent to the database."""


def code_of(sql):
    """sql with every standard string literal ('...', with '' for a quote) replaced by ''.
    Raises RunnerRejected for an E'...' / U&'...' string or a string that is not closed."""
    code = []
    pos = 0
    while True:
        start = sql.find("'", pos)
        if start < 0:
            code.append(sql[pos:])
            return "".join(code)
        if ESCAPE_PREFIX.search(sql[pos:start]):
            raise RunnerRejected("Escape strings (E'...', U&'...') are not allowed.")
        code.append(sql[pos:start] + "''")
        end = start + 1
        while True:
            end = sql.find("'", end)
            if end < 0:
                raise RunnerRejected("A string literal is not closed.")
            if not sql.startswith("''", end):
                break
            end += 2
        pos = end + 1


@cache
def _catalog():
    """(every function name in the database, the current schema's table and column names),
    read once on the owner connection."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        functions = {r[0].lower() for r in conn.execute("SELECT DISTINCT proname FROM pg_catalog.pg_proc")}
        schema_names = set()
        for table, column in conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema()"):
            schema_names.update((table.lower(), column.lower()))
    return frozenset(functions), frozenset(schema_names)


def guard(sql):
    """Raise RunnerRejected unless sql is a single SELECT / WITH query that stays in the
    current schema and calls only CALLABLE. One trailing ';' is allowed."""
    code = code_of(sql)
    for pattern, reason in FORBIDDEN:
        if re.search(pattern, code, re.IGNORECASE):
            raise RunnerRejected(reason)
    for name in CALL.findall(code):
        if name.lower() not in CALLABLE:
            raise RunnerRejected(f"Function not allowed: {name}")
    # (text).ts_stat calls ts_stat(text) without "(": a word that names a function is refused
    # unless it is allowed anyway or is one of our table / column names
    functions, schema_names = _catalog()
    for name in NAME.findall(PLACEHOLDER.sub(" ", code)):
        low = name.lower()
        if low in functions and low not in CALLABLE | SAFE_TYPES | schema_names:
            raise RunnerRejected(f"Function not allowed: {name} (function names cannot be used as names)")
    body = code.strip()
    if body.endswith(";"):
        body = body[:-1]
    if ";" in body:
        raise RunnerRejected("Only one SQL statement is allowed.")


@contextmanager
def connect(user):
    """Restricted connection for g.user's role, registered in assistant_identity while open:
    with connect(user) as conn: ..."""
    student_id = user.get("student_id") if user["role"] == "student" else None
    teacher_id = user.get("teacher_id") if user["role"] == "teacher" else None
    # the owner connection is opened here (not Flask's g), so this also works outside a request
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as owner, \
            psycopg.connect(os.environ[URL_BY_ROLE[user["role"]]], autocommit=True) as conn:
        pid = conn.execute("SELECT pg_backend_pid()").fetchone()[0]
        with owner.transaction():
            # this pid's old row, and rows of connections that are gone
            owner.execute("DELETE FROM assistant_identity WHERE pid = %(pid)s "
                          "OR pid NOT IN (SELECT pid FROM pg_stat_activity)", {"pid": pid})
            owner.execute("INSERT INTO assistant_identity (pid, student_id, teacher_id) "
                          "VALUES (%(pid)s, %(student_id)s, %(teacher_id)s)",
                          {"pid": pid, "student_id": student_id, "teacher_id": teacher_id})
        try:
            yield conn
        finally:
            # before conn closes, so the row never outlives the connection that owns the pid
            owner.execute("DELETE FROM assistant_identity WHERE pid = %(pid)s", {"pid": pid})


def check_sql(sql, params, user):
    """Let PostgreSQL plan the query without running it: error text, or None if it is valid."""
    try:
        guard(sql)
        with connect(user) as conn:
            # prepare=True: extended query protocol, which also refuses a second statement
            conn.execute("EXPLAIN " + sql, params, prepare=True)
        return None
    except (RunnerRejected, psycopg.Error) as e:
        return str(e)


def _plain(value):
    """Turn a database value into something JSON can hold."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return value


def run_sql(sql, params, user):
    """Run the query and return at most MAX_ROWS rows: {"columns": [...], "rows": [[...]]}.
    Raises RunnerRejected (see guard) or psycopg.Error."""
    guard(sql)
    with connect(user) as conn:
        return _fetch(conn, sql, params)


def _fetch(conn, sql, params):
    cur = conn.execute(sql, params, prepare=True)
    if cur.description is None:
        raise RunnerRejected("Only queries that return rows are allowed.")
    columns = [col.name for col in cur.description]
    rows = [[_plain(v) for v in row] for row in cur.fetchmany(MAX_ROWS)]
    return {"columns": columns, "rows": rows}


def check_and_run_sql(sql, params, user):
    """EXPLAIN + run on a single restricted connection: returns (out, None) or (None, error_str)."""
    try:
        guard(sql)
        with connect(user) as conn:
            conn.execute("EXPLAIN " + sql, params, prepare=True)
            return _fetch(conn, sql, params), None
    except (RunnerRejected, psycopg.Error) as e:
        return None, str(e)
