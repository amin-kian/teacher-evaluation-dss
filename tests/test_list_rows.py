"""List rows: one clickable row, at most two inline actions, no overflow menu.

These are rendered-HTML assertions — every page is fetched through the real app
and parsed, so the contract is checked on the markup a browser actually receives
rather than on the template source. The browser-side half of the contract
(clicking a row, the focus ring, a single-line badge) lives in
``tests/e2e/test_responsive_layout.py``.
"""

import os
import re

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    ClassOfferings,
    Courses,
    Departments,
    QuestionSets,
    Semesters,
    Users,
)
from config import TestingConfig

# Every list page, the row target it must carry, and the list pages whose rows
# carry no link at all.
ROW_LINKS = [
    ("/admin/users", "/admin/users/{id}/edit"),
    ("/admin/departments", "/admin/departments/{id}/edit"),
    ("/admin/courses", "/admin/courses/{id}/edit"),
    ("/admin/semesters", "/admin/semesters/{id}/edit"),
    ("/admin/classes", "/admin/classes/{id}"),
    ("/admin/evaluations", "/admin/evaluations/{id}"),
    ("/admin/question-sets", "/admin/question-sets/{id}"),
]
UNLINKED_PAGES = (
    "/admin/approvals",
    "/admin/classes/1",
    "/student/classes",
    "/professor/classes",
)
ACTION_PAGES = [path for path, _template in ROW_LINKS] + [
    "/admin/approvals",
    "/admin/classes/1",
]


@pytest.fixture
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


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


def seed(app):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output


def admin_client(app, admin):
    client = app.test_client()
    assert login(client, "admin", "admin123").status_code == 302
    return client


def member_client(app, code):
    client = app.test_client()
    assert login(client, code).status_code == 302
    return client


def rows_of(html):
    """The ``<tr>`` elements of the list body, verbatim."""
    body = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    assert body, "no list body in the page"
    return re.findall(r"<tr\b.*?</tr>", body.group(1), re.S)


def row_link(row):
    """The one stretched link of a row, or ``None``."""
    matches = re.findall(r'<a class="row-link"[^>]*href="([^"]+)"', row)
    assert len(matches) <= 1, row
    return matches[0] if matches else None


def action_block(row):
    """The markup inside the row's ``.row-actions`` bar, or ``''``."""
    found = re.search(r'<div class="row-actions"[^>]*>(.*?)</div>', row, re.S)
    return found.group(1) if found else ""


def actions_of(row):
    """The buttons and links inside the row's ``.row-actions`` bar, with labels."""
    return re.findall(
        r"<(?:a|button)\b[^>]*>.*?</(?:a|button)>", action_block(row), re.S
    )


def class_list(tag):
    found = re.search(r'class="([^"]*)"', tag)
    return found.group(1).split() if found else []


def strip_user_text(html):
    """Drop everything a user typed (marked ``dir="auto"``), the head and scripts."""
    html = re.sub(r"<head\b.*?</head>", " ", html, flags=re.S)
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S)
    html = re.sub(r"<style\b.*?</style>", " ", html, flags=re.S)
    pattern = re.compile(r'<(\w+)[^>]*\bdir="auto"[^>]*>.*?</\1>', re.S)
    for _ in range(4):
        html = pattern.sub(" ", html)
    return html


def page_text(html):
    return re.sub(r"<[^>]+>", " ", html)


# ---------------------------------------------------------------------------
# The whole row is the link
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("path", "template"), ROW_LINKS)
def test_every_row_links_to_its_target_with_the_list_state(app, admin, path, template):
    seed(app)
    html = admin_client(app, admin).get(path).get_data(as_text=True)
    rows = rows_of(html)
    assert rows, path
    linked = 0
    for row in rows:
        href = row_link(row)
        if href is None:
            # The administrator account has no edit page; the row stays plain.
            assert "row-link" not in row, (path, row)
            continue
        linked += 1
        assert re.fullmatch(
            template.format(id=r"\d+") + r"\?next=" + re.escape(path), href
        ), (path, href)
    assert linked, f"{path}: no row carries a link"


