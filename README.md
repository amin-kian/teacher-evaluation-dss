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
- `/admin/question-sets` — live-search question sets with a status filter and question counts; `/admin/question-sets/new` and `/admin/question-sets/<id>/edit` manage title, version and description; POST `/admin/question-sets/<id>/publish`, `/admin/question-sets/<id>/archive` and `/admin/question-sets/<id>/delete`.
- `/admin/question-sets/<id>` — the draft question workspace: add, retitle, toggle, reorder and delete questions in place without reloading, with a status bar for unsaved changes and a dialog before leaving the page. `?partial=1` returns only the question-list fragment. Endpoints: POST `/admin/question-sets/<id>/questions`, `/admin/questions/<id>/edit`, `/toggle`, `/move`, `/delete` — each answers JSON when the request asks for it (`Accept: application/json` or `X-Requested-With: XMLHttpRequest`) and otherwise flashes the result and redirects to `#question-<id>`.
- `/admin/evaluations` — live-search list filtered by derived state (`SCHEDULED`, `OPEN`, `CLOSED`) and semester, with `?partial=1` fragments. `/admin/evaluations/new` creates one evaluation for a class (start «همین الان» or a scheduled Jalali window), `/admin/evaluations/bulk` creates one per ticked class, `/admin/evaluations/<id>/edit` edits the window, `/admin/evaluations/<id>` shows detail and results, and POST `/admin/evaluations/<id>/open` and `/close` change the stored status.
- `/professor` — professor dashboard.
- `/student` — student dashboard.
- `/student/classes` — read-only classes where the student has an ACTIVE enrollment, grouped by semester (active semester first).
- `/professor/classes` — read-only own classes grouped by semester, with active student counts.

The initial login is **admin / admin123**. Students and professors can self-register, but cannot sign in until an administrator approves the request. Administrators can also create active student/professor accounts directly. Creating further administrator accounts is not available.

Student numbers and personnel codes are 3–20 English digits and are stored as text, preserving leading zeros. The student/professor username is the same code; only the literal administrator username `admin` is exempt. User and approval lists use live search and filters without an Apply/Search button; without JavaScript, their GET forms remain usable by pressing Enter.

Academic structure records are never hard-deleted: departments, courses, semesters, and classes use `is_active`, and enrollment removal sets status to `DROPPED` (with a restore action). Inactive records are hidden from creation select lists but remain visible in lists with an inactive badge and keep existing records working. Academic codes are normalized to uppercase English letters/digits (and hyphen for department/course codes), stored as `TEXT`; Jalali dates are entered with three selects (year, Persian month names, day) and converted server-side with `jdatetime`, and displayed as `YYYY/MM/DD` English digits in LTR cells.

Evaluations no longer have a draft stage. The stored status is only `OPEN` or `CLOSED`, and the state shown in lists, badges, filters and the dashboard is derived from that status and the window: `SCHEDULED` while an `OPEN` evaluation's start is still ahead, `CLOSED` once the status is `CLOSED` or the closing time has passed, and `OPEN` otherwise. Creating an evaluation always produces an `OPEN` one, either with «همین الان» (window starts now, the opens selects are disabled in the browser and ignored by the server) or «زمان مشخص» (a Jalali opens/closes window in Tehran time). Bulk creation covers only the classes ticked in the list of classes that still have no evaluation and reports how many were created or skipped. A `CLOSED` evaluation can be reopened while its window has not ended and its question set is still `PUBLISHED` with at least one active question; students can answer only while the derived state is `OPEN`. Question sets keep their own `DRAFT`/`PUBLISHED`/`ARCHIVED` lifecycle — «پیش‌نویس» now refers only to question sets. The dashboard tiles show open and scheduled evaluations plus the published question-set count.

The question workspace edits a draft set in place. Every question action still posts a normal form, so without JavaScript the browser flashes the result and reloads at `#question-<id>`; with JavaScript the response is JSON and only the affected card (or the order) is patched. The fixed four-option scale (weak 1 … excellent 4) is rendered with each card and can never be edited, question texts are normalized and must be unique inside their set, and every mutation of a non-draft set is refused with `403` (`errors.status`).

Run the automated test checklist with:

```bash
pytest
```

The test suite covers authentication and status transitions, role guards, transactional registration/editing, digit-only code/name validation and leading-zero preservation, normalized search and live-list partials/pagination/filter preservation, password reset, CSRF, rendered credential-field attributes, hints, and toggle markup, academic structure CRUD/toggles/duplicates, Jalali conversion and validation, semester activation transactions, class search/default semester behavior, search-select API limits/normalization, enrollment single/bulk/drop/restore flows, read-only my-classes pages, the navigation registry and dashboard hubs (per-role menu contents, `aria-current`, live pending badge, tiles, quick actions, shared drawer markup, `data-label` on every table cell), the question-set workspace (page and `?partial=1` fragment hooks, read-only published view, JSON contracts for add/edit/toggle/move/delete, normalized duplicate and blank rejection, `403` on a non-draft set, no-script redirects to `#question-<id>`, administrator-only access), the evaluation lifecycle (derived `SCHEDULED`/`OPEN`/`CLOSED` states and their labels/badges, no `DRAFT`, window-boundary and reopen rules, «همین الان» vs scheduled start with ignored opens selects, ticked-class bulk creation, state filter and detail results threshold), and the idempotent `seed-demo` command. UI regression checklist: verify RTL and Jalali dates with English digits, check mobile layout at 360px on all new forms/lists/class detail, verify the admin sidebar at ≥1024px, the drawer (focus trap, `Escape`, overlay click, focus return, scroll lock) and card-stacked tables below 640px, verify breadcrumbs, search-select keyboard navigation (arrow keys, Enter, Escape) and name+code display, password toggle with a 64-character value, invalid input warnings/dismissal, confirmation modals for toggles/drops/restores, live-list debounce/stale-request handling, fragment-swap actions in a browser, and — in the question workspace — adding, editing, reordering, toggling and deleting questions without a page reload, the unsaved-changes dialog (save/discard/stay), and the same actions with JavaScript disabled.
