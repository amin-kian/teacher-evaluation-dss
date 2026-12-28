"""Breadcrumb, back-button and ``next`` round-trip contracts."""

import re

import pytest
from flask import g
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import ClassOfferings, Users
from app.services.page_nav import (
    back_target,
    current_url,
    page_trail,
    safe_next_url,
)
from config import TestingConfig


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


def crumb_labels(html):
    nav = re.search(r'<nav class="breadcrumbs".*?</nav>', html, re.DOTALL)
    assert nav, "missing breadcrumb trail"
    return [label.strip() for label in re.findall(r">([^<>]+)</(?:a|span)>", nav.group(0))]


def back_labels(html):
    return re.findall(r"data-back-link[^>]*>.*?<span>([^<]+)</span>", html, re.DOTALL)


# ---------------------------------------------------------------------------
# ``safe_next_url`` and ``current_url``
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "/admin/users",
        "/admin/users?q=ali&status=ACTIVE&page=2",
        "/admin/classes/3",
    ],
)
def test_safe_next_url_keeps_relative_paths(value):
    assert safe_next_url(value, "/fallback") == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        None,
        "https://evil.example/admin/users",
        "http://evil.example",
        "//evil.example/admin/users",
        "javascript:alert(1)",
        "admin/users",
        "/admin/users\nLocation: /x",
        "/admin/ users",
        "\\evil",
        "/" + "a" * 600,
    ],
)
def test_safe_next_url_rejects_anything_but_same_origin_paths(value):
    assert safe_next_url(value, "/fallback") == "/fallback"


def test_safe_next_url_defaults_to_an_empty_fallback():
    assert safe_next_url("https://evil.example") == ""


def test_current_url_drops_live_list_and_next_params(app, admin):
    user = db.session.get(Users, admin)
    with app.test_request_context("/admin/users?q=ali&partial=1&next=/x&page=2"):
        g.current_user = user
        assert current_url() == "/admin/users?q=ali&page=2"
        assert current_url(exclude=("page",)) == "/admin/users?q=ali"


# ---------------------------------------------------------------------------
# Trail and back target
# ---------------------------------------------------------------------------


def test_page_trail_roots_at_the_dashboard_and_links_the_registry_page(app, admin):
    user = db.session.get(Users, admin)
    with app.test_request_context("/admin/users/new"):
        g.current_user = user
        items = page_trail("افزودن کاربر")
    assert [label for label, _ in items] == ["پیشخوان", "لیست کاربران", "افزودن کاربر"]
    assert items[0][1] == "/admin"
    assert items[1][1] == "/admin/users"
    assert items[-1][1] is None


def test_page_trail_turns_the_registry_page_into_the_current_crumb(app, admin):
    user = db.session.get(Users, admin)
    with app.test_request_context("/admin/users"):
        g.current_user = user
        items = page_trail("لیست کاربران")
    assert items == [("پیشخوان", "/admin"), ("لیست کاربران", None)]


def test_page_trail_accepts_page_specific_crumbs(app, admin):
    user = db.session.get(Users, admin)
    with app.test_request_context("/admin/classes/7"):
        g.current_user = user
        items = page_trail("درس آمار", [("جزئیات", "/admin/classes/7")])
    assert [label for label, _ in items] == [
        "پیشخوان",
        "کلاس‌ها",
        "جزئیات",
        "درس آمار",
    ]
    assert items[-1][1] is None


def test_dashboard_has_no_trail(app, admin):
    user = db.session.get(Users, admin)
    with app.test_request_context("/admin"):
        g.current_user = user
        assert page_trail("پیشخوان") == []


def test_back_target_prefers_next_then_the_owning_page_then_the_dashboard(app, admin):
    user = db.session.get(Users, admin)
    with app.test_request_context("/admin"):
        g.current_user = user
        assert back_target() == ""
    with app.test_request_context("/admin/users"):
        g.current_user = user
        assert back_target() == "/admin"
    with app.test_request_context("/admin/users/new"):
        g.current_user = user
        assert back_target() == "/admin/users"
    with app.test_request_context(
        "/admin/users/new", query_string={"next": "/admin/users?q=ali&page=2"}
    ):
        g.current_user = user
        assert back_target() == "/admin/users?q=ali&page=2"
    with app.test_request_context("/admin/users/new?next=https://evil.example"):
        g.current_user = user
        assert back_target() == "/admin/users"


# ---------------------------------------------------------------------------
# Rendered headers
# ---------------------------------------------------------------------------