def test_rows_without_a_target_carry_no_link_at_all(app, admin):
    seed(app)
    admin_pages = admin_client(app, admin)
    for path in ("/admin/approvals", "/admin/classes/1"):
        html = admin_pages.get(path).get_data(as_text=True)
        for row in rows_of(html):
            assert row_link(row) is None, (path, row)

    for code, path in (("40001", "/student/classes"), ("9001", "/professor/classes")):
        html = member_client(app, code).get(path).get_data(as_text=True)
        for row in rows_of(html):
            assert row_link(row) is None, (path, row)


def test_the_administrator_row_is_the_only_unlinked_user_row(app, admin):
    seed(app)
    client = admin_client(app, admin)
    html = client.get("/admin/users?q=admin").get_data(as_text=True)
    rows = rows_of(html)
    assert len(rows) == 1
    assert row_link(rows[0]) is None
    assert "مدیر سیستم" in rows[0]
    assert actions_of(rows[0]) == []


def test_every_row_link_keeps_the_filtered_list_in_its_next_parameter(app, admin):
    seed(app)
    client = admin_client(app, admin)
    html = client.get("/admin/users?q=40001&status=ACTIVE").get_data(as_text=True)
    encoded = "/admin/users?q%3D40001%26status%3DACTIVE"
    hrefs = [row_link(row) for row in rows_of(html)]
    assert hrefs and all(href and href.endswith(f"?next={encoded}") for href in hrefs)
    # ... and the edit page hands the very same list back to the form.
    form = client.get(hrefs[0].replace("&amp;", "&")).get_data(as_text=True)
    assert 'name="next" value="/admin/users?q=40001&amp;status=ACTIVE"' in form


def test_a_row_is_never_a_script_and_no_action_hides_behind_a_menu(app, admin):
    seed(app)
    client = admin_client(app, admin)
    for path in ACTION_PAGES:
        html = client.get(path).get_data(as_text=True)
        assert "onclick" not in html, path
        assert 'aria-haspopup="menu"' not in html, path
        assert "data-row-menu" not in html, path
        assert "⋯" not in html, path
        assert "<details" not in html, path


def test_student_rows_link_to_the_form_only_while_the_answer_is_open(app, admin):
    seed(app)
    html = member_client(app, "40008").get("/student/evaluations").get_data(as_text=True)
    linked = 0
    for row in rows_of(html):
        href = row_link(row)
        buttons = actions_of(row)
        if href is None:
            assert not any("شروع ارزشیابی" in button for button in buttons), row
            continue
        linked += 1
        assert re.fullmatch(r"/student/evaluations/\d+", href), href
        assert any("شروع ارزشیابی" in button for button in buttons)
    assert linked, "no open evaluation for the demo student"


# ---------------------------------------------------------------------------
# Inline row actions
# ---------------------------------------------------------------------------


def test_row_actions_are_at_most_two_shared_buttons(app, admin):
    seed(app)
    client = admin_client(app, admin)
    for path in ACTION_PAGES:
        html = client.get(path).get_data(as_text=True)
        for row in rows_of(html):
            buttons = actions_of(row)
            assert len(buttons) <= 2, (path, row)
            # Nothing clickable hides outside the shared bar.
            outside = re.sub(
                r'<div class="row-actions"[^>]*>.*?</div>', " ", row, flags=re.S
            )
            assert "<button" not in outside, (path, row)
            assert "<form" not in outside, (path, row)
            for button in buttons:
                classes = class_list(button)
                assert "button" in classes, (path, button)
                assert "button-small" in classes, (path, button)
                assert "row-action" in classes, (path, button)
                variants = [
                    name
                    for name in classes
                    if name in {"button-primary", "button-secondary", "button-danger"}
                ]
                assert len(variants) == 1, (path, button)
    for path in ("/admin/users", "/admin/classes/1", "/admin/approvals"):
        assert "button-danger" in client.get(path).get_data(as_text=True), path


def test_row_forms_keep_csrf_and_confirm_before_acting(app, admin):
    seed(app)
    client = admin_client(app, admin)
    for path in ("/admin/users", "/admin/approvals", "/admin/classes/1", "/admin/departments"):
        html = client.get(path).get_data(as_text=True)
        rows = [row for row in rows_of(html) if actions_of(row)]
        assert rows, path
        for row in rows:
            block = action_block(row)
            forms = re.findall(r"<form\b[^>]*>", block)
            assert all('method="post"' in form for form in forms), (path, forms)
            assert all("data-confirm=" in form for form in forms), (path, forms)
            assert block.count('name="csrf_token"') == len(forms), (path, block)


