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
  const offenders = [];
  for (const el of document.querySelectorAll('body *')) {
    const style = getComputedStyle(el);
    // Fixed boxes (drawer, dialog) and the hidden skip link sit outside the flow.
    if (style.position === 'fixed') continue;
    if (el.closest('details:not([open])')) continue;  // UA hides closed menu rows
    if (el.classList.contains('skip-link') || el.classList.contains('visually-hidden')) continue;
    if (el.closest('.table-wrap')) continue;  // tables are measured on their own
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) continue;
    if (rect.right <= vw + 1 && rect.left >= -1) continue;
    offenders.push(`${describe(el)} ${Math.round(rect.left)}..${Math.round(rect.right)}`);
  }
  const scrollingTables = Array.from(document.querySelectorAll('.table-wrap'))
    .filter((wrap) => wrap.scrollWidth > wrap.clientWidth + 1)
    .map((wrap) => `${wrap.scrollWidth}/${wrap.clientWidth}`);
  return {vw, scrollWidth: doc.scrollWidth, offenders: offenders.slice(0, 8), scrollingTables};
}
"""

CARD_STATE = """
() => {
  const wrap = document.querySelector('.table-wrap');
  const row = wrap?.querySelector('tbody tr');
  if (!row) return null;
  const title = row.querySelector('td[data-card="title"]');
  const actions = row.querySelector('td[data-card="actions"]');
  return {
    rowDisplay: getComputedStyle(row).display,
    tableDisplay: getComputedStyle(wrap.querySelector('table')).display,
    titleLabel: title ? getComputedStyle(title, '::before').content : null,
    visibleActions: actions
      ? Array.from(actions.querySelectorAll('.actions > .button, .actions > form > .button'))
          .filter((button) => button.offsetParent !== null).length
      : 0,
    menus: actions ? actions.querySelectorAll('.row-menu').length : 0,
    menuOpen: actions ? Array.from(actions.querySelectorAll('.row-menu')).some((menu) => menu.open) : false,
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
    username, password, pages = role_pages()[role]
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = sign_in(context, live_server, username, password)
    try:
        for path in pages:
            response = page.goto(f"{live_server}{path}")
            assert response.status == 200, (role, path, response.status)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_timeout(60)
                result = page.evaluate(MEASURE)
                where = f"{role} {path} @{width}px"
                assert result["scrollWidth"] <= result["vw"], (
                    f"{where}: page scrolls sideways "
                    f"({result['scrollWidth']} > {result['vw']}); "
                    f"offenders: {result['offenders']}"
                )
                assert not result["offenders"], (
                    f"{where}: content outside the viewport: {result['offenders']}"
                )
                assert not result["scrollingTables"], (
                    f"{where}: a table needs its own horizontal scroll: "
                    f"{result['scrollingTables']}"
                )
    finally:
        context.close()


@pytest.mark.parametrize("role", ["admin", "professor", "student"])
def test_list_rows_become_sparse_cards_on_a_phone(live_server, browser, role):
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
            state = page.evaluate(CARD_STATE)
            assert state, f"{role} {path}: no list rows rendered"
            assert state["rowDisplay"] == "flex", f"{role} {path}: rows are not cards at 360px"
            assert state["tableDisplay"] == "block", f"{role} {path}: the table is still a table at 360px"
            # The card title carries no duplicated column label.
            assert state["titleLabel"] == "none", f"{role} {path}: the title card cell still prints a label"
            # One visible action per card; rare actions wait behind the «⋯» menu.
            assert state["visibleActions"] <= 1, (
                f"{role} {path}: {state['visibleActions']} visible row actions on one card"
            )
            if state["menus"]:
                assert state["menuOpen"] is False, f"{role} {path}: a row menu starts open"
                page.locator("[data-row-menu] summary").first.click()
                page.wait_for_timeout(80)
                assert page.evaluate(CARD_STATE)["menuOpen"] is True, (
                    f"{role} {path}: the «⋯» menu does not open"
                )
            page.screenshot(
                path=str(SHOTS / f"{path.strip('/').replace('/', '-')}-360.png"),
                full_page=True,
            )
            checked += 1
    finally:
        context.close()
    assert checked, f"{role}: no list pages were checked"


@pytest.mark.parametrize(
    "role, paths",
    [
        ("admin", ("/admin/classes", "/admin/evaluations")),
        ("student", ("/student/evaluations",)),
    ],
)
def test_lists_are_real_tables_again_on_a_desktop(live_server, browser, role, paths):
    username, password, _ = role_pages()[role]
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = sign_in(context, live_server, username, password)
    try:
        for path in paths:
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(f"{live_server}{path}")
            state = page.evaluate(CARD_STATE)
            assert state["rowDisplay"] == "table-row", f"{role} {path}: rows are not table rows at 1280px"
            assert state["tableDisplay"] == "table", f"{role} {path}: table layout lost at 1280px"
            assert state["titleLabel"] == "none", f"{role} {path}: column headers are used instead of labels"
    finally:
        context.close()
