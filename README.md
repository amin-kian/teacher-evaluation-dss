# Teacher Evaluation DSS

A Flask foundation for a university teacher-evaluation decision support system with Persian, right-to-left authentication, role-based dashboards, and administrator user management. See [SPEC.md](SPEC.md) for the product requirements.

## Setup

Requires Python 3.11 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Initialize and run

```bash
flask --app app init-db
flask --app app seed-demo
flask --app app run
```

The initialization command creates the SQLite database and, if one does not already exist, an administrator account with username `admin` and password `admin123`. **Change these default credentials and set a secure `SECRET_KEY` before deployment.** To drop and recreate every table and recreate the default admin (all database data will be deleted), run:

```bash
flask --app app init-db --reset
```

### Demo data (development only)

In a development database, create the idempotent demo dataset with:

```bash
flask --app app seed-demo
```

It is safe to run more than once and creates 3 active professors (`9001`, `9002`, `9003`), 10 active students (`40001`–`40010`), 2 departments (کامپیوتر، ریاضی), 4 courses, the active semester «نیم‌سال اول ۱۴۰۵-۱۴۰۶» (1405/07/01–1405/11/10), and 5 classes with 5–10 active enrollments each. All demo users use the password **Demo@1234**. The command prints the demo logins at the end. Use it only for local development.

## Routes

- `/login` — sign in with `admin` or a student number/personnel code.
- `/register` — public student/professor registration; accounts wait for administrator approval.
- `/logout` — sign out (POST).
- `/admin` — administrator dashboard.
- `/admin/approvals` — search, paginate, approve, reject, or bulk-approve registrations.
- `/admin/users` — search and filter users by role/status, with 15-item pages.
- `/admin/users/new` — create an immediately active student or professor account.
- `/admin/users/<id>/edit` — edit name, code, and status.
- `/admin/users/<id>/password` — set a user's password (separate form).
- `/admin/departments` — live-search departments (name/code), status filter, course counts; `/admin/departments/new` and `/admin/departments/<id>/edit`; POST `/admin/departments/<id>/toggle`.
- `/admin/courses` — live-search courses (name/code/department name), department and status filters; `/admin/courses/new` and `/admin/courses/<id>/edit`; POST `/admin/courses/<id>/toggle`.
- `/admin/semesters` — live-search semesters sorted by start date descending, with active semester highlighted; Jalali date selects on create/edit; POST `/admin/semesters/<id>/toggle` activates one and deactivates others atomically.
- `/admin/classes` — live-search class offerings (course, code, professor, group) with semester (default active semester, with «همه نیم‌سال‌ها»), department, and status filters; `/admin/classes/new` and `/admin/classes/<id>/edit`.
- `/admin/classes/<id>` — class header card and live roster (search + active/dropped filter); single add, bulk add by pasted student numbers, POST `/admin/classes/<id>/enrollments/<enrollment_id>/drop` (sets `DROPPED`) and `/restore`; `/admin/classes/<id>/toggle` toggles the class.
- `/admin/api/professors?q=` and `/admin/api/students?q=` — ADMIN-only JSON search endpoints for the reusable search-select component (ACTIVE users only, max 20, normalized tokenized search). `/admin/api/courses?q=` serves active courses for the class form.
- `/professor` — professor dashboard.
- `/student` — student dashboard.
- `/student/classes` — read-only classes where the student has an ACTIVE enrollment, grouped by semester (active semester first).
- `/professor/classes` — read-only own classes grouped by semester, with active student counts.

The initial login is **admin / admin123**. Students and professors can self-register, but cannot sign in until an administrator approves the request. Administrators can also create active student/professor accounts directly. Creating further administrator accounts is not available.

Student numbers and personnel codes are 3–20 English digits and are stored as text, preserving leading zeros. The student/professor username is the same code; only the literal administrator username `admin` is exempt. User and approval lists use live search and filters without an Apply/Search button; without JavaScript, their GET forms remain usable by pressing Enter.

Academic structure records are never hard-deleted: departments, courses, semesters, and classes use `is_active`, and enrollment removal sets status to `DROPPED` (with a restore action). Inactive records are hidden from creation select lists but remain visible in lists with an inactive badge and keep existing records working. Academic codes are normalized to uppercase English letters/digits (and hyphen for department/course codes), stored as `TEXT`; Jalali dates are entered with three selects (year, Persian month names, day) and converted server-side with `jdatetime`, and displayed as `YYYY/MM/DD` English digits in LTR cells.

Run the automated test checklist with:

```bash
pytest
```

The test suite covers authentication and status transitions, role guards, transactional registration/editing, digit-only code/name validation and leading-zero preservation, normalized search and live-list partials/pagination/filter preservation, password reset, CSRF, rendered credential-field attributes, hints, and toggle markup, academic structure CRUD/toggles/duplicates, Jalali conversion and validation, semester activation transactions, class search/default semester behavior, search-select API limits/normalization, enrollment single/bulk/drop/restore flows, read-only my-classes pages, the navigation registry and dashboard hubs (per-role menu contents, `aria-current`, live pending badge, tiles, quick actions, shared drawer markup, `data-label` on every table cell), and the idempotent `seed-demo` command. UI regression checklist: verify RTL and Jalali dates with English digits, check mobile layout at 360px on all new forms/lists/class detail, verify the admin sidebar at ≥1024px, the drawer (focus trap, `Escape`, overlay click, focus return, scroll lock) and card-stacked tables below 640px, verify breadcrumbs, search-select keyboard navigation (arrow keys, Enter, Escape) and name+code display, password toggle with a 64-character value, invalid input warnings/dismissal, confirmation modals for toggles/drops/restores, live-list debounce/stale-request handling, and fragment-swap actions in a browser.# teacher-evaluation-dss
