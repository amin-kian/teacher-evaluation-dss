"""Browser layout checks: nothing scrolls sideways, at any width, for any role.

The suite starts the real app on a throwaway SQLite database seeded with
`seed-demo`, drives it with Chrome through Playwright and measures the live
layout. It is marked ``e2e`` so the default test run stays browser-free:

    pytest -m e2e

Screenshots of the 360px card layout are written to ``tests/e2e/screenshots``
(git-ignored) so a failing card can be inspected without re-running the probe.
"""

import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402

pytestmark = pytest.mark.e2e

SHOTS = Path(__file__).resolve().parent / "screenshots"

# The widths the interface is required to support, from phone to desktop.
WIDTHS = (360, 390, 768, 1024, 1280, 1440)

DEMO_PASSWORD = "Demo@1234"

# Pages whose list is expected to render as cards at 360px and as a table above.
LIST_PAGES = (
    "/admin/users",
    "/admin/approvals",
    "/admin/departments",
    "/admin/courses",
    "/admin/semesters",
    "/admin/classes",
    "/admin/classes/1",
    "/admin/question-sets",
    "/admin/evaluations",
    "/student/evaluations",
    "/student/classes",
    "/professor/classes",
    "/admin/decisions",
)

# Filled in by the live-server fixture once the demo answers exist: the class
# result page of professor 9001 that has enough answers to draw its charts.
PROFESSOR_RESULT_PATH = None
# The administrator report detail pages of the seeded data.
REPORT_PROFESSOR_PATH = None
REPORT_CLASS_PATH = None
REPORT_HIDDEN_CLASS_PATH = None
# Administrator decision-support pages of the seeded data.
DECISION_RULE_EDIT_PATH = None
DECISION_LOG_PATH = None


def list_pages():
    """Every list page, including the counted result page of professor 9001."""
    pages = list(LIST_PAGES) + ["/professor/results"]
    if PROFESSOR_RESULT_PATH:
        pages.append(PROFESSOR_RESULT_PATH)
    return tuple(pages)

MEASURE = """
() => {
  const doc = document.documentElement;
  const vw = doc.clientWidth;
  const describe = (el) => {
    const cls = typeof el.className === 'string' ? el.className.trim().split(/\\s+/).slice(0, 3).join('.') : '';
    return el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (cls ? '.' + cls : '');
  };
  const skipped = (el, style) => {
    if (style.display === 'inline') return true;      // an inline box cannot scroll
    if (style.position === 'fixed') return true;      // drawer, dialog, toasts
    if (el.closest('details:not([open])')) return true;  // UA hides closed menu rows
    if (el.classList.contains('skip-link') || el.classList.contains('visually-hidden')) return true;
    if (el.closest('.visually-hidden')) return true;
    return false;
  };
  const overflowing = [];
  const scrollers = [];
  const outside = [];
  for (const el of document.querySelectorAll('body, body *')) {
    if (!(el instanceof HTMLElement)) continue;
    const style = getComputedStyle(el);
    if (skipped(el, style)) continue;
    if (el.scrollWidth - el.clientWidth > 1) {
      const entry = `${describe(el)} ${el.scrollWidth}/${el.clientWidth}`;
      overflowing.push(entry);
      if (['auto', 'scroll', 'hidden'].includes(style.overflowX)) scrollers.push(entry);
    }
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) continue;
    if (rect.right <= vw + 1 && rect.left >= -1) continue;
    outside.push(`${describe(el)} ${Math.round(rect.left)}..${Math.round(rect.right)}`);
  }
  return {
    vw,
    scrollWidth: doc.scrollWidth,
    overflowing: overflowing.slice(0, 20),
    overflowingCount: overflowing.length,
    scrollers: scrollers.slice(0, 20),
    outside: outside.slice(0, 20),
  };
}
"""

ROW_STATE = """
() => {
  const table = document.querySelector('.table-wrap table');
  const row = table && table.tBodies.length ? table.tBodies[0].rows[0] : null;
  if (!table || !row) return null;
  const cell = row.querySelector('td[data-mobile="actions"]');
  const bar = cell ? cell.querySelector('.row-actions') : null;
  const link = row.querySelector('a.row-link');
  const shown = (el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  const title = row.querySelector('td[data-mobile="title"]');
  const buttons = cell ? Array.from(cell.querySelectorAll('.button, button, a')) : [];
  return {
    pattern: table.dataset.pattern || '',
    tableDisplay: getComputedStyle(table).display,
    theadDisplay: getComputedStyle(table.tHead).display,
    rowDisplay: getComputedStyle(row).display,
    rowCursor: getComputedStyle(row).cursor,
    titleLabel: title ? getComputedStyle(title, '::before').content : null,
    textCells: row.querySelectorAll(
      'td[data-mobile="title"], td[data-mobile="subtitle"], td[data-mobile="meta"]'
    ).length,
    rowLink: link ? link.getAttribute('href') : null,
    visibleActions: buttons.filter(shown).length,
    actionsOutsideBar: buttons.filter((el) => !bar || !bar.contains(el)).length,
    menus: row.querySelectorAll('[data-row-menu], details, [aria-haspopup]').length,
  };
}
"""

# Every badge on the page, with the room it needs for its label on one line.
BADGES = """
() => Array.from(document.querySelectorAll('.badge')).map((badge) => {
  const range = document.createRange();
  range.selectNodeContents(badge);
  const text = badge.textContent.trim();
  const box = badge.getBoundingClientRect();
  return {
    text,
    lines: range.getClientRects().length,
    textWidth: Math.ceil(range.getBoundingClientRect().width),
    width: box.width,
    height: box.height,
    visible: box.width > 0 && box.height > 0,
    scrollWidth: badge.scrollWidth,
    clientWidth: badge.clientWidth,
  };
})
"""

# The family every element resolves to, and whether the webfont draws Latin and
# Persian digits differently (the FD variant would draw the same glyphs).
FONT_STATE = """
() => {
  const family = getComputedStyle(document.body).fontFamily;
  const of = (selector) => {
    const el = document.querySelector(selector);
    return el ? getComputedStyle(el).fontFamily : null;
  };
  const draw = (text) => {
    const canvas = document.createElement('canvas');
    canvas.width = 90;
    canvas.height = 44;
    const context = canvas.getContext('2d');
    context.font = '32px ' + family;
    context.fillText(text, 4, 32);
    return canvas.toDataURL();
  };
  return {
    body: family,
    badge: of('.badge'),
    bdi: of('bdi'),
    ltr: of('[dir="ltr"]'),
    button: of('button'),
    input: of('input'),
    loaded: document.fonts.check('32px Vazirmatn'),
    latin: draw('1234'),
    persian: draw('\u06F1\u06F2\u06F3\u06F4'),
  };
}
"""


