# University Teacher-Evaluation Decision Support System

## Roles and authentication
- Roles are `ADMIN`, `PROFESSOR`, and `STUDENT`.
- Students and professors can self-register with their student number or personnel code. New accounts remain pending until an administrator approves them.
- The student number or personnel code is also the username; there is no separate username field. The administrator account username is `admin`.
- Passwords are stored as hashes. Statuses are `PENDING`, `ACTIVE`, `REJECTED`, and `DISABLED`.

## Evaluations and scoring
- Answer options are weak = 1, average = 2, good = 3, and excellent = 4.
- All questions have equal weight.
- A student may evaluate each class once. A final submission cannot be edited.
- Evaluation participation (who took part) and evaluation submissions/answers (what was answered) have no link between them. Submissions do not contain a student ID and store only a date, not a time.
- Answer sheets and their answers use random UUID text keys (`uuid4().hex`) in `WITHOUT ROWID` tables, so neither the primary key nor the physical row order reveals when a sheet arrived or in which order sheets were stored. The stored date is the Asia/Tehran calendar date.
- A class result is shown only when the evaluation is `CLOSED` (effective state) and has at least 3 submissions — the same rule for every role, the administrator included. Until then no number of any kind (average, distribution, chart data, participation percentage) may appear in the HTML or in a JSON payload; the counts «N از M دانشجو» may be shown at any time. The reason is always one of three messages: not started yet, still open (results appear after the deadline), or closed with fewer than 3 answers (the anonymity message with N).
- Every average, distribution, percentage and band is computed in `app/services/scoring.py`; `func.avg`, `statistics.mean` and manual sums or means over answer scores appear in no other module. The engine publishes the visibility rule (`visible`, `hidden_reason`) so no page can render a number the rule hides.
- A professor's score is the weighted average of class averages, with each class weighted by its number of submissions; only closed classes with at least 3 submissions contribute.

## Student answering
- A student sees only the evaluations of classes where they have an active enrollment, listed with live search, derived-state, answered/unanswered and semester filters (active semester by default, with an all-semesters option) and pagination at 15 per page. Accounts without a student profile get an empty state. The navigation badge shows the count of open, still unanswered evaluations.
- The answer form exists only for an `OPEN` evaluation the student has not answered; every active question needs exactly one of its own options, and an incomplete or tampered sheet is rejected with an inline error while keeping the chosen answers. Answering twice redirects to the thank-you page instead of storing a second sheet.
- Submitting writes the participation row and the anonymous answer sheet in one transaction: validation (open window, active enrollment, not answered yet, complete sheet) runs first, both rows are inserted in a single transaction with one `commit`, and any integrity failure rolls both back. A concurrent duplicate submit therefore leaves neither a spare sheet nor an unanswered participation row.
- An evaluation of another class, or an unknown id, answers `404` so the existence of other classes' evaluations is not revealed; professors and administrators get the standard `403` page. The thank-you page carries only the evaluation id — never a submission id or any answer — and redirects to the form while the student has not answered yet.
- Stateless UI rule: every screen of this flow is a plain server-rendered page with ordinary form posts; no JavaScript-only endpoint is involved.

## Professor results
- The navigation has a professor item «نتایج ارزشیابی» (`kind="page"`) and the professor dashboard tile shows the overall weighted score of the active semester, or «—» while no class is eligible.
- `/professor/results` lists only the professor's own classes with live search (course name, course code, group) and a live semester filter (default the active semester; «همه نیم‌سال‌ها» shows only the list and the trend chart and no single weighted score). The summary carries the overall weighted score with its band badge, the eligible responses and the eligible classes. A row is one class: title = course name (the whole row is the link), subtitle = «گروه 01 · <semester>», meta = «N از M دانشجو», and the end = average + band badge when eligible, otherwise the state badge («باز», «بسته‌شده», «زمان‌بندی‌شده») with the short hidden reason. The trend chart «روند امتیاز در نیم‌سال‌ها» appears only when at least two semesters have eligible classes (the scoring trend rule).
- `/professor/results/<class_evaluation_id>` answers `404` for a class of another professor: header (course, group, semester, state, deadline), tiles (class average with band, «N از M دانشجو», participation percentage), and — when eligible only — a doughnut of the overall distribution (counts and percentages in legend and tooltip), a horizontal bar chart of the per-question averages on a fixed 1–4 axis in question order with value labels (on mobile the axis carries the question numbers, the full text is in the table below and in the tooltip) and a questions table (title = question text, meta = average and the four counts) that doubles as the text alternative. A class that is not eligible shows only the reason message: no chart and no average.
- Chart.js is vendored locally (`app/static/vendor/chart.umd.min.js`); no template loads a CDN or any external URL. Each canvas carries its data as JSON in a `data-chart-payload` attribute produced from the scoring service, uses the UI font and English digits, colours the scale with the design tokens in the fixed weak→excellent order (also labelled), keeps its height around 240px on mobile and has an `aria-label`. No student-identifying data appears in the page or in the JSON.
- Administrators and students get `403` on `/professor/*`; an anonymous request is redirected to the login page.

