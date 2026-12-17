"""Checks the model's JSON answer before its SQL runs (no database needed).

The answer must be a JSON array with exactly one object with the keys
q, status, sql, params, explanation. The SQL must be one read-only SELECT / WITH query that
keeps every value in params. runner.guard() is a second, stricter check on the SQL text; the
function allowlist is imported from runner so there is only one copy of it."""
import re

from app.assistant.runner import ALLOWED_FUNCTIONS, CALLABLE, SQL_WORDS

EXPECTED_KEYS = {"q", "status", "sql", "params", "explanation"}

PLACEHOLDER = re.compile(r"%\((\w+)\)s")

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|"
    r"execute|call|vacuum|merge|into|set|show|listen|notify|lock|"
    r"set_config|current_setting|information_schema|like|ilike|password_hash)\b|\bpg_\w*",
    re.IGNORECASE,
)

# casts allowed after :: and in CAST(x AS type)
CAST_TYPES = frozenset("""
    numeric decimal varchar text date time timestamp interval integer int bigint smallint boolean
""".split())

# function names that must not be used as a column alias (the runner refuses them), besides
# the allowed functions themselves
EXTRA_ALIAS_NAMES = frozenset("""
    age position mode version scale char_length substring replace concat floor ceil ceiling
    sign sqrt power mod div log ln exp trunc random timezone left
""".split())
ALIAS_NAMES = ALLOWED_FUNCTIONS | EXTRA_ALIAS_NAMES

# the only quoted constants allowed in the SQL text; every other value goes in params
ALLOWED_LITERALS = [
    r"(\bdate_trunc\(\s*)'(?:day|week|month|quarter|year)'",
    r"\bTIME\s+'\d{2}:\d{2}(?::\d{2})?'",
    r"\bINTERVAL\s+'\d+\s+(?:second|minute|hour|day|week|month|year)s?'",
    r"'(?:active|cancelled|student|teacher|principal)'",
]


def _inside_cast(text, pos):
    """True if text[pos] sits directly inside the parentheses of a CAST( ... call."""
    depth = 0
    for i in range(pos - 1, -1, -1):
        if text[i] == ")":
            depth += 1
        elif text[i] == "(":
            if depth == 0:
                return re.search(r"\bcast\s*$", text[:i], re.IGNORECASE) is not None
            depth -= 1
    return False


def validate_sql(sql, params, context_names=()):
    errors = []
    s = sql.strip()

    if len(s) > 3000:
        errors.append("SQL is too long")
    if "--" in s or "/*" in s:
        errors.append("SQL comments are not allowed")
    if not re.match(r"(select|with)\b", s, re.IGNORECASE):
        errors.append("SQL must start with SELECT or WITH")
    if s.count(";") != 1 or not s.endswith(";"):
        errors.append("SQL must be exactly one statement ending with a single semicolon")
    if re.search(r"[a-z0-9_](FROM|WHERE|JOIN|ORDER|GROUP|LIMIT|HAVING)\b", s):
        errors.append("keywords are glued to the previous word (missing space)")
    if "$" in s:
        errors.append("the $ character is not allowed")
    if '"' in s:
        errors.append("double-quoted names are not allowed")

    names = set(PLACEHOLDER.findall(s)) - set(context_names)
    clash = sorted(set(params) & set(context_names))
    if clash:
        errors.append("params must not contain the system-filled names: " + ", ".join(clash))
    if names != set(params):
        errors.append(f"placeholders {sorted(names)} do not match params {sorted(params)}")
    for key, value in params.items():
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            errors.append(f"param '{key}' must be a string or a number")

    clean = PLACEHOLDER.sub(":p", s).replace("%%", " ")
    if "%" in clean:
        errors.append("a single % is not allowed in the SQL text (write %% for a literal %)")

    # keep only the quoted constants we explicitly allow, then reject any other quote
    for pattern in ALLOWED_LITERALS:
        clean = re.sub(pattern, lambda m: (m.group(1) if m.groups() else "") + " 0 ",
                       clean, flags=re.IGNORECASE)
    if "'" in clean:
        errors.append("string literals are not allowed in the SQL text; use a placeholder in params")

    match = FORBIDDEN.search(clean)
    if match:
        errors.append(f"forbidden keyword: {match.group(0)}")
    if re.search(r"\bpublic\s*\.", clean, re.IGNORECASE):
        errors.append("schema prefixes (public.) are not allowed")

    if re.search(r"\b(count|sum|avg|min|max)\s*\(\s*\)", clean, re.IGNORECASE):
        errors.append("aggregate function called with no argument, for example COUNT()")
    if re.search(r"\(\s*\*|(?:\bselect|\bdistinct|,|\.)\s*\*", clean, re.IGNORECASE):
        errors.append("* is not allowed (no SELECT *, no t.*, no COUNT(*)): list columns, use COUNT(1)")

    unknown = set()
    for name in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", clean):
        if name.lower() not in CALLABLE:
            unknown.add(name)
    for name in sorted(unknown):
        errors.append(f"unknown function: {name}")

    for m in re.finditer(r"::\s*([A-Za-z_][A-Za-z0-9_]*)", clean):
        if m.group(1).lower() not in CAST_TYPES:
            errors.append(f"cast to {m.group(1)} is not allowed; use one of: "
                          + ", ".join(sorted(CAST_TYPES)))
    for m in re.finditer(r"\bas\s+([A-Za-z_][A-Za-z0-9_]*)", clean, re.IGNORECASE):
        word = m.group(1).lower()
        if _inside_cast(clean, m.start()):
            if word not in CAST_TYPES:
                errors.append(f"cast to {m.group(1)} is not allowed; use one of: "
                              + ", ".join(sorted(CAST_TYPES)))
        elif word in ALIAS_NAMES:
            errors.append(f"alias '{m.group(1)}' is a function name; pick another alias, "
                          "for example total or lesson_count")

    return errors


def validate_item(item, context_names=()):
    if not isinstance(item, dict):
        return ["response item is not a JSON object"]
    if set(item.keys()) != EXPECTED_KEYS:
        return [f"keys must be exactly {sorted(EXPECTED_KEYS)}, got {sorted(item.keys())}"]

    errors = []
    status = item["status"]
    params = item["params"]
    sql = item["sql"]

    if status not in ("ok", "refused"):
        return ["status must be 'ok' or 'refused'"]
    if not isinstance(params, dict):
        return ["params must be a JSON object"]

    if status == "refused":
        if sql is not None:
            errors.append("a refused item must have sql = null")
        if params:
            errors.append("a refused item must have empty params")
        return errors

    if not isinstance(sql, str) or not sql.strip():
        return ["an ok item must have a non-empty sql string"]
    return validate_sql(sql, params, context_names)


def validate_response(data, context_names=()):
    if not isinstance(data, list) or len(data) != 1:
        return ["response must be a JSON array with exactly one object"]
    return validate_item(data[0], context_names)