def _add_pending_registration():
    """One pending sign-up, so the approvals list has a row to lay out."""
    from werkzeug.security import generate_password_hash

    from app.models import Students, Users

    user = Users(
        username="50001",
        password_hash=generate_password_hash(DEMO_PASSWORD),
        role="STUDENT",
        status="PENDING",
    )
    db.session.add(user)
    db.session.flush()
    db.session.add(
        Students(
            user_id=user.id,
            student_number="50001",
            first_name="ندا",
            last_name="کاویانی",
        )
    )
    db.session.commit()


def _report_paths():
    """Admin report detail paths: one professor, one visible and one hidden class."""
    from app.models import ClassEvaluations, Professors
    from app.services import scoring

    professor = db.session.query(Professors).order_by(Professors.id.asc()).first()
    visible = hidden = None
    for evaluation in db.session.query(ClassEvaluations).order_by(ClassEvaluations.id.asc()):
        detail = scoring.class_result(evaluation)
        if detail["visible"] and visible is None:
            visible = f"/admin/reports/classes/{evaluation.id}"
        if not detail["visible"] and hidden is None:
            hidden = f"/admin/reports/classes/{evaluation.id}"
        if visible and hidden:
            break
    assert professor is not None
    return f"/admin/reports/professors/{professor.id}", visible, hidden


def _decision_paths():
    """One rule edit path and one recommendation detail path of the seed."""
    from app.models import DecisionRule, RecommendationLog

    rule = db.session.query(DecisionRule).order_by(DecisionRule.id.asc()).first()
    log = db.session.query(RecommendationLog).order_by(RecommendationLog.id.asc()).first()
    assert rule is not None and log is not None
    return (
        f"/admin/decisions/rules/{rule.id}/edit",
        f"/admin/decisions/{log.id}",
    )


def _professor_result_path():
    """``/professor/results/<id>`` of a closed 9001 class with enough answers."""
    from app.models import ClassEvaluations, ClassOfferings, Professors
    from app.services import scoring

    rows = (
        db.session.query(ClassEvaluations)
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .filter(Professors.personnel_code == "9001")
        .order_by(ClassEvaluations.id.asc())
        .all()
    )
    for evaluation in rows:
        if scoring.class_result(evaluation)["visible"]:
            return f"/professor/results/{evaluation.id}"
    raise AssertionError("seed-demo --with-answers left no visible class for 9001")


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """The real app on a throwaway file database, served on a free port."""
    global PROFESSOR_RESULT_PATH, REPORT_PROFESSOR_PATH, REPORT_CLASS_PATH, REPORT_HIDDEN_CLASS_PATH
    global DECISION_RULE_EDIT_PATH, DECISION_LOG_PATH
    database = tmp_path_factory.mktemp("layout") / "layout.sqlite"
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database}",
            "SECRET_KEY": "layout-tests",
            "WTF_CSRF_ENABLED": True,
        }
    )
    with app.app_context():
        # `init-db` creates the tables and the default administrator;
        # `seed-demo --with-answers` adds the professors, students, classes, the
        # demo evaluation and the answered classes the result pages draw.
        result = app.test_cli_runner().invoke(args=["init-db"])
        assert result.exit_code == 0, result.output
        result = app.test_cli_runner().invoke(args=["seed-demo", "--with-answers"])
        assert result.exit_code == 0, result.output
        _add_pending_registration()
        PROFESSOR_RESULT_PATH = _professor_result_path()
        (
            REPORT_PROFESSOR_PATH,
            REPORT_CLASS_PATH,
            REPORT_HIDDEN_CLASS_PATH,
        ) = _report_paths()
        DECISION_RULE_EDIT_PATH, DECISION_LOG_PATH = _decision_paths()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch(channel="chrome")
        except PlaywrightError:
            try:
                chromium = playwright.chromium.launch()
            except PlaywrightError as error:  # pragma: no cover - depends on the machine
                pytest.skip(f"no Chrome/Chromium available for layout checks: {error}")
        yield chromium
        chromium.close()



def role_pages():
    return {
        "admin": (
            "admin",
            "admin123",
            [
                "/admin",
                "/admin/users",
                "/admin/approvals",
                "/admin/departments",
                "/admin/courses",
                "/admin/semesters",
                "/admin/classes",
                "/admin/classes/1",
                "/admin/question-sets",
                "/admin/question-sets/1",
                "/admin/evaluations",
                "/admin/evaluations/1",
                "/admin/evaluations/new",
                "/admin/evaluations/bulk",
                "/admin/users/new",
                "/admin/classes/new",
                "/admin/question-sets/new",
                "/admin/reports",
                "/admin/reports/professors",
                "/admin/reports/classes",
            ]
            + [
                path
                for path in (
                    REPORT_PROFESSOR_PATH,
                    REPORT_CLASS_PATH,
                    REPORT_HIDDEN_CLASS_PATH,
                )
                if path
            ]
            + [
                path
                for path in (
                    "/admin/decisions/rules",
                    "/admin/decisions/rules/new",
                    DECISION_RULE_EDIT_PATH,
                    "/admin/decisions",
                    DECISION_LOG_PATH,
                )
                if path
            ],
        ),
        "professor": (
            "9001",
            DEMO_PASSWORD,
            ["/professor", "/professor/classes", "/professor/results"]
            + ([PROFESSOR_RESULT_PATH] if PROFESSOR_RESULT_PATH else []),
        ),
        "student": (
            "40008",
            DEMO_PASSWORD,
            ["/student", "/student/classes", "/student/evaluations", "/student/evaluations/1"],
        ),
    }


def sign_in(context, base_url, username, password):
    page = context.new_page()
    page.goto(f"{base_url}/login")
    page.fill("#code", username)
    page.fill("#password", password)
    page.locator("form button[type=submit]").first.click()
    page.wait_for_url(lambda url: "/login" not in url, timeout=15000)
    return page


@pytest.mark.parametrize("role", ["admin", "professor", "student"])
def test_no_page_scrolls_sideways_at_any_width(live_server, browser, role):
    """Every page, every seeded role, every width: no box may be wider than its slot.

    The whole sweep runs before it fails, so one run lists every offender
    (``tag#id.class scrollWidth/clientWidth``) instead of only the first one.
    """
    username, password, pages = role_pages()[role]
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = sign_in(context, live_server, username, password)
    report = []
    try:
        for path in pages:
            response = page.goto(f"{live_server}{path}")
            assert response.status == 200, (role, path, response.status)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_timeout(60)
                result = page.evaluate(MEASURE)
                where = f"{role} {path} @{width}px"
                if result["scrollWidth"] > result["vw"]:
                    report.append(
                        f"{where}: page scrolls sideways {result['scrollWidth']} > {result['vw']}"
                    )
                if result["overflowing"]:
                    report.append(f"{where}: wider than its box: {result['overflowing']}")
                if result["scrollers"]:
                    report.append(f"{where}: scrolls or clips sideways: {result['scrollers']}")
                if result["outside"]:
                    report.append(f"{where}: outside the viewport: {result['outside']}")
    finally:
        context.close()
    assert not report, "\n".join(report)