def test_the_status_column_is_declared_in_the_markup(app, admin):
    seed(app)
    client = admin_client(app, admin)
    for path in ("/admin/users", "/admin/evaluations", "/admin/classes"):
        html = client.get(path).get_data(as_text=True)
        colgroup = re.search(r"<colgroup>(.*?)</colgroup>", html, re.S)
        assert colgroup, path
        assert 'class="col-status"' in colgroup.group(1), path
    css = open(f"{app.static_folder}/css/app.css", encoding="utf-8").read()
    assert ".table-wrap col.col-status { width: 9.5rem; }" in css


# ---------------------------------------------------------------------------
# Every edit page stays reachable
# ---------------------------------------------------------------------------


def test_every_edit_page_is_reached_from_a_row_or_a_detail_header(app, admin):
    seed(app)
    client = admin_client(app, admin)
    for path, template in ROW_LINKS[:4]:
        html = client.get(path).get_data(as_text=True)
        hrefs = [row_link(row) for row in rows_of(html)]
        assert hrefs and all(href.startswith(template.split("{id}")[0]) for href in hrefs)
        response = client.get(hrefs[0].replace("&amp;", "&"))
        assert response.status_code == 200, (path, hrefs[0])

    # The class detail page carries the class edit button, the evaluation detail
    # page the evaluation edit button, the question workspace its title edit.
    offering = ClassOfferings.query.first()
    detail = client.get(f"/admin/classes/{offering.id}").get_data(as_text=True)
    assert f'href="/admin/classes/{offering.id}/edit?next=' in detail
    assert "ویرایش کلاس" in detail

    evaluation_page = client.get("/admin/evaluations/1").get_data(as_text=True)
    assert 'href="/admin/evaluations/1/edit?next=' in evaluation_page
    assert ">ویرایش<" in evaluation_page

    # A draft set is edited from its workspace header; the published demo set is
    # read-only, so its workspace offers no edit button at all.
    published = QuestionSets.query.first()
    workspace = client.get(f"/admin/question-sets/{published.id}").get_data(as_text=True)
    assert "ویرایش عنوان" not in workspace
    assert "قابل تغییر نیست" in workspace

    from app.services import question_sets as question_set_service

    draft = question_set_service.create_question_set(
        title="پرسش‌نامه پیش‌نویس", version="نسخه ۲"
    )
    workspace = client.get(f"/admin/question-sets/{draft.id}").get_data(as_text=True)
    assert f'href="/admin/question-sets/{draft.id}/edit?next=' in workspace
    assert "ویرایش عنوان" in workspace


def test_no_list_offers_an_edit_or_view_button_any_more(app, admin):
    seed(app)
    client = admin_client(app, admin)
    for path in ACTION_PAGES:
        html = client.get(path).get_data(as_text=True)
        for row in rows_of(html):
            for button in actions_of(row):
                text = re.sub(r"<[^>]+>", "", button)
                assert "ویرایش" not in text, (path, button)
                assert "مشاهده" not in text, (path, button)
    student_html = member_client(app, "40008").get("/student/evaluations").get_data(as_text=True)
    for row in rows_of(student_html):
        for button in actions_of(row):
            assert "مشاهده" not in button, row


# ---------------------------------------------------------------------------
# Dates, digits and badges on rendered pages
# ---------------------------------------------------------------------------


def test_evaluation_dates_are_two_labelled_lines(app, admin):
    seed(app)
    for client, path in (
        (admin_client(app, admin), "/admin/evaluations"),
        (member_client(app, "40008"), "/student/evaluations"),
    ):
        html = client.get(path).get_data(as_text=True)
        rows = [row for row in rows_of(html) if "شروع:" in row]
        assert rows, path
        for row in rows:
            assert "پایان:" in row, row
            assert re.search(r"<bdi[^>]*>[0-9]{4}/[0-9]{2}/[0-9]{2}", row), row
            assert "meta-line" in row


