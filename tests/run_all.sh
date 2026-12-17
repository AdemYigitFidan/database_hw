#!/usr/bin/env bash
# Run every app test suite. Usage (project root): tests/run_all.sh
# The tests use DATABASE_URL from .env and remove the rows they create.
cd "$(dirname "$0")/.." || exit 1
status=0
out=$(mktemp)
for t in tests/test_*.py; do
  printf '%-32s ' "$(basename "$t")"
  .venv/bin/python "$t" > "$out" 2>&1 || status=1
  tail -1 "$out"
  grep -E "^FAIL|Error" "$out"
done
rm -f "$out"
exit $status