@pytest.mark.parametrize("role", ["admin", "professor", "student"])
def test_list_rows_become_minimal_rows_or_cards_on_a_phone(live_server, browser, role):
    """At 360px a list is a stack of minimal rows (list) or cards (card), never a grid of labels."""
    username, password, pages = role_pages()[role]
    context = browser.new_context(viewport={"width": 360, "height": 780}, device_scale_factor=2)
    page = sign_in(context, live_server, username, password)
    SHOTS.mkdir(parents=True, exist_ok=True)
    checked = 0
    try:
        for path in pages:
            if path not in list_pages():
                continue
            page.set_viewport_size({"width": 360, "height": 780})
            page.goto(f"{live_server}{path}")
            page.wait_for_timeout(120)
            state = page.evaluate(ROW_STATE)
            assert state, f"{role} {path}: no list rows rendered"
            assert state["pattern"] in {"list", "card"}, (
                f"{role} {path}: the table declares no mobile pattern ({state['pattern']!r})"
            )
            assert state["rowDisplay"] == "grid", f"{role} {path}: rows are not stacked at 360px"
            assert state["tableDisplay"] == "block", (
                f"{role} {path}: the table is still a table at 360px"
            )
            assert state["theadDisplay"] == "none", (
                f"{role} {path}: the column header row is still shown at 360px"
            )
            # The title carries no duplicated column label.
            assert state["titleLabel"] == "none", (
                f"{role} {path}: the title cell still prints a label"
            )
            # A row reads as title + subtitle + meta at most, never a label/value grid.
            assert state["textCells"] <= 3, (
                f"{role} {path}: {state['textCells']} text lines in one row at 360px"
            )
            # At most two visible actions, all inside the shared bar, and no
            # disclosure hiding a third one.
            assert state["visibleActions"] <= 2, (
                f"{role} {path}: {state['visibleActions']} row actions on one row"
            )
            assert state["actionsOutsideBar"] == 0, (
                f"{role} {path}: an action sits outside the shared .row-actions bar"
            )
            assert state["menus"] == 0, f"{role} {path}: a row still carries an overflow menu"
            # A linked row is a pointer target; a plain row is not.
            if state["rowLink"]:
                assert state["rowCursor"] == "pointer", f"{role} {path}: linked row is not clickable"
            else:
                assert state["rowCursor"] != "pointer", f"{role} {path}: unlinked row looks clickable"
            page.screenshot(
                path=str(SHOTS / f"{path.strip('/').replace('/', '-')}-360.png"),
                full_page=True,
            )
            checked += 1
    finally:
        context.close()
    assert checked, f"{role}: no list pages were checked"


@pytest.mark.parametrize("role", ["admin", "professor", "student"])
def test_lists_are_real_tables_again_on_a_desktop(live_server, browser, role):
    """From 1280px up every list is a real table with at most five visible columns."""
    username, password, pages = role_pages()[role]
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, username, password)
    SHOTS.mkdir(parents=True, exist_ok=True)
    try:
        for path in pages:
            if path not in list_pages():
                continue
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(f"{live_server}{path}")
            page.wait_for_timeout(120)
            state = page.evaluate(ROW_STATE)
            assert state, f"{role} {path}: no list rows rendered"
            assert state["rowDisplay"] == "table-row", (
                f"{role} {path}: rows are not table rows at 1280px"
            )
            assert state["tableDisplay"] == "table", f"{role} {path}: table layout lost at 1280px"
            assert state["titleLabel"] == "none", (
                f"{role} {path}: column headers are used instead of labels"
            )
            # The widest list on the page: a grouped page holds one table per
            # group, so the rule is checked per table, not summed.
            columns = page.evaluate(
                "() => Math.max(0, ...Array.from("
                "document.querySelectorAll('.table-wrap table')).map((table) =>"
                " Array.from(table.tHead ? table.tHead.rows[0].cells : [])"
                ".filter((cell) => cell.getBoundingClientRect().width > 0).length))"
            )
            assert 0 < columns <= 5, f"{role} {path}: {columns} visible columns at 1280px"
            page.screenshot(
                path=str(SHOTS / f"{path.strip('/').replace('/', '-')}-1280.png"),
                full_page=True,
            )
    finally:
        context.close()


def test_clicking_a_row_opens_its_target_and_an_action_does_not(live_server, browser):
    """A click anywhere on a linked row navigates; a click on its action button
    opens the confirmation dialog and stays on the list."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        for width in (1280, 360):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(f"{live_server}/admin/users")
            page.wait_for_timeout(120)
            row = page.locator(".table-wrap tbody tr:has(a.row-link)").first
            href = row.locator("a.row-link").first.get_attribute("href")
            assert href, "the first user row has no link"
            # The middle of the row: a cell that holds no button at all.
            meta = row.locator('td[data-mobile="meta"]').bounding_box()
            page.mouse.click(meta["x"] + meta["width"] / 2, meta["y"] + meta["height"] / 2)
            page.wait_for_url(lambda url: url.endswith(href), timeout=10000)

            page.goto(f"{live_server}/admin/users")
            page.wait_for_timeout(120)
            row = page.locator(".table-wrap tbody tr:has(.row-actions .row-action)").first
            before = page.url
            row.locator(".row-actions .row-action").first.click()
            page.wait_for_timeout(200)
            dialog = page.locator("[data-confirm-dialog]")
            assert dialog.evaluate("el => el.open"), (
                f"@{width}px: the row action did not open the confirmation dialog"
            )
            assert page.url == before, f"@{width}px: the row action navigated away"
            page.locator("[data-confirm-cancel]").click()
            page.wait_for_timeout(120)
    finally:
        context.close()


def test_the_keyboard_focus_ring_surrounds_the_whole_row(live_server, browser):
    """Tab reaches the row link, the ring is drawn around the row (not the title),
    and Enter opens the same page a click would."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        for width in (1280, 360):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(f"{live_server}/admin/users")
            page.wait_for_timeout(120)
            focused = None
            for _ in range(120):
                page.keyboard.press("Tab")
                focused = page.evaluate(
                    """() => {
                      const el = document.activeElement;
                      if (!el || !el.classList.contains('row-link')) return null;
                      const row = el.closest('tr');
                      const style = getComputedStyle(row);
                      return {
                        outline: style.outlineStyle,
                        width: style.outlineWidth,
                        href: el.getAttribute('href'),
                      };
                    }"""
                )
                if focused:
                    break
            assert focused, f"@{width}px: Tab never reached a row link"
            assert focused["outline"] == "solid", f"@{width}px: the row has no focus ring"
            assert focused["width"] == "2px", f"@{width}px: the ring is {focused['width']}"
            page.keyboard.press("Enter")
            page.wait_for_url(lambda url: url.endswith(focused["href"]), timeout=10000)
    finally:
        context.close()


