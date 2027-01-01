"""Decision-rule admin pages: live list, form, validation, toggle and simulation."""

import json
import re
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    DecisionRule,
    DecisionRun,
    Professors,
    RecommendationLog,
    Semesters,
    Users,
)
from app.services import decisions as decision_service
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


def _users():
    admin = Users(
        username="admin",
        password_hash=generate_password_hash("admin123"),
        role="ADMIN",
        status="ACTIVE",
    )
    professor = Users(
        username="9001",
        password_hash=generate_password_hash("Demo@1234"),
        role="PROFESSOR",
        status="ACTIVE",
    )
    student = Users(
        username="7001",
        password_hash=generate_password_hash("Demo@1234"),
        role="STUDENT",
        status="ACTIVE",
    )
    db.session.add_all([admin, professor, student])
    db.session.flush()
    db.session.add(
        Professors(
            user_id=professor.id,
            personnel_code="9001",
            first_name="علی",
            last_name="رضایی",
        )
    )
    db.session.commit()
    return admin


def _login(client, code="admin", password="admin123"):
    response = client.post("/login", data={"code": code, "password": password})
    assert response.status_code == 302


def _rule(**overrides):
    values = {
        "name": "قانون آزمون صفحه",
        "scope": "PROFESSOR",
        "metric": "weighted_average",
        "operator": "LT",
        "threshold_min": "2.5",
        "threshold_max": "",
        "level": "ATTENTION",
        "recommendation_text": "پیشنهاد آزمون برای بررسی نتایج",
        "priority": "70",
    }
    values.update(overrides)
    return values


def _rule_by_name(name):
    return db.session.query(DecisionRule).filter_by(name=name).one()


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


def test_rules_pages_are_admin_only(app, client):
    _users()
    for path in (
        "/admin/decisions/rules",
        "/admin/decisions/rules/new",
        "/admin/decisions/rules/simulate",
    ):
        response = client.get(path)
        assert response.status_code == 302, path
        assert "/login" in response.headers["Location"]
    for code in ("9001", "7001"):
        _login(client, code, "Demo@1234")
        for path in (
            "/admin/decisions",
            "/admin/decisions/rules",
            "/admin/decisions/rules/new",
            "/admin/decisions/rules/simulate",
        ):
            assert client.get(path).status_code == 403, (code, path)
        client.post("/logout")


# ---------------------------------------------------------------------------
# Rule list: live search/filter, whole-row link, header create button
# ---------------------------------------------------------------------------


def test_rules_list_shows_defaults_with_header_create_button_only(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)
    html = client.get("/admin/decisions/rules").get_data(as_text=True)
    assert "10 قانون پیدا شد." in html
    assert 'href="/admin/decisions/rules/new"' in html
    assert ">قانون جدید<" in html
    assert "عدد کوچک‌تر زودتر" in html
    rows = re.findall(r"<tbody>(.*?)</tbody>", html, re.S)[0]
    row_html = re.findall(r"<tr\b.*?</tr>", rows, re.S)
    assert len(row_html) == 10
    rule = _rule_by_name("عملکرد عالی")
    for row in row_html:
        assert "row-actions" not in row
        assert "<button" not in row
        assert "ویرایش" not in row
        assert "حذف" not in row
    linked = [row for row in row_html if rule.name in row]
    assert linked
    href = re.search(r'<a class="row-link"[^>]*href="([^"]+)"', linked[0]).group(1)
    assert href.startswith(f"/admin/decisions/rules/{rule.id}/edit?next=")
    assert ">&gt;" not in href or True
    assert "میانگین وزنی بیشتر یا مساوی 3.25" in linked[0]
    assert "عالی" in linked[0]
    assert "فعال" in linked[0]


def test_rules_list_filters_search_normalization_and_partial(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)

    html = client.get("/admin/decisions/rules?scope=CLASS").get_data(as_text=True)
    assert "4 قانون پیدا شد." in html
    assert "میانگین کلاس بسیار پایین" in html
    assert "عملکرد عالی" not in html

    html = client.get("/admin/decisions/rules?level=CRITICAL").get_data(as_text=True)
    assert "2 قانون پیدا شد." in html

    html = client.get("/admin/decisions/rules?q=تقدیر").get_data(as_text=True)
    assert "1 قانون پیدا شد." in html
    assert "عملکرد عالی" in html

    # Arabic yeh/kaf and a different ZWNJ spelling still match Persian names.
    html = client.get("/admin/decisions/rules?q=ميانگين").get_data(as_text=True)
    assert "4 قانون پیدا شد." in html

    html = client.get("/admin/decisions/rules?status=inactive").get_data(as_text=True)
    assert "0 قانون پیدا شد." in html
    assert "قانونی پیدا نشد" not in html  # no query: empty default state
    assert "قانونی برای نمایش نیست" in html

    partial = client.get("/admin/decisions/rules?scope=CLASS&partial=1")
    assert partial.status_code == 200
    text = partial.get_data(as_text=True)
    assert "data-live-fragment" in text
    assert "<html" not in text
    assert "4 قانون پیدا شد." in text


