"""Navigation registry, dashboard hub and responsive-table contracts."""

import re
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    ClassEvaluations,
    ClassOfferings,
    QuestionSets,
    Students,
    Users,
)
from app.navigation import NAV_GROUPS, active_item, quick_actions, resolve_navigation
from config import TestingConfig

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "templates"
SPRITE = ROOT / "app" / "static" / "icons" / "sprite.svg"

# Every template that renders a list, roster or read-only class table.
TABLE_TEMPLATES = (
    "components/user_results.html",
    "components/approval_results.html",
    "components/department_results.html",
    "components/course_results.html",
    "components/semester_results.html",
    "components/class_results.html",
    "components/question_set_results.html",
    "components/evaluation_results.html",
    "components/roster_results.html",
    "components/student_evaluation_results.html",
    "components/evaluation_answers.html",
    "components/reports_overview.html",
    "components/reports_professors.html",
    "components/reports_classes.html",
    "student/classes.html",
    "professor/classes.html",
)


@pytest.fixture
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def admin(app):
    user = Users(
        username="admin",
        password_hash=generate_password_hash("admin123"),
        role="ADMIN",
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.commit()
    return user.id


def login(client, code, password="Demo@1234"):
    return client.post("/login", data={"code": code, "password": password})


def login_admin(client):
    response = login(client, "admin", "admin123")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin")


def seed(app):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output


def add_pending(username="50001", role="STUDENT"):
    user = Users(
        username=username,
        password_hash=generate_password_hash("Demo@1234"),
        role=role,
        status="PENDING",
    )
    db.session.add(user)
    db.session.commit()
    return user.id


def hub_cards(html):
    return re.findall(r'data-hub-card="([^"]+)"', html)


def quick_action_keys(html):
    return re.findall(r'data-quick-action="([^"]+)"', html)


def nav_item_keys(html):
    return set(re.findall(r'data-nav-item="([^"]+)"', html))


def active_nav_keys(html):
    anchors = re.findall(r'<a [^>]*aria-current="page"[^>]*>', html)
    keys = []
    for anchor in anchors:
        match = re.search(r'data-nav-item="([^"]+)"', anchor)
        if match:
            assert "is-active" in anchor, anchor
            keys.append(match.group(1))
    return set(keys)


def tile_value(html, key):
    # The value span carries `dir="auto"` when the tile shows a user-typed title.
    match = re.search(
        r'data-stat-tile="%s".*?data-stat-value[^>]*>(.*?)<' % re.escape(key),
        html,
        re.DOTALL,
    )
    assert match, key
    return match.group(1).strip()


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_admin_registry_groups_items_and_quick_actions(app, admin):
    with app.test_request_context("/admin"):
        groups = resolve_navigation("ADMIN")
        assert [group["key"] for group in groups] == [
            "users",
            "academic",
            "evaluation",
            "reports",
            "decisions",
        ]
        assert [group["label"] for group in groups] == [
            "کاربران",
            "ساختار آموزشی",
            "ارزشیابی",
            "گزارش‌ها",
            "تصمیم‌یار",
        ]
        assert [item["key"] for item in groups[0]["entries"]] == [
            "users",
            "approvals",
            "user-new",
        ]
        assert [item["key"] for item in groups[1]["entries"]] == [
            "departments",
            "courses",
            "semesters",
            "classes",
            "class-new",
        ]
        assert [item["key"] for item in groups[2]["entries"]] == [
            "question-sets",
            "evaluations",
            "question-set-new",
            "evaluation-new",
        ]
        assert [item["key"] for item in groups[3]["entries"]] == [
            "report-overview",
            "report-professors",
            "report-classes",
        ]
        assert [item["url"] for item in groups[3]["entries"]] == [
            "/admin/reports",
            "/admin/reports/professors",
            "/admin/reports/classes",
        ]
        assert [item["key"] for item in groups[4]["entries"]] == [
            "decision-logs",
            "decision-rules",
        ]
        assert [item["url"] for item in groups[4]["entries"]] == [
            "/admin/decisions",
            "/admin/decisions/rules",
        ]
        assert {item["key"] for item in quick_actions(groups)} == {
            "user-new",
            "class-new",
            "question-set-new",
            "evaluation-new",
        }
        assert active_item(groups) is None
        for group in groups:
            for item in group["entries"]:
                assert item["url"].startswith("/")
                assert item["icon"]
                assert item["description"]


def test_registry_splits_pages_from_actions(app, admin):
    with app.test_request_context("/admin"):
        groups = resolve_navigation("ADMIN")
        entries = {item["key"]: item for group in groups for item in group["entries"]}
    pages = {key for key, item in entries.items() if item["kind"] == "page"}
    actions = {key for key, item in entries.items() if item["kind"] == "action"}
    assert actions == {"user-new", "class-new", "question-set-new", "evaluation-new"}
    assert pages == {
        "users",
        "approvals",
        "departments",
        "courses",
        "semesters",
        "classes",
        "question-sets",
        "evaluations",
        "report-overview",
        "report-professors",
        "report-classes",
        "decision-logs",
        "decision-rules",
    }
    # Every action names the page that owns it, and that page exists as a page.
    for key in actions:
        assert entries[key]["parent"] in pages, key
    for key in pages:
        assert entries[key]["parent"] is None, key
    for group in NAV_GROUPS:
        for item in group.items:
            assert item.kind in ("page", "action"), item.key
            if item.kind == "action":
                assert item.parent, item.key


def test_student_and_professor_registries_only_offer_their_own_pages(app):
    with app.test_request_context("/student"):
        student_groups = resolve_navigation("STUDENT")
        assert [group["key"] for group in student_groups] == [
            "classes",
            "student-evaluation",
        ]
        assert [item["url"] for item in student_groups[0]["entries"]] == [
            "/student/classes"
        ]
        assert [item["url"] for item in student_groups[1]["entries"]] == [
            "/student/evaluations"
        ]
        assert student_groups[0]["entries"][0]["label"] == "کلاس‌های من"
        assert student_groups[1]["entries"][0]["label"] == "ارزشیابی‌های من"
        assert quick_actions(student_groups) == []

    with app.test_request_context("/professor"):
        professor_groups = resolve_navigation("PROFESSOR")
        assert [group["key"] for group in professor_groups] == [
            "classes",
            "professor-evaluation",
        ]
        assert [item["url"] for item in professor_groups[0]["entries"]] == [
            "/professor/classes"
        ]
        assert [item["url"] for item in professor_groups[1]["entries"]] == [
            "/professor/results"
        ]
        assert quick_actions(professor_groups) == []
        assert professor_groups[0]["entries"][0]["label"] == "کلاس‌های من"
        assert professor_groups[1]["entries"][0]["label"] == "نتایج ارزشیابی"
        assert professor_groups[1]["entries"][0]["kind"] == "page"


def test_registry_items_only_target_their_own_role():
    admin_keys = {
        item.key for group in NAV_GROUPS for item in group.items if "ADMIN" in item.roles
    }
    member_keys = {
        item.key
        for group in NAV_GROUPS
        for item in group.items
        if item.roles != frozenset({"ADMIN"})
    }
    assert admin_keys == {
        "users",
        "approvals",
        "user-new",
        "departments",
        "courses",
        "semesters",
        "classes",
        "class-new",
        "question-sets",
        "evaluations",
        "question-set-new",
        "evaluation-new",
        "report-overview",
        "report-professors",
        "report-classes",
        "decision-logs",
        "decision-rules",
    }
    assert member_keys == {
        "student-classes",
        "student-evaluations",
        "professor-classes",
        "professor-results",
    }
    assert admin_keys.isdisjoint(member_keys)


def test_navigation_icons_exist_in_the_sprite():
    text = SPRITE.read_text("utf-8")
    sprite_ids = set(re.findall(r'<symbol id="icon-([a-z-]+)"', text))
    needed = {item.icon for group in NAV_GROUPS for item in group.items}
    needed |= {"menu", "x", "log-out", "chevron-down", "alert-triangle"}
    assert needed <= sprite_ids, needed - sprite_ids
    assert 'aria-hidden="true"' in text


# ---------------------------------------------------------------------------
# Rendered shell
# ---------------------------------------------------------------------------


def test_every_registered_endpoint_is_reachable_for_admin(app, admin):
    client = app.test_client()
    login_admin(client)
    with app.test_request_context("/admin"):
        groups = resolve_navigation("ADMIN")
        urls = [item["url"] for group in groups for item in group["entries"]]
    assert len(urls) == len(set(urls)) == 17
    for url in urls:
        assert client.get(url).status_code == 200, url


def test_admin_shell_renders_sidebar_drawer_and_active_item(app, admin):
    client = app.test_client()
    login_admin(client)
    html = client.get("/admin/users").get_data(as_text=True)

    assert 'class="sidebar"' in html
    assert 'class="app-bar"' in html
    assert nav_item_keys(html) == {
        "users",
        "approvals",
        "departments",
        "courses",
        "semesters",
        "classes",
        "question-sets",
        "evaluations",
        "report-overview",
        "report-professors",
        "report-classes",
        "decision-logs",
        "decision-rules",
    }
    assert active_nav_keys(html) == {"users"}
    assert "مدیر سیستم" in html
    assert 'action="/logout"' in html
    assert 'name="csrf_token"' in html


def test_active_item_follows_the_current_path(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    expected = {
        "/admin/users": {"users"},
        # Action targets keep the page that owns them highlighted.
        "/admin/users/new": {"users"},
        "/admin/approvals": {"approvals"},
        "/admin/departments": {"departments"},
        "/admin/courses": {"courses"},
        "/admin/semesters": {"semesters"},
        "/admin/classes": {"classes"},
        "/admin/classes/new": {"classes"},
        "/admin/question-sets": {"question-sets"},
        "/admin/question-sets/new": {"question-sets"},
        "/admin/evaluations": {"evaluations"},
        "/admin/evaluations/new": {"evaluations"},
        "/admin/reports": {"report-overview"},
        "/admin/reports/professors": {"report-professors"},
        "/admin/reports/classes": {"report-classes"},
        "/admin/decisions": {"decision-logs"},
        "/admin/decisions/rules": {"decision-rules"},
        "/admin/decisions/rules/new": {"decision-rules"},
    }
    offering = ClassOfferings.query.first()
    expected[f"/admin/classes/{offering.id}"] = {"classes"}
    question_set = QuestionSets.query.first()
    expected[f"/admin/question-sets/{question_set.id}"] = {"question-sets"}
    evaluation = ClassEvaluations.query.first()
    expected[f"/admin/evaluations/{evaluation.id}"] = {"evaluations"}
    expected[f"/admin/evaluations/{evaluation.id}/edit"] = {"evaluations"}
    for path, keys in expected.items():
        html = client.get(path).get_data(as_text=True)
        assert active_nav_keys(html) == keys, path
    dashboard = client.get("/admin").get_data(as_text=True)
    assert active_nav_keys(dashboard) == set()


def test_member_shell_renders_top_navigation_and_drawer(app, admin):
    seed(app)
    client = app.test_client()
    assert login(client, "40001").status_code == 302
    html = client.get("/student/classes").get_data(as_text=True)
    assert 'class="topnav"' in html
    assert nav_item_keys(html) == {"student-classes", "student-evaluations"}
    assert active_nav_keys(html) == {"student-classes"}
    assert "دانشجو" in html


def test_shared_drawer_markup_for_every_role(app, admin):
    seed(app)
    cases = (
        ("admin", "admin123", "/admin"),
        ("40001", "Demo@1234", "/student"),
        ("9001", "Demo@1234", "/professor"),
    )
    for code, password, path in cases:
        client = app.test_client()
        assert login(client, code, password).status_code == 302
        html = client.get(path).get_data(as_text=True)
        assert html.count('id="nav-drawer"') == 1
        assert 'aria-controls="nav-drawer"' in html
        assert 'aria-label="باز کردن منو"' in html
        assert 'aria-label="بستن منو"' in html
        assert "data-drawer-overlay" in html
        assert re.search(r'<aside[^>]*id="nav-drawer"[^>]*hidden inert', html), path
        assert 'aria-expanded="false"' in html
        assert 'aria-modal="true"' in html


def test_drawer_script_replaces_the_old_navbar_toggle():
    script = (ROOT / "app" / "static" / "js" / "app.js").read_text("utf-8")
    assert "data-nav-toggle" not in script
    for token in (
        'getElementById("nav-drawer")',
        'event.key === "Escape"',
        'event.key !== "Tab"',
        "drawer.inert",
        "prefers-reduced-motion",
        "drawer-open",
        "nav.collapsedGroups",
        "restoreFocus",
    ):
        assert token in script, token


def test_row_actions_are_plain_links_and_forms_without_any_menu_script():
    """A row is one stretched link plus up to two real buttons; nothing is hidden
    behind a disclosure, so the «⋯» menu and its script are gone for good."""
    script = (ROOT / "app" / "static" / "js" / "app.js").read_text("utf-8")
    assert "[data-row-menu]" not in script
    assert "aria-haspopup" not in script
    assert "closeRowMenus" not in script

    component = (TEMPLATES / "components" / "row_actions.html").read_text("utf-8")
    assert "row_menu" not in component
    assert "⋯" not in component
    assert "actions[:2]" in component
    assert 'class="row-actions"' in component
    assert 'name="csrf_token"' in component
    assert "data-confirm" in component

    for relative_path in TABLE_TEMPLATES:
        text = (TEMPLATES / relative_path).read_text("utf-8")
        assert "row_menu" not in text, relative_path
        assert "⋯" not in text, relative_path


# ---------------------------------------------------------------------------
# Dashboard hubs
# ---------------------------------------------------------------------------


def test_admin_dashboard_tiles_and_cards_match_the_database(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    html = client.get("/admin").get_data(as_text=True)

    assert "خوش آمدید، مدیر سیستم" in html
    assert tile_value(html, "active_users") == "14"
    # The demo set keeps one pending sign-up and one scheduled evaluation, so the
    # tiles for those states show a real number instead of a permanent zero.
    assert tile_value(html, "pending_approvals") == "1"
    assert tile_value(html, "active_semester_classes") == "6"
    assert tile_value(html, "open_evaluations") == "1"
    assert tile_value(html, "scheduled_evaluations") == "1"
    assert 'data-stat-tile="draft_evaluations"' not in html
    assert tile_value(html, "published_question_sets") == "1"
    assert tile_value(html, "active_semester") == "نیم‌سال اول ۱۴۰۵-۱۴۰۶"
    # The report tiles link to the overview; no answer exists yet so the
    # average stays «—» while the participation rate counts the evaluations.
    assert tile_value(html, "semester_average") == "—"
    assert re.fullmatch(r"[0-9]+%", tile_value(html, "participation_rate"))
    assert re.search(r'<a [^>]*data-stat-tile="semester_average"[^>]*href="/admin/reports"', html)
    assert re.search(r'<a [^>]*data-stat-tile="participation_rate"[^>]*href="/admin/reports"', html)
    assert "data-semester-warning" not in html

    with app.test_request_context("/admin"):
        groups = resolve_navigation("ADMIN")
        expected_cards = [
            item["key"]
            for group in groups
            for item in group["entries"]
            if item["kind"] == "page"
        ]
    assert hub_cards(html) == expected_cards
    assert quick_action_keys(html) == [
        "user-new",
        "class-new",
        "question-set-new",
        "evaluation-new",
    ]


def test_admin_dashboard_warns_when_no_semester_is_active(app, admin):
    client = app.test_client()
    login_admin(client)
    html = client.get("/admin").get_data(as_text=True)
    assert "data-semester-warning" in html
    assert "نیم‌سال فعالی تعیین نشده" in html
    assert 'href="/admin/semesters"' in html
    assert tile_value(html, "active_semester_classes") == "0"
    assert 'data-stat-tile="active_semester"' not in html


def test_pending_badge_and_tile_follow_the_live_pending_count(app, admin):
    client = app.test_client()
    login_admin(client)
    empty = client.get("/admin").get_data(as_text=True)
    assert "nav-item-badge" not in empty
    assert tile_value(empty, "pending_approvals") == "0"
    assert "stat-tile-accent" not in empty

    first = add_pending("50001")
    add_pending("9002", role="PROFESSOR")
    html = client.get("/admin").get_data(as_text=True)
    assert "nav-item-badge" in html
    assert re.search(r'data-nav-item="approvals".*?nav-item-badge[^>]*>2<', html, re.DOTALL)
    assert tile_value(html, "pending_approvals") == "2"
    assert "stat-tile-accent" in html
    tile = re.search(r'<a [^>]*data-stat-tile="pending_approvals"[^>]*', html).group(0)
    assert 'href="/admin/approvals"' in tile

    pending_user = db.session.get(Users, first)
    pending_user.status = "ACTIVE"
    db.session.commit()
    remaining = client.get("/admin").get_data(as_text=True)
    assert re.search(
        r'data-nav-item="approvals".*?nav-item-badge[^>]*>1<', remaining, re.DOTALL
    )


def test_member_hubs_show_my_classes_tile_card_and_empty_state(app, admin):
    seed(app)
    students = app.test_client()
    assert login(students, "40001").status_code == 302
    student_html = students.get("/student").get_data(as_text=True)
    assert 'href="/student/classes"' in student_html
    assert 'href="/student/evaluations"' in student_html
    assert hub_cards(student_html) == ["student-classes", "student-evaluations"]
    assert quick_action_keys(student_html) == []
    assert re.search(r"[0-9]", tile_value(student_html, "my_classes"))
    assert re.search(r"[0-9]", tile_value(student_html, "pending_evaluations"))
    assert "data-semester-warning" not in student_html
    assert 'class="sidebar"' not in student_html

    professors = app.test_client()
    assert login(professors, "9001").status_code == 302
    professor_html = professors.get("/professor").get_data(as_text=True)
    assert 'href="/professor/classes"' in professor_html
    assert 'href="/professor/results"' in professor_html
    assert hub_cards(professor_html) == ["professor-classes", "professor-results"]
    # The score tile shows «—» while no class is eligible.
    assert tile_value(professor_html, "my_score") == "—"

    fresh = Users(
        username="40099",
        password_hash=generate_password_hash("Demo@1234"),
        role="STUDENT",
        status="ACTIVE",
    )
    db.session.add(fresh)
    db.session.flush()
    db.session.add(
        Students(
            user_id=fresh.id,
            student_number="40099",
            first_name="سارا",
            last_name="نوری",
        )
    )
    db.session.commit()
    empty_client = app.test_client()
    assert login(empty_client, "40099").status_code == 302
    empty_html = empty_client.get("/student").get_data(as_text=True)
    assert tile_value(empty_html, "my_classes") == "0"
    assert tile_value(empty_html, "pending_evaluations") == "0"
    assert "کلاسی برای نمایش نیست" in empty_html
    assert 'href="/student/classes"' in empty_html
    assert 'href="/student/evaluations"' in empty_html


# ---------------------------------------------------------------------------
# Responsive table contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("relative_path", TABLE_TEMPLATES)
def test_every_table_cell_declares_a_data_label(relative_path):
    text = (TEMPLATES / relative_path).read_text("utf-8")
    head = re.search(r"<thead>(.*?)</thead>", text, re.DOTALL)
    body = re.search(r"<tbody>(.*?)</tbody>", text, re.DOTALL)
    assert head and body, relative_path
    headers = re.findall(r"<th\b", head.group(1))
    cells = re.findall(r"<td\b[^>]*>", body.group(1))
    assert len(cells) == len(headers), relative_path
    for cell in cells:
        assert "data-label=" in cell, (relative_path, cell)
    labels = re.findall(r'data-label="([^"]+)"', body.group(1))
    assert len(labels) == len(cells)
    assert all(label.strip() for label in labels)


@pytest.mark.parametrize("relative_path", TABLE_TEMPLATES)
def test_every_row_names_its_card_title_and_actions(relative_path):
    """The stacked card needs to know which cell is the title and which is the
    action footer; both are declared in the markup, never guessed in CSS."""
    text = (TEMPLATES / relative_path).read_text("utf-8")
    assert 'data-mobile="title"' in text, relative_path
    action_cells = re.findall(r"<td\b[^>]*data-label=\"عملیات\"[^>]*>", text)
    for cell in action_cells:
        assert 'data-mobile="actions"' in cell, (relative_path, cell)
    if "row_actions" in text:
        assert "components/row_actions.html" in text, relative_path
    # The tick-box list keeps its own leading column declared in the colgroup.
    head_cells = re.findall(r"<th\b", re.search(r"<thead>(.*?)</thead>", text, re.DOTALL).group(1))
    colgroup = re.search(r"<colgroup>(.*?)</colgroup>", text, re.DOTALL)
    if colgroup:
        assert len(re.findall(r"<col\b", colgroup.group(1))) == len(head_cells), relative_path


def test_rendered_lists_never_emit_unlabelled_cells(app, admin):
    seed(app)
    add_pending("50001")
    client = app.test_client()
    login_admin(client)
    offering = ClassOfferings.query.first()
    paths = (
        "/admin/users",
        "/admin/approvals",
        "/admin/departments",
        "/admin/courses",
        "/admin/semesters",
        "/admin/classes",
        f"/admin/classes/{offering.id}",
    )
    for path in paths:
        html = client.get(path).get_data(as_text=True)
        assert "data-label=" in html, path
        assert not re.findall(r"<td(?![^>]*data-label)[^>]*>", html), path
        assert 'data-mobile="title"' in html, path

    for code, path in (("40001", "/student/classes"), ("9001", "/professor/classes")):
        member = app.test_client()
        assert login(member, code).status_code == 302
        html = member.get(path).get_data(as_text=True)
        assert "data-label=" in html, path
        assert not re.findall(r"<td(?![^>]*data-label)[^>]*>", html), path
        assert 'data-mobile="title"' in html, path


def test_css_stacks_tables_and_replaces_the_removed_navbar():
    css = (ROOT / "app" / "static" / "css" / "app.css").read_text("utf-8")
    # The list is measured by its own column, not by the window: the admin
    # shell keeps a 260px sidebar from 1024px up, so a list there is as narrow
    # as it is on a tablet.
    assert "@container list (max-width: 639px)" in css
    assert "attr(data-label)" in css
    assert "max-width: 639px" in css.split("attr(data-label)")[0]
    assert ".navbar" not in css
    assert ".nav-toggle" not in css
    assert "@media (min-width: 1024px)" in css
    assert "prefers-reduced-motion" in css
    assert "drawer-open" in css


def test_css_fixes_overflow_at_the_source_instead_of_clipping_it():
    """Regression guard: the horizontal overflow was caused by `nowrap` cells
    and wide action rows. Nothing may paper over it with `overflow-x: hidden`."""
    css = (ROOT / "app" / "static" / "css" / "app.css").read_text("utf-8")
    assert not re.search(r"(?:^|\})\s*(?:html|body)\s*\{[^}]*overflow-x\s*:\s*hidden", css)
    assert "overflow-x: hidden" not in css
    # Cells wrap; only whole-value helpers keep their own line.
    cell_rule = re.search(r"\nth, td \{([^}]*)\}", css)
    assert cell_rule and "nowrap" not in cell_rule.group(1)
    assert ".ltr {" in css and "nowrap" not in css.split(".ltr {")[1].split("}")[0]


def test_css_ships_the_calm_card_layout_and_the_stretched_row_link():
    css = (ROOT / "app" / "static" / "css" / "app.css").read_text("utf-8")
    # A narrow list stacks into rows: one grid row per record, no header row.
    card_block = css.split("@container list (max-width: 639px)")[1]
    assert "attr(data-label)" in card_block
    assert "display: grid" in card_block
    assert ".table-wrap thead { display: none; }" in card_block
    for token in (
        'data-mobile="title"',
        'data-mobile="status"',
        'data-mobile="actions"',
        ".row-actions",
        ".row-link",
    ):
        assert token in css, token
    # The row is one stretched link; the actions bar floats above the overlay so
    # a button stays clickable, and the menu markup is gone.
    assert ".row-link::after" in css
    assert "position: relative" in css.split(".table-wrap tbody tr {")[1].split("}")[0]
    assert "z-index: 1" in css.split(".row-actions {")[1].split("}")[0]
    assert ".row-menu" not in css
    assert "row-menu-toggle" not in css


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------


def test_login_redirects_and_role_guards_still_hold(app, admin):
    seed(app)
    assert login(app.test_client(), "admin", "admin123").headers["Location"].endswith("/admin")
    assert login(app.test_client(), "40001").headers["Location"].endswith("/student")
    assert login(app.test_client(), "9001").headers["Location"].endswith("/professor")

    anonymous = app.test_client()
    response = anonymous.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")

    student = app.test_client()
    login(student, "40001")
    forbidden = student.get("/admin")
    assert forbidden.status_code == 403
    forbidden_html = forbidden.get_data(as_text=True)
    assert 'class="topnav"' in forbidden_html
    assert 'class="sidebar"' not in forbidden_html
    assert student.get("/professor").status_code == 403

    admin_client = app.test_client()
    login_admin(admin_client)
    assert admin_client.get("/student").status_code == 403
    assert admin_client.get("/professor").status_code == 403


def test_anonymous_pages_render_without_shell_navigation(client):
    html = client.get("/login").get_data(as_text=True)
    assert "auth-container" in html
    assert "nav-drawer" not in html
    assert 'class="sidebar"' not in html