BADGE_PAGES = {
    "admin": (
        "admin",
        "admin123",
        [
            "/admin/users",
            "/admin/approvals",
            "/admin/departments",
            "/admin/courses",
            "/admin/semesters",
            "/admin/classes",
            "/admin/classes/1",
            "/admin/question-sets",
            "/admin/evaluations",
        ],
    ),
    "student": ("40001", DEMO_PASSWORD, ["/student/evaluations", "/student/classes"]),
}


@pytest.mark.parametrize("role", ["admin", "student"])
def test_badges_never_wrap_at_any_width(live_server, browser, role):
    """Every status badge keeps its label on one line, at every width."""
    username, password, pages = BADGE_PAGES[role]
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = sign_in(context, live_server, username, password)
    report = []
    try:
        for path in pages:
            page.goto(f"{live_server}{path}")
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_timeout(60)
                badges = page.evaluate(BADGES)
                assert badges, f"{path} @{width}px: no badges rendered"
                for badge in badges:
                    if not badge["visible"]:
                        # The closed drawer holds a copy of the menu; it has no
                        # box to measure and cannot wrap.
                        continue
                    where = f"{path} @{width}px «{badge['text']}»"
                    if badge["lines"] != 1:
                        report.append(f"{where}: {badge['lines']} lines")
                    if badge["scrollWidth"] > badge["clientWidth"] + 1:
                        report.append(
                            f"{where}: clipped {badge['scrollWidth']}/{badge['clientWidth']}"
                        )
                    if badge["width"] < badge["textWidth"]:
                        report.append(f"{where}: pill {badge['width']} < text {badge['textWidth']}")
    finally:
        context.close()
    assert not report, "\n".join(report)


