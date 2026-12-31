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
)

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
  const cell = row.querySelector('td[data-mobile="actions"]') || row.querySelector('td[data-col="actions"]');
  const menu = cell ? cell.querySelector('details[data-row-menu]') : null;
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
    titleLabel: title ? getComputedStyle(title, '::before').content : null,
    textCells: row.querySelectorAll(
      'td[data-mobile="title"], td[data-mobile="subtitle"], td[data-mobile="meta"]'
    ).length,
    visibleActions: buttons.filter((el) => !(menu && menu.contains(el)) && shown(el)).length,
    menus: cell ? cell.querySelectorAll('details[data-row-menu]').length : 0,
    menuToggle: menu ? shown(menu.querySelector('summary')) : false,
    menuOpen: menu ? menu.open : false,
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


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """The real app on a throwaway file database, served on a free port."""
    database = tmp_path_factory.mktemp("layout") / "layout.sqlite"
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database}",
            "SECRET_KEY": "layout-tests",
            "WTF_CSRF_ENABLED": True,
        }
    )
    with app.app_context():
        # `init-db` creates the tables and the default administrator, `seed-demo`
        # adds the professors, students, classes and the demo evaluation.
        for command in ("init-db", "seed-demo"):
            result = app.test_cli_runner().invoke(args=[command])
            assert result.exit_code == 0, result.output
        _add_pending_registration()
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
            ],
        ),
        "professor": ("9001", DEMO_PASSWORD, ["/professor", "/professor/classes"]),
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
            if path not in LIST_PAGES:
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
            # One visible action per row; the rest waits behind the «⋯» menu.
            assert state["visibleActions"] <= 1, (
                f"{role} {path}: {state['visibleActions']} visible row actions on one row"
            )
            if state["menus"]:
                assert state["menuToggle"] is True, (
                    f"{role} {path}: the «⋯» menu is not reachable at 360px"
                )
                assert state["menuOpen"] is False, f"{role} {path}: a row menu starts open"
                page.locator("[data-row-menu] summary").first.click()
                page.wait_for_timeout(80)
                assert page.evaluate(ROW_STATE)["menuOpen"] is True, (
                    f"{role} {path}: the «⋯» menu does not open"
                )
                page.keyboard.press("Escape")
                page.wait_for_timeout(80)
                assert page.evaluate(ROW_STATE)["menuOpen"] is False, (
                    f"{role} {path}: Escape does not close the «⋯» menu"
                )
                page.locator("[data-row-menu] summary").first.click()
                page.wait_for_timeout(80)
                page.locator("h1").first.click()
                page.wait_for_timeout(80)
                assert page.evaluate(ROW_STATE)["menuOpen"] is False, (
                    f"{role} {path}: a click outside does not close the «⋯» menu"
                )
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
            if path not in LIST_PAGES:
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
            columns = page.evaluate(
                "() => Array.from(document.querySelectorAll('.table-wrap thead th'))"
                ".filter((th) => th.getBoundingClientRect().width > 0).length"
            )
            assert 0 < columns <= 5, f"{role} {path}: {columns} visible columns at 1280px"
            page.screenshot(
                path=str(SHOTS / f"{path.strip('/').replace('/', '-')}-1280.png"),
                full_page=True,
            )
    finally:
        context.close()