## Question sets and evaluation lifecycle
- A question set has a title, a version, an optional description and status `DRAFT`, `PUBLISHED` or `ARCHIVED`. Title+version is unique after normalization; only a `DRAFT` set can be edited, published or deleted; publishing needs at least one active question; `ARCHIVED` is terminal, and a set used by any evaluation can be neither archived nor deleted.
- A question belongs to one set and stores only its text, active flag and display order. The answer scale is the fixed four options (weak 1, average 2, good 3, excellent 4) and options are never editable. Question texts are normalized on save and must be unique inside their set; a duplicate that differs only in Arabic/Persian letters, digits or spacing is rejected.
- The draft workspace at `/admin/question-sets/<id>` edits the set in place without reloading the page: add, retitle, toggle, reorder and delete each post to the server and patch only the affected cards. Every mutation is still an ordinary HTML form that works without JavaScript (flash message plus redirect to the card anchor `#question-<id>`). The server validates every request and answers JSON when the caller asks for it (`Accept: application/json` or `X-Requested-With: XMLHttpRequest`): success `{ok: true, question, order, html?}`, failure `{ok: false, errors: {field: message}}` with `400`, and `403` with `errors.status` when the set is no longer a draft.
- A class evaluation has no draft stage. Its stored status is only `OPEN` or `CLOSED` and the visible state is derived at read time: `CLOSED` when the status is `CLOSED` or the closing moment has passed, `SCHEDULED` when the status is `OPEN` but `opens_at` is still in the future, otherwise `OPEN`. Nothing persists the derived state.
- Creating an evaluation (single or bulk) always creates it `OPEN`. The create form offers «همین الان» (the window starts now) or «زمان مشخص» (a Jalali opens/closes window in Tehran time); with «همین الان» the opens selects are disabled client-side and ignored server-side. Bulk creation makes one evaluation per ticked class from the list of classes without an evaluation, skips classes that already have one, and requires an active semester and a published set.
- An administrator may close an `OPEN` evaluation and reopen a `CLOSED` one only while its window has not ended (`closes_at` in the future) and its question set is still `PUBLISHED` with at least one active question. Students can answer only while the derived state is `OPEN`. Once submissions exist, the class and the question set are locked while the window stays editable.
- The evaluation list filters by derived state (`SCHEDULED`, `OPEN`, `CLOSED`) and by semester and updates live; the administrator dashboard shows open and scheduled evaluation tiles and the published question-set count, with no draft-evaluation tile.

## Demo data
- `flask --app app seed-demo` builds the development dataset and is safe to repeat; it creates its demo answer sheets through the same submission service students use (never by writing answer rows directly).
- `flask --app app seed-demo --with-answers` adds a past inactive semester «نیم‌سال دوم 1404-1405» and a mix of demo classes: closed classes with 6–10 answers, one closed class with exactly two, one open class with three and one scheduled class, so all three states and all three hidden reasons are visible and the professor trend chart has two points. The score patterns come from a fixed-seed `random.Random`, so a second run adds nothing and a second database gets the same answers. The command prints a summary built from the scoring engine.

## Interface
- The UI is in Persian, uses right-to-left layout, and displays Jalali dates.
- Navigation for every role comes from one registry (`app/navigation.py`): admins get a fixed RTL sidebar (groups «کاربران», «ساختار آموزشی» and «ارزشیابی») with a shared off-canvas drawer on narrow screens; students and professors get a top navigation bar plus the same drawer. The current page is marked with `aria-current="page"` and the pending-registrations item shows the live pending count.
- Each role has one dashboard hub that reuses the registry: greeting with the user's name, role badge and Jalali date, summary tiles, quick actions for items flagged as quick actions, one card per section, and a warning for admins when no semester is active.
- The question workspace (`admin/question_set_detail.html` plus `components/question_card.html`/`question_list.html` and `app/static/js/question_set_editor.js`) is the one *workspace* page type: it loads once, patches individual question cards through `fetch`, shows the unsaved-change count in a status bar, and asks through the shared dialog whether to save, discard or stay before leaving the page or submitting publish/archive/delete. Every other administrative page stays a plain form page. Server-side rendering stays the source of truth in both cases; the script only reuses the HTML the server returns for a new card.

## Academic structure and enrollment
- Administrators manage departments, courses, semesters, class offerings, and enrollments. Nothing is hard-deleted: departments, courses, semesters, and classes use `is_active`; enrollment removal sets `Enrollment.status` to `DROPPED` and can be restored.
- Departments have a unique normalized name and code; courses belong to a department and have a unique normalized code; semesters have a unique normalized title and strict Jalali start/end dates, with at most one active semester at a time.
- A class offering is (course, professor, semester, class_code) and is unique on (course, semester, class_code). Only active courses and ACTIVE professors are selectable for new classes; existing values remain valid on edit.
- Admin lists use the shared live-list component (search, filters, pagination, `?partial=1` fragments, no Apply/Search button). Class offerings default to the active semester filter with an all-semesters option.
- Class rosters support single and bulk enrollment, reactivation of dropped enrollments without duplicate (student, class) rows, active/dropped filtering, and live active-student counts.
- Students and professors have read-only «کلاس‌های من» pages grouped by semester, with active-semester-first ordering and empty states.