def test_one_font_family_everywhere_and_latin_digits(live_server, browser):
    """Every element resolves to the same family, and the webfont draws Latin and
    Persian digits differently — an FD font would draw the same glyphs."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        page.goto(f"{live_server}/admin/evaluations")
        page.evaluate("() => document.fonts.ready")
        page.wait_for_timeout(250)
        state = page.evaluate(FONT_STATE)
        assert state["loaded"], "the Vazirmatn webfont did not load"
        for key in ("badge", "bdi", "ltr", "button", "input"):
            if state[key] is not None:
                assert state[key] == state["body"], (key, state[key], state["body"])
        assert state["latin"] != state["persian"], (
            "Latin and Persian digits render identically: the font maps both to Persian glyphs"
        )
    finally:
        context.close()

# Pages whose seed data carries a highlighted record, and the container that
# must wear the colour: active semester row, accented stat tile, a pending
# approval row and the dimmed rows of an inactive record.
HIGHLIGHT_TARGETS = (
    ("/admin", ".stat-tile-accent"),
    ("/admin/semesters", "tr.is-active-row"),
    ("/admin/semesters", "tr.is-inactive-row"),
    ("/admin/departments", "tr.is-inactive-row"),
    ("/admin/courses", "tr.is-inactive-row"),
    ("/admin/classes", "tr.is-inactive-row"),
    ("/admin/users", "tr.is-inactive-row"),
    ("/admin/approvals", "tr.is-pending-row"),
)


def _rgb(value):
    """Parse a computed ``rgb(...)``/``rgba(...)`` colour into three channels."""
    body = value[value.find("(") + 1 : value.rfind(")")]
    return tuple(int(float(part)) for part in body.split(",")[:3])


def _hex_rgb(value):
    text = value.strip().lstrip("#")
    return tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))


def decode_png(data):
    """Decode an 8-bit PNG screenshot into ``(width, height, channels, rows)``.

    A handful of standard-library lines keep the browser suite free of an image
    dependency while still checking real pixels instead of CSS declarations.
    """
    import struct
    import zlib

    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG screenshot"
    offset = 8
    chunks = bytearray()
    while offset < len(data):
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        body = data[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(
                ">IIBBBBB", body
            )
            assert depth == 8 and interlace == 0, (depth, interlace)
            channels = {0: 1, 2: 3, 4: 2, 6: 4}[colour]
        elif kind == b"IDAT":
            chunks += body
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(chunks))
    stride = width * channels
    rows = []
    previous = bytearray(stride)
    offset = 0
    for _ in range(height):
        predictor = raw[offset]
        offset += 1
        line = bytearray(raw[offset : offset + stride])
        offset += stride
        if predictor == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif predictor == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif predictor == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif predictor == 4:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                up = previous[i]
                corner = previous[i - channels] if i >= channels else 0
                estimate = left + up - corner
                distance = (
                    abs(estimate - left),
                    abs(estimate - up),
                    abs(estimate - corner),
                )
                if distance[0] <= distance[1] and distance[0] <= distance[2]:
                    line[i] = (line[i] + left) & 0xFF
                elif distance[1] <= distance[2]:
                    line[i] = (line[i] + up) & 0xFF
                else:
                    line[i] = (line[i] + corner) & 0xFF
        rows.append(line)
        previous = line
    return width, height, channels, rows


HIGHLIGHT_PROBE = r"""
(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  const rect = el.getBoundingClientRect();
  const style = getComputedStyle(el);
  const describe = (node) => {
    const cls = typeof node.className === 'string'
      ? node.className.trim().split(/\s+/).slice(0, 3).join('.')
      : '';
    return node.tagName.toLowerCase() + (cls ? '.' + cls : '');
  };
  const hidden = (node) => !node || node.closest('.visually-hidden');
  const painted = [];
  const addBox = (r, pad) => painted.push({
    l: r.left - pad, t: r.top - pad, r: r.right + pad, b: r.bottom + pad,
  });
  // 1. Every glyph the container draws itself (text runs of its own nodes).
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (!node.textContent.trim() || hidden(node.parentElement)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const r of range.getClientRects()) {
      if (r.width > 0 && r.height > 0) addBox(r, 1);
    }
  }
  // 2. Widgets (badge, button, icon, checkbox) and generated text (::before).
  for (const child of el.querySelectorAll('*')) {
    if (hidden(child)) continue;
    const box = child.getBoundingClientRect();
    if (box.width === 0 && box.height === 0) continue;
    const before = getComputedStyle(child, '::before').content;
    const after = getComputedStyle(child, '::after').content;
    const widget = child.matches(
      '.badge, .button, button, svg, img, input, select, textarea, .row-actions, .row-link'
    );
    const generated = (before && before !== 'none') || (after && after !== 'none');
    if (widget || generated) addBox(box, 1);
  }
  // 3. Hairlines drawn by a cell border.
  for (const cell of el.querySelectorAll('td, th')) {
    const cellStyle = getComputedStyle(cell);
    const r = cell.getBoundingClientRect();
    const top = parseFloat(cellStyle.borderTopWidth) || 0;
    const bottom = parseFloat(cellStyle.borderBottomWidth) || 0;
    if (top) addBox({ left: r.left, right: r.right, top: r.top, bottom: r.top + top }, 1);
    if (bottom) addBox({ left: r.left, right: r.right, top: r.bottom - bottom, bottom: r.bottom }, 1);
  }
  const paintedAt = (x, y) => painted.some((b) => x >= b.l && x <= b.r && y >= b.t && y <= b.b);
  const inner = { l: rect.left + 4, t: rect.top + 4, r: rect.right - 4, b: rect.bottom - 4 };
  const points = new Map();
  const offer = (x, y, kind) => {
    const key = Math.round(x) + ':' + Math.round(y);
    const existing = points.get(key);
    if (existing) {
      // A grid sample that later turns out to sit in a gap or beside the badge
      // keeps its pixel and gains the more specific name.
      if (existing.kind === 'grid' && kind !== 'grid') existing.kind = kind;
      return;
    }
    if (x < inner.l || x > inner.r || y < inner.t || y > inner.b) return;
    if (paintedAt(x, y)) return;
    points.set(key, { x: Math.round(x), y: Math.round(y), kind });
  };
  for (let y = inner.t; y <= inner.b; y += 3) {
    for (let x = inner.l; x <= inner.r; x += 3) offer(x, y, 'grid');
  }
  // The gaps between the stacked blocks of one card (title, facts, footer).
  const blocks = Array.from(el.children)
    .map((child) => child.getBoundingClientRect())
    .filter((box) => box.height > 0)
    .sort((a, b) => a.top - b.top);
  for (let i = 0; i + 1 < blocks.length; i += 1) {
    const top = blocks[i].bottom;
    const bottom = blocks[i + 1].top;
    if (bottom - top < 1) continue;
    const y = (top + bottom) / 2;
    for (const share of [0.25, 0.5, 0.75]) offer(rect.left + rect.width * share, y, 'gap');
  }
  // The patch behind and beside the status badge.
  for (const badge of Array.from(el.querySelectorAll('.badge'))) {
    const box = badge.getBoundingClientRect();
    const midY = (box.top + box.bottom) / 2;
    const midX = (box.left + box.right) / 2;
    offer(box.left - 3, midY, 'badge');
    offer(box.right + 3, midY, 'badge');
    offer(midX, box.top - 3, 'badge');
    offer(midX, box.bottom + 3, 'badge');
  }
  const candidates = Array.from(points.values());
  const picked = [];
  const add = (list, limit) => {
    let added = 0;
    for (const point of list) {
      if (added >= limit || picked.length >= 22 || picked.includes(point)) continue;
      picked.push(point);
      added += 1;
    }
  };
  add(candidates.filter((point) => point.kind === 'gap'), 6);
  add(candidates.filter((point) => point.kind === 'badge'), 4);
  const grid = candidates.filter((point) => point.kind === 'grid');
  const step = Math.max(1, Math.floor(grid.length / 12));
  for (let i = 0; i < grid.length && picked.length < 22; i += step) picked.push(grid[i]);
  // Nothing inside the container may repaint the state tint cell by cell.
  const offenders = [];
  for (const child of el.querySelectorAll('*')) {
    if (child.matches('.badge, .button, button, .row-link')) continue;
    const background = getComputedStyle(child).backgroundColor;
    if (background !== 'rgba(0, 0, 0, 0)' && background !== 'transparent') {
      offenders.push(describe(child) + ' ' + background);
    }
  }
  return {
    description: describe(el),
    background: style.backgroundColor,
    rowHover: getComputedStyle(document.documentElement).getPropertyValue('--color-row-hover').trim(),
    badges: el.querySelectorAll('.badge').length,
    rect: { x: rect.left, y: rect.top, width: rect.width, height: rect.height },
    points: picked.map((point) => ({
      x: point.x, y: point.y, kind: point.kind,
      relX: point.x - rect.left, relY: point.y - rect.top,
    })),
    offenders,
  };
}
"""



@pytest.mark.parametrize("state", ["default", "hover"])
def test_row_state_colour_paints_one_container(live_server, browser, state):
    """A highlighted row/tile is one flush tint at every width, in both states.

    Two halves: no descendant (badge, button and row link aside) may compute a
    background of its own, and sampled pixels of the element screenshot — over
    the whole container, the gaps between its blocks and the patch behind the
    badge — must all equal the container colour.
    """
    context = browser.new_context(
        viewport={"width": 1280, "height": 900}, device_scale_factor=1
    )
    page = sign_in(context, live_server, "admin", "admin123")
    report = []
    checked = 0
    tinted = 0
    try:
        for path, selector in HIGHLIGHT_TARGETS:
            for width in (360, 1280):
                where = f"{path} «{selector}» @{width}px ({state})"
                page.set_viewport_size({"width": width, "height": 900})
                page.goto(f"{live_server}{path}")
                page.wait_for_timeout(120)
                page.evaluate(
                    "(selector) => document.querySelector(selector)"
                    ".scrollIntoView({block: 'center'})",
                    selector,
                )
                page.wait_for_timeout(80)
                probe = page.evaluate(HIGHLIGHT_PROBE, selector)
                if probe is None:
                    report.append(f"{where}: no highlighted element on the page")
                    continue
                checked += 1
                if probe["offenders"]:
                    report.append(
                        f"{where}: inner blocks paint their own background: "
                        f"{probe['offenders']}"
                    )
                if state == "hover":
                    page.mouse.move(
                        probe["rect"]["x"] + probe["rect"]["width"] / 2,
                        probe["rect"]["y"] + probe["rect"]["height"] / 2,
                    )
                    page.wait_for_timeout(200)
                    hovered = page.evaluate(
                        """(selector) => {
                          const style = getComputedStyle(document.querySelector(selector));
                          return { image: style.backgroundImage, colour: style.backgroundColor };
                        }""",
                        selector,
                    )
                    expected = (
                        _hex_rgb(probe["rowHover"])
                        if hovered["image"] != "none"
                        else _rgb(hovered["colour"])
                    )
                    if hovered["image"] != "none":
                        tinted += 1
                else:
                    expected = _rgb(probe["background"])
                kinds = {point["kind"] for point in probe["points"]}
                if len(probe["points"]) < 12:
                    report.append(
                        f"{where}: only {len(probe['points'])} sample points "
                        f"({sorted(kinds)})"
                    )
                if width == 360 and probe["description"].startswith("tr"):
                    if "gap" not in kinds:
                        report.append(f"{where}: no sample in the gaps between blocks")
                    if probe["badges"] and "badge" not in kinds:
                        report.append(f"{where}: no sample beside the badge")
                shot = page.screenshot(
                    clip={
                        "x": probe["rect"]["x"],
                        "y": probe["rect"]["y"],
                        "width": probe["rect"]["width"],
                        "height": probe["rect"]["height"],
                    }
                )
                image_width, image_height, channels, rows = decode_png(shot)
                for point in probe["points"]:
                    x = int(
                        round(point["relX"] * image_width / probe["rect"]["width"])
                    )
                    y = int(
                        round(point["relY"] * image_height / probe["rect"]["height"])
                    )
                    x = min(max(x, 0), image_width - 1)
                    y = min(max(y, 0), image_height - 1)
                    start = x * channels
                    pixel = tuple(rows[y][start : start + 3])
                    if any(abs(a - b) > 2 for a, b in zip(pixel, expected)):
                        report.append(
                            f"{where}: {point['kind']} pixel ({x},{y}) is {pixel}, "
                            f"expected {expected}"
                        )
    finally:
        context.close()
    assert checked >= len(HIGHLIGHT_TARGETS), "no highlighted element was checked"
    if state == "hover":
        assert tinted, "the pointer never produced a hover tint to check"
    assert not report, "\n".join(report)



# ---------------------------------------------------------------------------
# Professor result pages: the charts really draw and a row opens its class
# ---------------------------------------------------------------------------

CANVAS_STATE = """
() => Array.from(document.querySelectorAll('canvas[data-chart]')).map((canvas) => {
  const chart = window.Chart && window.Chart.getChart(canvas);
  const box = canvas.getBoundingClientRect();
  const context = canvas.getContext('2d');
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
  let painted = 0;
  for (let index = 3; index < pixels.length; index += 4) {
    if (pixels[index] > 0) painted += 1;
  }
  const total = canvas.width * canvas.height || 1;
  return {
    type: canvas.dataset.chart,
    hasChart: Boolean(chart),
    rendered: canvas.dataset.chartRendered || '',
    width: Math.round(box.width),
    height: Math.round(box.height),
    paintedShare: Number((painted / total).toFixed(3)),
    font: chart ? String(chart.options.font.family) : '',
    label: canvas.getAttribute('aria-label') || '',
  };
})
"""


def test_result_charts_draw_their_data_and_a_row_opens_the_class_page(
    live_server, browser
):
    """Both charts paint pixels with the UI font, and the trend chart appears
    on the list; a click anywhere on a class row opens its result page."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "9001", DEMO_PASSWORD)
    try:
        page.goto(f"{live_server}{PROFESSOR_RESULT_PATH}")
        page.wait_for_timeout(900)
        charts = page.evaluate(CANVAS_STATE)
        assert {chart["type"] for chart in charts} == {"doughnut", "questions"}, charts
        for chart in charts:
            assert chart["hasChart"], f"{chart['type']}: no Chart.js instance"
            assert chart["rendered"] == "true", chart
            # A blank canvas paints no pixel at all; a drawn chart paints plenty.
            assert chart["paintedShare"] > 0.02, chart
            assert chart["font"].startswith("Vazirmatn"), chart
            assert chart["label"], f"{chart['type']}: no aria-label"
            assert 180 <= chart["height"] <= 340, chart
            assert chart["width"] >= 280, chart

        page.goto(f"{live_server}/professor/results?semester=all")
        page.wait_for_timeout(900)
        trend = page.evaluate(CANVAS_STATE)
        assert [chart["type"] for chart in trend] == ["trend"], trend
        assert trend[0]["hasChart"] and trend[0]["paintedShare"] > 0.02, trend[0]

        # The live list re-renders the fragment (and its trend chart) in place.
        page.select_option("#semester", "all")
        page.fill("#q", "COMP101")
        page.wait_for_timeout(900)
        trend = page.evaluate(CANVAS_STATE)
        assert [chart["type"] for chart in trend] == ["trend"], trend
        assert trend[0]["hasChart"] and trend[0]["paintedShare"] > 0.02, trend[0]

        # Clicking the middle of a class row opens that class's result page.
        page.goto(f"{live_server}/professor/results?semester=all")
        page.wait_for_timeout(300)
        row = page.locator(".table-wrap tbody tr:has(a.row-link)").first
        href = row.locator("a.row-link").first.get_attribute("href")
        assert href and "/professor/results/" in href
        row.scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        meta = row.locator('td[data-mobile="meta"]').bounding_box()
        page.mouse.click(
            meta["x"] + meta["width"] / 2, meta["y"] + meta["height"] / 2
        )
        page.wait_for_url(lambda url: url.endswith(href), timeout=10000)
        assert "/professor/results/" in page.url

        # The same page on a phone: no page and no inner box scrolls sideways.
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_timeout(120)
            result = page.evaluate(MEASURE)
            assert not result["overflowing"], (width, result["overflowing"])
            assert not result["scrollers"], (width, result["scrollers"])
            assert result["scrollWidth"] <= result["vw"], width
    finally:
        context.close()