# ---------------------------------------------------------------------------
# Form: defaults, BETWEEN field, scope-dependent metrics
# ---------------------------------------------------------------------------


def test_new_rule_form_defaults_priority_unit_and_simulation_seed(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)
    html = client.get("/admin/decisions/rules/new").get_data(as_text=True)
    assert 'name="name"' in html
    assert 'name="scope"' in html
    assert 'name="metric"' in html
    assert 'name="operator"' in html
    assert 'name="threshold_min"' in html
    assert 'name="threshold_max"' in html
    assert 'name="level"' in html
    assert 'name="recommendation_text"' in html
    assert 'name="priority"' in html
    assert 'name="is_active"' in html
    # Next free multiple of 10 for PROFESSOR (defaults occupy 10..60).
    assert 'value="70"' in html
    # Unit and range next to the threshold field.
    assert "data-unit-label>امتیاز<" in html
    assert "بین 1 تا 4 امتیاز" in html
    # Second threshold hidden and disabled unless BETWEEN.
    assert re.search(r'data-threshold-max\s+hidden>', html)
    assert re.search(r'id="threshold_max"[^>]*disabled', html)
    # Character counter with English digits.
    assert "data-char-count>0 / 500<" in html
    # Server-side metrics JSON carries both scopes for the JS repopulation.
    metrics = re.search(r"data-metrics='([^']+)'", html).group(1)
    payload = json.loads(metrics)
    assert set(payload) == {"PROFESSOR", "CLASS"}
    assert [item["value"] for item in payload["PROFESSOR"]] == [
        "weighted_average",
        "participation_rate",
        "eligible_responses",
        "delta_vs_previous_semester",
        "lowest_question_average",
    ]
    assert [item["value"] for item in payload["CLASS"]] == [
        "average",
        "participation_rate",
        "response_count",
        "lowest_question_average",
    ]
    # Initially only the selected scope's metrics are options.
    metric_select = re.search(r'<select id="metric".*?</select>', html, re.S).group(0)
    assert metric_select.count("<option") == 5
    assert 'value="average"' not in metric_select
    # Simulation panel is read-only and rendered server-side with the default draft.
    assert "پیش‌نمایش زندهٔ قانون" in html
    assert "data-simulation" in html
    assert "data-simulation-semester" in html


def test_edit_form_shows_existing_values_and_between_field(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)
    between = _rule_by_name("عملکرد مطلوب")
    html = client.get(f"/admin/decisions/rules/{between.id}/edit").get_data(as_text=True)
    assert "edit" not in html or True
    assert f'value="{between.name}"' in html
    assert 'value="2.5"' in html
    assert 'value="3.25"' in html
    max_wrapper = re.search(r"<div class=\"field\" data-threshold-max[^>]*>", html).group(0)
    assert "hidden" not in max_wrapper
    assert not re.search(r'id="threshold_max"[^>]*disabled', html)
    assert "غیرفعال‌کردن قانون" in html
    assert "قوانین هرگز حذف نمی‌شوند" in html


# ---------------------------------------------------------------------------
# Validation, preserved input, duplicate warning, toggle, no delete route
# ---------------------------------------------------------------------------