## Standards
These standards apply to every current and future feature.

1. Every list page has search, useful filters, pagination at 15 items per page, and a friendly empty state.
2. Every list has live search and live filters: no Apply/Search button; changes apply automatically.
3. Student numbers and personnel codes (and therefore student/professor usernames) are 3–20 English digits (`0`–`9`) only, stored as text so leading zeros are preserved. The literal `admin` username is reserved for the administrator account and is the only login exception. Passwords use 6–64 English letters, English digits and `! @ # $ % ^ & * _ - . ?`. Human names allow Persian/English letters, spaces and ZWNJ, but no digits.
4. Normalize Persian text before storage/search: Arabic `ي` to `ی`, Arabic `ك` to `ک`, trim and collapse spaces. Search additionally normalizes Arabic/Persian digits to English digits and ignores ZWNJ and letter case.
5. Codes and numbers are displayed LTR, including in RTL pages. Every number the system generates — counts, dates, times, statistics — uses English digits (`0`–`9`); Persian digits appear only in text a user typed, and such text always carries `dir="auto"`. A date range is never joined with «تا»: the start and the end are two labelled lines (`شروع:` / `پایان:`), each date wrapped in `<bdi>` so it stays one LTR run.
6. Every form has Persian labels, help text and inline errors, preserves non-secret values after validation errors, prevents double submission, and uses CSRF protection.
7. Destructive and status-changing actions use a confirmation modal (never `window.confirm`).
8. Flash messages use one shared success/error/info component.
9. UI dates are Jalali via `jdatetime`; database dates remain Gregorian.
10. Pages are responsive down to 360px, keyboard accessible with visible focus/labels, and use sufficient contrast.
11. Every table cell carries a `data-label` matching its column header and a `data-mobile` role, so a list whose own column is 639px or narrower drops its header row and stacks every record into one sparse row (title line with its status badge, at most two labelled facts, one footer with at most two actions); no page or table scrolls horizontally at 360px and up. A status badge never wraps or squeezes: its label stays on one line at every width, and the status column is sized from its longest label.
12. Role navigation is never duplicated per template: menu entries, drawers and dashboard cards all read from `app/navigation.py`.
13. Server-side validation is authoritative; JavaScript is convenience only.
14. Every feature includes tests and the README test checklist is kept current.
15. JavaScript-enhanced actions must still work as plain form posts (flash message plus redirect), never as script-only endpoints; a JSON response is additive and only returned when the request asks for JSON.
16. Time-dependent states are derived from stored timestamps when read, never stored as extra status values.
17. A list row is one clickable record. The title holds the only link (`a.row-link`) and that link's overlay covers the whole row, so a click anywhere on the row opens the same page — no Edit or View button, no inline `onclick`. The row's actions sit above the overlay and stay clickable; a row with no target is not clickable and shows no pointer or hover tint. Row links keep the `next` parameter of the list they were opened from, and every edit page stays reachable from its row, its detail page header or its workspace header.
18. A row offers at most two actions, both visible, rendered by the shared `row_actions(actions)` component as labelled buttons with the primary, secondary or danger variant: no `⋯` overflow menu, no icon-only button. Rare or destructive work that does not fit belongs on the detail or edit page, never behind a disclosure in the row.
19. An evaluation state has one label set across the whole application: «زمان‌بندی‌شده», «باز» and «بسته‌شده» — in lists, filters, tiles, tests and documents.
20. A state colour is one background on the single container (the `tr` on a desktop, the same `tr` as a mobile card, the tile itself): every inner cell and block stays transparent, the tint uses its own token, and an inactive record is dimmed through its text colour rather than `opacity` so its buttons stay readable. No cell carries a background of its own — not even the header band, which is painted on `thead tr`.

## Workflow
These rules apply to every change in this repository.

1. One request is delivered in small, reviewable slices: implement, run the whole test suite, then commit. Each commit must leave the suite green.
2. Never commit environment or generated state. `.venv/`, `.env`, `node_modules/`, `tests/e2e/screenshots/`, `instance/` and `*.db` stay untracked and are listed in `.gitignore`.
3. Commit messages follow Conventional Commits (`feat(scope): …`, `fix(scope): …`, `refactor(scope): …`, `test(scope): …`, `docs: …`) and describe the behaviour change, not the file list.
4. A change is finished only when `pytest` is green, the documents that describe the behaviour (`README.md`, `DESIGN.md`, this file) are updated in the same commit, and the commit is pushed to `origin`.
5. Browser layout tests live in `tests/e2e/` and are opt-in: `pytest` skips them by default, while `pytest -m e2e` runs them after `playwright install chromium`.
6. Before committing, check `git status` for untracked scratch files and remove them.
7. The last step of every task is `./scripts/ship.sh "<English conventional commit message>"`: it runs the whole suite, then commits and pushes. A failing test, a refused commit or a push waiting for approval is reported explicitly in the task summary together with the full script output; it is never skipped silently.