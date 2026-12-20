# Meridian — Tutoring Centre Database (Presentation / Live Demo Version)

Full presentation build of the Database Management Systems course project. Includes the complete Meridian institutional web interface, live SVG + OLS trend forecast analytics, interactive ACID transaction demo, and a role-scoped read-only **AI Assistant** backed by PostgreSQL Row-Level Security (`db/llm_roles.sql`).

- **Database:** PostgreSQL 16, 9 tables in 3NF, two M:N junction tables (`teacher_subjects`, `lesson_participants`), plus 3 read-only database roles with column grants & RLS (`db/llm_roles.sql`)
- **Web app:** Flask + Jinja2, semantic HTML + CSS with one progressive-enhancement script (`app/static/assistant.js`; the entire site including the assistant also works without JavaScript), **parameterized raw SQL only** (`psycopg` 3, no ORM)
- **Self-hosted assets:** All fonts (`Noto Sans`, `Noto Serif`, SIL OFL) and images are bundled locally in `app/static/`
- **Roles:** Student, Teacher, Principal

**Project report:** `Meridian_Project_Report.pdf` (English, 48 pages).

## Folder Layout

```text
Meridian_Project_Report.pdf  Project report (PDF)
app/                      Flask blueprints, raw SQL queries, analytics SVG charts, AI assistant, templates, static assets
db/                       schema.sql, seed.sql, indexes.sql, llm_roles.sql, queries.sql, explain_analysis.sql, transaction_demo.sql
db/tests/constraints.sql  20 database constraint tests
db/outputs/               Saved execution outputs of db/ scripts
scripts/reset_demo_db.sh  Rebuilds the database cleanly from all SQL scripts (incl. llm_roles.sql)
tests/                    538 automated checks (app, analytics charts, transaction demo, assistant validator/routes/LLM)
```

## Quick Start

Requirements: Python 3.11+, PostgreSQL 16 (a PostgreSQL user with superuser rights for the first setup).

```bash
# 1) database
createdb dershane
psql -d dershane -c "ALTER DATABASE dershane SET timezone TO 'Europe/Istanbul';"
psql -d dershane -f db/schema.sql
psql -d dershane -f db/seed.sql
psql -d dershane -f db/indexes.sql
psql -d dershane -f db/llm_users.sql     # once: the three read-only assistant users
psql -d dershane -f db/llm_roles.sql     # what each assistant user may read

# 2) Python environment
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3) settings: copy .env.example to .env, fill in DATABASE_URL, SECRET_KEY
#    and (for the AI assistant) GEMINI_API_KEY
cp .env.example .env

# 4) run
.venv/bin/python -m flask --app app run    # http://127.0.0.1:5000
```

To start again from clean demo data: `bash scripts/reset_demo_db.sh`.

## Presentation Highlights

- **Meridian Auth & Institutional UI (`/login`, `/register`):** Full-bleed split-screen campus exterior, minimal monogram emblem, dark institutional footer, and one-click **Switch role** demo buttons (password `1234` for all demo accounts).
- **Daily Schedule & Hour-Ruler Booking (`/admin/`, `/student/book`):** Printed-timetable style hour-grouped schedule and cross-teacher hourly free-slot ruler.
- **Analytics with Live SVG Charts & OLS Forecasts (`/admin/analytics`):** 8 collapsible live SQL reports with KPI ledger strips, inline server-rendered SVG bar/line charts, OLS linear-regression projections, numeric tables, and expandable SQL.
- **Interactive Transaction Demo (`/admin/transaction-demo`):** Step-by-step `COMMIT` (Scenario A) and `ROLLBACK` (Scenarios B, C, D) demonstrations with before/after row counts and one-click Undo.
- **Role-Scoped AI Assistant (`Ask AI`, bottom-right):** Spacious drawer tailored per role (`Student`, `Teacher`, `Principal`), read-only SQL validation + `EXPLAIN` + PostgreSQL RLS enforcement, expandable `SQL and table` inspection.

## Demo Accounts (Password: `1234`)

| Role | Email | Notes |
|---|---|---|
| Principal | `mudur@dershane.com` | Daily Schedule, CRUD, Analytics, Transaction Demo, Principal AI view |
| Teacher | `hoca1@dershane.com` | `hoca1` .. `hoca15`, Teacher AI view |
| Student (paid) | `ogrenci1@dershane.com` | Can book/join lessons, Student AI view |
| Student (not paid) | `ogrenci7@dershane.com` | Registration fee simulation (1500 TL) |