def test_every_admin_page_renders_one_trail_and_one_back_link(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    offering = ClassOfferings.query.first()
    expected_back = {
        "/admin/users": "/admin",
        "/admin/users/new": "/admin/users",
        "/admin/approvals": "/admin",
        "/admin/departments": "/admin",
        "/admin/courses": "/admin",
        "/admin/semesters": "/admin",
        "/admin/classes": "/admin",
        "/admin/classes/new": "/admin/classes",
        f"/admin/classes/{offering.id}": "/admin/classes",
    }
    for path, back in expected_back.items():
        html = client.get(path).get_data(as_text=True)
        assert html.count('aria-label="مسیر صفحه"') == 1, path
        assert html.count('class="breadcrumbs"') == 1, path
        assert back_labels(html) == ["بازگشت"], path
        assert f'href="{back}"' in html, path


def test_dashboard_renders_no_trail_and_no_back_link(app, admin):
    client = app.test_client()
    login_admin(client)
    html = client.get("/admin").get_data(as_text=True)
    assert 'aria-label="مسیر صفحه"' not in html
    assert "data-back-link" not in html


def test_form_pages_show_their_list_page_as_the_parent_crumb(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    cases = {
        "/admin/users/new": ["پیشخوان", "لیست کاربران", "افزودن کاربر"],
        "/admin/classes/new": ["پیشخوان", "کلاس‌ها", "افزودن کلاس"],
        "/admin/departments": ["پیشخوان", "گروه‌های آموزشی"],
        "/admin/courses": ["پیشخوان", "درس‌ها"],
        "/admin/semesters": ["پیشخوان", "نیم‌سال‌ها"],
    }
    for path, labels in cases.items():
        html = client.get(path).get_data(as_text=True)
        assert crumb_labels(html) == labels, path


def test_student_page_renders_its_own_trail(app, admin):
    seed(app)
    client = app.test_client()
    assert login(client, "40001").status_code == 302
    html = client.get("/student/classes").get_data(as_text=True)
    assert crumb_labels(html) == ["پیشخوان", "کلاس‌های من"]
    assert back_labels(html) == ["بازگشت"]


# ---------------------------------------------------------------------------
# ``next`` round-trip
# ---------------------------------------------------------------------------


def test_list_links_carry_the_current_list_state(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    listing = client.get("/admin/users?q=ali&status=ACTIVE").get_data(as_text=True)
    assert "next=/admin/users?q%3Dali%26status%3DACTIVE" in listing
    # Following the rendered link hands the same filtered list back to the form.
    href = re.search(r'href="(/admin/users/new\?next=[^"]+)"', listing).group(1)
    form = client.get(href).get_data(as_text=True)
    assert '<input type="hidden" name="next" value="/admin/users?q=ali&amp;status=ACTIVE">' in form
    partial = client.get("/admin/users?partial=1&status=ACTIVE").get_data(as_text=True)
    assert "next=/admin/users?status%3DACTIVE" in partial
    assert "partial" not in partial


def test_create_form_round_trips_next_back_to_the_filtered_list(app, admin):
    client = app.test_client()
    login_admin(client)
    form = client.get("/admin/users/new", query_string={"next": "/admin/users?q=ali"})
    html = form.get_data(as_text=True)
    assert '<input type="hidden" name="next" value="/admin/users?q=ali">' in html
    assert 'href="/admin/users?q=ali"' in html
    assert back_labels(html) == ["بازگشت"]

    response = client.post(
        "/admin/users/new",
        data={
            "role": "STUDENT",
            "first_name": "علی",
            "last_name": "رضایی",
            "code": "50001",
            "password": "Demo@1234",
            "next": "/admin/users?q=ali",
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/users?q=ali"


@pytest.mark.parametrize(
    "unsafe",
    ["https://evil.example/x", "//evil.example", "javascript:alert(1)"],
)
def test_unsafe_next_is_ignored_on_post(app, admin, unsafe):
    client = app.test_client()
    login_admin(client)
    response = client.post(
        "/admin/users/new",
        data={
            "role": "STUDENT",
            "first_name": "علی",
            "last_name": "رضایی",
            "code": "50002",
            "password": "Demo@1234",
            "next": unsafe,
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/users"
    form = client.get("/admin/users/new", query_string={"next": unsafe})
    assert 'name="next" value=' not in form.get_data(as_text=True)


def test_failed_post_keeps_the_next_target(app, admin):
    client = app.test_client()
    login_admin(client)
    response = client.post(
        "/admin/users/new",
        data={
            "role": "STUDENT",
            "first_name": "علی",
            "last_name": "رضایی",
            "code": "50003",
            "password": "short",
            "next": "/admin/users?q=ali",
        },
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert '<input type="hidden" name="next" value="/admin/users?q=ali">' in html
    assert 'href="/admin/users?q=ali"' in html


def test_class_edit_returns_to_the_list_it_was_opened_from(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    offering = ClassOfferings.query.first()
    target = "/admin/classes?semester=1"
    form = client.get(
        f"/admin/classes/{offering.id}/edit", query_string={"next": target}
    ).get_data(as_text=True)
    assert f'<input type="hidden" name="next" value="{target}">' in form
    assert f'href="{target}"' in form
    response = client.post(
        f"/admin/classes/{offering.id}/edit",
        data={
            "course_id": str(offering.course_id),
            "professor_id": str(offering.professor_id),
            "semester_id": str(offering.semester_id),
            "class_code": offering.class_code,
            "next": target,
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"] == target


def test_class_detail_keeps_the_list_filters_in_its_edit_link(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)
    offering = ClassOfferings.query.first()
    html = client.get(
        f"/admin/classes/{offering.id}", query_string={"semester": "1"}
    ).get_data(as_text=True)
    encoded = f"/admin/classes/{offering.id}?semester%3D1"
    assert f"/admin/classes/{offering.id}/edit?next={encoded}" in html