# ---------------------------------------------------------------------------
# Administrator report pages: charts, row links, uniform rows and print view
# ---------------------------------------------------------------------------


def _report_paths_available():
    return [
        path
        for path in (
            "/admin/reports",
            "/admin/reports/professors",
            "/admin/reports/classes",
            REPORT_PROFESSOR_PATH,
            REPORT_CLASS_PATH,
            REPORT_HIDDEN_CLASS_PATH,
        )
        if path
    ]


def test_report_charts_draw_on_overview_and_professors(live_server, browser):
    """The admin overview and ranking charts paint real pixels with the UI font."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        page.goto(f"{live_server}/admin/reports")
        page.wait_for_timeout(900)
        charts = page.evaluate(CANVAS_STATE)
        assert {chart["type"] for chart in charts} == {
            "doughnut",
            "departments",
            "weakest",
        }, charts
        for chart in charts:
            assert chart["hasChart"], f"{chart['type']}: no Chart.js instance"
            assert chart["rendered"] == "true", chart
            assert chart["paintedShare"] > 0.02, chart
            assert chart["font"].startswith("Vazirmatn"), chart
            assert chart["label"], f"{chart['type']}: no aria-label"
            assert 180 <= chart["height"] <= 340, chart
            assert chart["width"] >= 280, chart

        page.goto(f"{live_server}/admin/reports/professors")
        page.wait_for_timeout(900)
        ranking = page.evaluate(CANVAS_STATE)
        assert [chart["type"] for chart in ranking] == ["ranking"], ranking
        chart = ranking[0]
        assert chart["hasChart"] and chart["rendered"] == "true", chart
        assert chart["paintedShare"] > 0.02, chart
        assert chart["font"].startswith("Vazirmatn"), chart
        assert chart["label"], "ranking: no aria-label"
        assert 180 <= chart["height"] <= 340, chart
    finally:
        context.close()


def test_report_rows_open_their_detail_and_hover_paints_one_container(
    live_server, browser
):
    """A click on a report row opens its detail page; the row is one container."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        for path, prefix in (
            ("/admin/reports/professors", "/admin/reports/professors/"),
            ("/admin/reports/classes", "/admin/reports/classes/"),
        ):
            page.goto(f"{live_server}{path}")
            page.wait_for_timeout(200)
            row = page.locator(".table-wrap tbody tr:has(a.row-link)").first
            href = row.locator("a.row-link").first.get_attribute("href")
            assert href and href.startswith(prefix), (path, href)
            row.scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            meta = row.locator('td[data-mobile="subtitle"], td[data-mobile="meta"]').first.bounding_box()
            page.mouse.click(meta["x"] + meta["width"] / 2, meta["y"] + meta["height"] / 2)
            page.wait_for_url(lambda url: url.endswith(href), timeout=10000)
            assert prefix in page.url

        # Uniformity at 360px and 1280px: cells stay transparent, the row itself
        # carries the hover tint (background-image) in both default and hover.
        probe = """() => {
          const row = document.querySelector('.table-wrap tbody tr:has(a.row-link)');
          if (!row) return null;
          const cells = Array.from(row.querySelectorAll('td'));
          const offenders = Array.from(row.querySelectorAll('*'))
            .filter((el) => !el.matches('.badge, .button, button, .row-link'))
            .map((el) => getComputedStyle(el).backgroundColor)
            .filter((c) => c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent');
          return {
            image: getComputedStyle(row).backgroundImage,
            cells: cells.map((td) => getComputedStyle(td).backgroundColor),
            offenders,
          };
        }"""
        for path in ("/admin/reports/professors", "/admin/reports/classes"):
            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                page.goto(f"{live_server}{path}")
                page.wait_for_timeout(150)
                default = page.evaluate(probe)
                assert default, (path, width)
                assert default["image"] == "none", (path, width, default)
                assert all(c in ("rgba(0, 0, 0, 0)", "transparent") for c in default["cells"])
                assert default["offenders"] == [], (path, width, default)
                row = page.locator(".table-wrap tbody tr:has(a.row-link)").first
                row.scroll_into_view_if_needed()
                page.wait_for_timeout(120)
                box = row.bounding_box()
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.wait_for_timeout(220)
                hovered = page.evaluate(probe)
                assert hovered["image"] != "none", (path, width, hovered)
                assert all(
                    c in ("rgba(0, 0, 0, 0)", "transparent") for c in hovered["cells"]
                )
                assert hovered["offenders"] == [], (path, width, hovered)
    finally:
        context.close()