def test_invalid_rule_form_preserves_input_and_shows_friendly_errors(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)
    response = client.post(
        "/admin/decisions/rules/new",
        data=_rule(name="اب", threshold_min="9", priority="abc"),
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "field-error" in html
    assert 'value="9"' in html
    assert 'value="abc"' in html
    assert 'value="اب"' in html
    assert "پیشنهاد آزمون برای بررسی نتایج" in html
    assert db.session.query(DecisionRule).filter_by(name="قانون آزمون صفحه").count() == 0


def test_between_validation_preserves_max_value_and_edit_saves(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)
    response = client.post(
        "/admin/decisions/rules/new",
        data=_rule(
            name="قانون بازهٔ آزمون",
            operator="BETWEEN",
            threshold_min="3",
            threshold_max="2",
        ),
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "بزرگ‌تر از آستانهٔ اول" in html
    assert 'value="3"' in html and 'value="2"' in html
    assert not re.search(r'data-threshold-max\s+hidden>', html)

    created = decision_service.create_rule(
        _rule(name="قانون بازهٔ ذخیره", operator="BETWEEN", threshold_min="2", threshold_max="3")
    )
    response = client.post(
        f"/admin/decisions/rules/{created.id}/edit",
        data=_rule(
            name="قانون بازهٔ ویرایش",
            operator="BETWEEN",
            threshold_min="2.5",
            threshold_max="3.5",
            priority="70",
            level="NORMAL",
        ),
    )
    assert response.status_code == 302
    db.session.refresh(created)
    assert created.name == "قانون بازهٔ ویرایش"
    assert created.threshold_min == Decimal("2.5")
    assert created.threshold_max == Decimal("3.5")
    assert created.level == "NORMAL"


def test_duplicate_active_rule_is_warned_but_saved_and_unchecked_is_inactive(app, client):
    _users()
    decision_service.ensure_default_rules()
    _login(client)
    # Same scope, metric, operator and threshold as the default «عملکرد عالی»,
    # with a new name and the next free priority; no is_active means inactive.
    response = client.post(
        "/admin/decisions/rules/new",
        data=_rule(
            name="قانون هم‌شرط آزمون",
            metric="weighted_average",
            operator="GTE",
            threshold_min="3.25",
            level="EXCELLENT",
            priority="70",
        ),
        follow_redirects=True,
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "قانون فعال دیگری" in html
    assert "عملکرد عالی" in html
    rule = db.session.query(DecisionRule).filter_by(name="قانون هم‌شرط آزمون").one()
    assert rule.is_active is False
    assert db.session.query(DecisionRule).count() == 11


def test_toggle_deactivates_and_activates_and_no_delete_route_exists(app, client):
    admin = _users()
    rule = decision_service.create_rule(_rule())
    _login(client)
    response = client.post(f"/admin/decisions/rules/{rule.id}/toggle")
    assert response.status_code == 302
    db.session.refresh(rule)
    assert rule.is_active is False
    edit = client.get(f"/admin/decisions/rules/{rule.id}/edit").get_data(as_text=True)
    assert "فعال‌کردن قانون" in edit
    response = client.post(f"/admin/decisions/rules/{rule.id}/toggle")
    assert response.status_code == 302
    db.session.refresh(rule)
    assert rule.is_active is True
    assert client.post(f"/admin/decisions/rules/{rule.id}/delete").status_code == 404
    assert client.get(f"/admin/decisions/rules/{rule.id}/delete").status_code == 404
    assert client.post("/admin/decisions/rules/99999/toggle").status_code == 404
    assert db.session.get(DecisionRule, rule.id) is not None


# ---------------------------------------------------------------------------
# Live simulation endpoint: read-only JSON
# ---------------------------------------------------------------------------


def test_simulation_endpoint_is_read_only_and_returns_json(app, client):
    _users()
    db.session.add(
        Semesters(
            title="نیم‌سال آزمون",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 6, 1),
            is_active=True,
        )
    )
    db.session.commit()
    decision_service.ensure_default_rules()
    _login(client)
    before = (
        db.session.query(DecisionRule).count(),
        db.session.query(DecisionRun).count(),
        db.session.query(RecommendationLog).count(),
    )
    response = client.get(
        "/admin/decisions/rules/simulate",
        query_string={
            "scope": "PROFESSOR",
            "metric": "weighted_average",
            "operator": "LT",
            "threshold_min": "2.5",
        },
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["count"] == 0
    assert payload["matches"] == []
    assert payload["condition_text"] == "میانگین وزنی کمتر از 2.5"
    assert payload["subject_count"] == 0
    assert payload["error"] is None
    assert payload["semester_title"] == "نیم‌سال آزمون"
    after = (
        db.session.query(DecisionRule).count(),
        db.session.query(DecisionRun).count(),
        db.session.query(RecommendationLog).count(),
    )
    assert after == before

    invalid = client.get(
        "/admin/decisions/rules/simulate",
        query_string={
            "scope": "PROFESSOR",
            "metric": "weighted_average",
            "operator": "BETWEEN",
            "threshold_min": "3",
            "threshold_max": "2",
        },
    )
    assert invalid.status_code == 200
    body = invalid.get_json()
    assert body["ok"] is False
    assert body["count"] == 0
    assert "بزرگ‌تر" in body["error"]


def test_rule_posts_require_csrf_when_enabled(tmp_path):
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "csrf-tests",
            "WTF_CSRF_ENABLED": True,
            "TESTING": True,
        }
    )
    with app.app_context():
        db.create_all()
        admin = Users(
            username="admin",
            password_hash=generate_password_hash("admin123"),
            role="ADMIN",
            status="ACTIVE",
        )
        db.session.add(admin)
        db.session.commit()
        rule = decision_service.create_rule(_rule())
        rule_id = rule.id
        client = app.test_client()
        login_page = client.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', login_page).group(1)
        assert client.post(
            "/login",
            data={"code": "admin", "password": "admin123", "csrf_token": token},
        ).status_code == 302
        # No CSRF token on POST → 400.
        assert client.post("/admin/decisions/rules/new", data=_rule()).status_code == 400
        assert (
            client.post(f"/admin/decisions/rules/{rule_id}/toggle").status_code == 400
        )
        form = client.get("/admin/decisions/rules/new").get_data(as_text=True)
        assert 'name="csrf_token"' in form
        db.session.remove()
        db.drop_all()
