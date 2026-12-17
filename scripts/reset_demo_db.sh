#!/usr/bin/env bash
# Rebuild the demo database from scratch: db/schema.sql + db/seed.sql + db/indexes.sql
# + db/llm_roles.sql (assistant access rules).
# Every row added while testing or clicking around is lost.
# Usage (project root): scripts/reset_demo_db.sh
# The target comes from DATABASE_URL (environment first, then .env). If the URL sets a
# search_path schema (e.g. app_final), that schema is dropped and created again;
# otherwise the 9 project tables in public are dropped.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${DATABASE_URL:-}" ]; then
  DATABASE_URL=$(grep -E '^DATABASE_URL=' .env | head -1 | cut -d= -f2-)
fi
[ -n "$DATABASE_URL" ] || { echo "DATABASE_URL is not set (.env)"; exit 1; }

# schema name from "...search_path%3D<name>..." or "...search_path=<name>..."
SCHEMA=$(printf '%s' "$DATABASE_URL" | sed -nE 's/.*search_path(%3D|=)([A-Za-z_][A-Za-z0-9_]*).*/\2/p')
SCHEMA=${SCHEMA:-public}

PSQL=(psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -q)
# hide harmless noise (DROP ... CASCADE notices, ANALYZE skipping system catalogs); errors still show
exec 2> >(grep -v -E 'NOTICE|DETAIL|drop cascades|permission denied to analyze' >&2)

if [ "$SCHEMA" = public ]; then
  "${PSQL[@]}" -c "DROP TABLE IF EXISTS lesson_participants, payments, lessons, classrooms,
                   teacher_subjects, subjects, teachers, students, users CASCADE;"
else
  "${PSQL[@]}" -c "DROP SCHEMA IF EXISTS $SCHEMA CASCADE; CREATE SCHEMA $SCHEMA;"
fi

"${PSQL[@]}" -f db/schema.sql  > /dev/null
"${PSQL[@]}" -f db/seed.sql    > /dev/null
"${PSQL[@]}" -f db/indexes.sql > /dev/null
"${PSQL[@]}" -f db/llm_roles.sql > /dev/null

"${PSQL[@]}" -At -c "SELECT 'users: ' || COUNT(1) FROM users;
                     SELECT 'lessons: ' || COUNT(1) FROM lessons;"
echo "Demo database is fresh (schema: $SCHEMA)."