def test_report_print_view_hides_chrome_and_keeps_charts(live_server, browser):
    """Print emulation hides the sidebar, top bar and buttons; charts stay."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    probe = """() => {
      const display = (selector) => {
        const el = document.querySelector(selector);
        return el ? getComputedStyle(el).display : 'missing';
      };
      const visibleButtons = Array.from(
        document.querySelectorAll('button, a.button')
      ).filter((el) => {
        const s = getComputedStyle(el);
        const box = el.getBoundingClientRect();
        return s.display !== 'none' && s.visibility !== 'hidden' && box.width > 0 && box.height > 0;
      }).length;
      const canvases = Array.from(document.querySelectorAll('canvas[data-chart]')).map((c) => {
        const s = getComputedStyle(c);
        const box = c.getBoundingClientRect();
        return { display: s.display, width: Math.round(box.width), height: Math.round(box.height) };
      });
      return {
        sidebar: display('.sidebar'),
        appBar: display('.app-bar'),
        filters: display('.filters'),
        actions: display('.page-header-actions'),
        printFilters: display('.print-filters'),
        visibleButtons,
        canvases,
      };
    }"""
    try:
        for path in _report_paths_available():
            page.goto(f"{live_server}{path}")
            page.wait_for_timeout(700)
            page.emulate_media(media="print")
            page.wait_for_timeout(120)
            state = page.evaluate(probe)
            where = f"{path} (print)"
            if state["sidebar"] != "missing":
                assert state["sidebar"] == "none", (where, state["sidebar"])
            assert state["appBar"] == "none", (where, state["appBar"])
            if state["filters"] != "missing":
                assert state["filters"] == "none", (where, state["filters"])
            if state["actions"] != "missing":
                assert state["actions"] == "none", (where, state["actions"])
            assert state["printFilters"] == "block", (where, state["printFilters"])
            assert state["visibleButtons"] == 0, (where, state["visibleButtons"])
            for canvas in state["canvases"]:
                assert canvas["display"] != "none", (where, canvas)
                assert canvas["width"] > 100 and canvas["height"] > 100, (where, canvas)
            if path in ("/admin/reports", "/admin/reports/professors", REPORT_CLASS_PATH):
                assert state["canvases"], where
            page.emulate_media(media="screen")
    finally:
        context.close()


# ---------------------------------------------------------------------------
# Decision-support pages: overflow, live filters, simulation, run and rows
# ---------------------------------------------------------------------------


def decision_pages():
    pages = [
        "/admin/decisions/rules",
        "/admin/decisions/rules/new",
        "/admin/decisions",
    ]
    for path in (DECISION_RULE_EDIT_PATH, DECISION_LOG_PATH):
        if path:
            pages.append(path)
    return tuple(pages)


def test_decision_pages_never_scroll_sideways_or_clip_at_any_width(live_server, browser):
    """Rules list, rule form, decisions list and detail at every width."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    report = []
    try:
        for path in decision_pages():
            response = page.goto(f"{live_server}{path}")
            assert response.status == 200, (path, response.status)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_timeout(80)
                result = page.evaluate(MEASURE)
                where = f"{path} @{width}px"
                if result["scrollWidth"] > result["vw"]:
                    report.append(
                        f"{where}: page scrolls sideways {result['scrollWidth']} > {result['vw']}"
                    )
                if result["overflowing"]:
                    report.append(f"{where}: wider than its box: {result['overflowing']}")
                if result["scrollers"]:
                    report.append(f"{where}: scrolls or clips sideways: {result['scrollers']}")
                if result["outside"]:
                    report.append(f"{where}: outside the viewport: {result['outside']}")
    finally:
        context.close()
    assert not report, "\n".join(report)