def test_no_page_glues_two_dates_together_with_a_connector(app, admin):
    """`date تا date` reads backwards in an RTL paragraph; dates go on two lines."""
    seed(app)
    admin_pages = admin_client(app, admin)
    pages = [
        (admin_pages, path)
        for path in (
            "/admin",
            "/admin/users",
            "/admin/evaluations",
            "/admin/evaluations/1",
            "/admin/evaluations/new",
            "/admin/classes",
            "/admin/classes/1",
            "/admin/semesters",
            "/admin/question-sets",
            "/admin/question-sets/1",
            "/admin/approvals",
        )
    ] + [
        (member_client(app, "40008"), path)
        for path in (
            "/student",
            "/student/evaluations",
            "/student/evaluations/1",
            "/student/classes",
        )
    ] + [(member_client(app, "9001"), "/professor/classes")]
    date = r"[0-9]{4}/[0-9]{2}/[0-9]{2}"
    between = re.compile(date + r"[^<]{0,20}(?:</[a-z]+>\s*)?تا\s*(?:<[a-z]+[^>]*>\s*)?" + date)
    for client, path in pages:
        html = client.get(path).get_data(as_text=True)
        assert not between.search(html), path


def test_system_generated_digits_are_english_digits(app, admin):
    """Counts, dates and times use English digits; only what a user typed (which
    the templates wrap in ``dir="auto"``) may contain Persian digits."""
    seed(app)
    admin_pages = admin_client(app, admin)
    pages = [
        (admin_pages, path)
        for path in (
            "/admin",
            "/admin/users",
            "/admin/departments",
            "/admin/courses",
            "/admin/semesters",
            "/admin/classes",
            "/admin/classes/1",
            "/admin/approvals",
            "/admin/evaluations",
            "/admin/evaluations/1",
            "/admin/question-sets",
            "/admin/question-sets/1",
            "/admin/evaluations/new",
            "/admin/evaluations/bulk",
        )
    ] + [
        (member_client(app, "40008"), path)
        for path in (
            "/student",
            "/student/evaluations",
            "/student/evaluations/1",
            "/student/classes",
        )
    ] + [(member_client(app, "9001"), "/professor/classes")]
    persian = re.compile(r"[۰-۹٠-٩]")
    for client, path in pages:
        html = client.get(path).get_data(as_text=True)
        found = persian.findall(page_text(strip_user_text(html)))
        assert not found, (path, found[:5])


def test_the_demo_data_exercises_every_evaluation_state_and_user_status(app, admin):
    seed(app)
    client = admin_client(app, admin)
    evaluations = client.get("/admin/evaluations").get_data(as_text=True)
    for label in ("زمان‌بندی‌شده", "باز", "بسته‌شده"):
        assert f">{label}</span>" in evaluations, label
    users = client.get("/admin/users").get_data(as_text=True)
    for label in ("در انتظار تایید", "فعال", "ردشده", "غیرفعال"):
        assert f">{label}</span>" in users, label
    roster = client.get("/admin/classes/1").get_data(as_text=True)
    for label in ("فعال", "حذف‌شده"):
        assert f">{label}</span>" in roster, label
    # The demo student answered the open evaluation and still has the scheduled
    # one ahead, so both participation badges appear in one list.
    student = member_client(app, "40001").get("/student/evaluations").get_data(as_text=True)
    assert "پاسخ نداده‌اید" in student
    assert "پاسخ داده‌اید" in student


def test_badges_never_wrap_and_the_font_is_one_family(app):
    css = open(f"{app.static_folder}/css/app.css", encoding="utf-8").read()
    badge = css.split("\n.badge {")[1].split("}")[0]
    for declaration in (
        "display: inline-flex",
        "flex: none",
        "min-width: max-content",
        "white-space: nowrap",
        "word-break: keep-all",
        "overflow-wrap: normal",
    ):
        assert declaration in badge, declaration
    # One family for the page and for every element that shows a short LTR run.
    assert (
        'bdi, [dir="ltr"], .ltr, .badge, button, input, select, textarea { font-family: inherit; }'
        in css
    )
    assert "@font-face" in css and "Vazirmatn" in css
    # The vendored file is the standard (non-FD) Vazirmatn variable font, not the
    # FD variant that would draw Persian shapes for Latin digits.
    assert os.listdir(f"{app.static_folder}/fonts") == ["Vazirmatn[wght].woff2"]