def test_decision_live_filters_apply_without_a_submit_button(live_server, browser):
    """Search, selects and the segmented subject filter update in place."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    rows = page.locator(".table-wrap tbody tr")
    try:
        page.goto(f"{live_server}/admin/decisions")
        page.wait_for_timeout(250)
        assert page.locator("#decision-filter-form button, #decision-filter-form input[type=submit]").count() == 0
        assert rows.count() == 7

        page.fill("#q", "کریمی")
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 2 "
            "&& new URL(location.href).searchParams.get('q') === 'کریمی'",
            timeout=6000,
        )
        assert rows.count() == 2

        page.fill("#q", "")
        page.select_option("#level", "EXCELLENT")
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 3 "
            "&& new URL(location.href).searchParams.get('level') === 'EXCELLENT'",
            timeout=6000,
        )
        page.select_option("#level", "")
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 7",
            timeout=6000,
        )

        page.locator('.segmented label:has-text("اساتید")').click()
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 3 "
            "&& new URL(location.href).searchParams.get('subject_type') === 'PROFESSOR'",
            timeout=6000,
        )
        assert "3 پیشنهاد پیدا شد." in page.locator("[data-result-count]").inner_text()

        page.locator("[data-live-clear]").click()
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 7",
            timeout=6000,
        )

        page.goto(f"{live_server}/admin/decisions/rules")
        page.wait_for_timeout(250)
        assert page.locator("form.filters button, form.filters input[type=submit]").count() == 0
        assert rows.count() == 10
        page.select_option("#scope", "CLASS")
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 4 "
            "&& new URL(location.href).searchParams.get('scope') === 'CLASS'",
            timeout=6000,
        )
        page.fill("#q", "برجسته")
        page.wait_for_function(
            "() => document.querySelectorAll('.table-wrap tbody tr').length === 1 "
            "&& new URL(location.href).searchParams.get('q') === 'برجسته'",
            timeout=6000,
        )
    finally:
        context.close()


def test_rule_simulation_updates_while_typing_and_scope_repopulates_metrics(
    live_server, browser
):
    """Changing the scope repopulates the metrics; typing refreshes the preview."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        page.goto(f"{live_server}/admin/decisions/rules/new")
        page.wait_for_timeout(250)
        metric_values = page.locator("#metric option").evaluate_all(
            "options => options.map(option => option.value)"
        )
        assert "weighted_average" in metric_values
        assert "average" not in metric_values
        assert page.locator("[data-simulation]").count() == 1

        page.select_option("#scope", "CLASS")
        page.wait_for_timeout(100)
        metric_values = page.locator("#metric option").evaluate_all(
            "options => options.map(option => option.value)"
        )
        assert metric_values == [
            "average",
            "participation_rate",
            "response_count",
            "lowest_question_average",
        ]
        assert page.locator("#metric").input_value() == "average"

        page.select_option("#operator", "LT")
        page.fill("#threshold_min", "2.5")
        page.wait_for_function(
            "() => document.querySelector('[data-simulation-count]')?.textContent.trim() === '1'",
            timeout=6000,
        )
        simulation_text = " ".join(
            page.locator("[data-simulation-result]").inner_text().split()
        )
        assert "آمار و احتمال · گروه 01 · حسین محمدی — 2.2" in simulation_text

        # Typing another threshold updates the preview with no button and no submit.
        page.fill("#threshold_min", "2")
        page.wait_for_function(
            "() => document.querySelector('[data-simulation-count]')?.textContent.trim() === '0'",
            timeout=6000,
        )
        assert "هیچ موردی با این قانون مطابقت ندارد." in page.locator(
            "[data-simulation-result]"
        ).inner_text()
        assert page.locator("[data-simulation-result] button").count() == 0

        page.fill("#threshold_min", "2.5")
        page.wait_for_function(
            "() => document.querySelector('[data-simulation-count]')?.textContent.trim() === '1'",
            timeout=6000,
        )
    finally:
        context.close()


def test_decision_lists_keep_uniform_rows_in_default_and_hover(live_server, browser):
    """Default and hover states paint only the row, never its cells."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    probe = """() => {
      const row = document.querySelector('.table-wrap tbody tr:has(a.row-link)');
      if (!row) return null;
      const cells = Array.from(row.querySelectorAll('td'));
      const offenders = Array.from(row.querySelectorAll('*'))
        .filter((el) => !el.matches('.badge, .button, button, .row-link'))
        .map((el) => getComputedStyle(el).backgroundColor)
        .filter((c) => c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent');
      return {
        image: getComputedStyle(row).backgroundImage,
        cells: cells.map((td) => getComputedStyle(td).backgroundColor),
        offenders,
      };
    }"""
    try:
        for path in ("/admin/decisions", "/admin/decisions/rules"):
            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                page.goto(f"{live_server}{path}")
                page.wait_for_timeout(180)
                default = page.evaluate(probe)
                assert default, (path, width)
                assert default["image"] == "none", (path, width, default)
                assert all(c in ("rgba(0, 0, 0, 0)", "transparent") for c in default["cells"])
                assert default["offenders"] == [], (path, width, default)
                row = page.locator(".table-wrap tbody tr:has(a.row-link)").first
                row.scroll_into_view_if_needed()
                page.wait_for_timeout(120)
                box = row.bounding_box()
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.wait_for_timeout(220)
                hovered = page.evaluate(probe)
                assert hovered["image"] != "none", (path, width, hovered)
                assert all(
                    c in ("rgba(0, 0, 0, 0)", "transparent") for c in hovered["cells"]
                )
                assert hovered["offenders"] == [], (path, width, hovered)
    finally:
        context.close()


def test_run_button_confirms_creates_a_run_and_updates_the_list(live_server, browser):
    """The header button opens the shared dialog, then a new run becomes selected."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, "admin", "admin123")
    try:
        page.goto(f"{live_server}/admin/decisions")
        page.wait_for_timeout(250)
        run_select = page.locator("[data-run-select]")
        before_count = run_select.locator("option").count()
        before_selected = run_select.input_value()
        before_url = page.url

        page.locator("[data-run-button]").click()
        dialog = page.locator("[data-confirm-dialog]")
        assert dialog.evaluate("el => el.open"), "the run button did not open the confirmation dialog"
        assert (
            page.locator("[data-confirm-message]").inner_text().strip()
            == "یک اجرای جدید با داده‌های فعلی ثبت می‌شود؛ اجراهای قبلی تغییر نمی‌کنند"
        )
        assert page.url == before_url
        page.locator("[data-confirm-ok]").click()
        page.wait_for_url(lambda url: url != before_url and "/admin/decisions" in url, timeout=10000)
        page.wait_for_timeout(350)

        assert run_select.locator("option").count() == before_count + 1
        after_selected = run_select.input_value()
        assert after_selected != before_selected
        assert page.locator(".table-wrap tbody tr").count() == 7
        assert "اجرای تحلیل ثبت شد" in page.locator("body").inner_text()
    finally:
        context.close()
