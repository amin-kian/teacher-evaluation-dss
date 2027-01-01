"""Decision pages: recommendation list, detail, review, dashboard tile and cards."""

import re

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    ClassEvaluations,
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
        result = app.test_cli_runner().invoke(args=["init-db"])
        assert result.exit_code == 0, result.output
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def _seed_answers(app):
    result = app.test_cli_runner().invoke(args=["seed-demo", "--with-answers"])
    assert result.exit_code == 0, result.output
    return result


def _login(client, code="admin", password="admin123"):
    response = client.post("/login", data={"code": code, "password": password})
    assert response.status_code == 302


def _active_semester():
    return db.session.query(Semesters).filter_by(is_active=True).one()


def _log_for(professor_code=None, course_name=None):
    for log in db.session.query(RecommendationLog).all():
        if professor_code is not None and log.subject_type == "PROFESSOR":
            professor = db.session.get(Professors, log.professor_id)
            if professor and professor.personnel_code == professor_code:
                return log
        if course_name is not None and log.subject_type == "CLASS":
            label = decision_service.log_subject_label(log)
            if label.startswith(course_name):
                return log
    raise AssertionError("log not found")


def _rows(html):
    body = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    if not body:
        return []
    return re.findall(r"<tr\b.*?</tr>", body.group(1), re.S)


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


def test_decision_routes_are_admin_only(app, client):
    _seed_answers(app)
    log = db.session.query(RecommendationLog).first()
    assert client.get("/admin/decisions").status_code == 302
    assert client.get(f"/admin/decisions/{log.id}").status_code == 302
    professor = db.session.query(Professors).first()
    for code, password in (("9001", "Demo@1234"), ("40001", "Demo@1234")):
        _login(client, code, password)
        for path in ("/admin/decisions", f"/admin/decisions/{log.id}"):
            assert client.get(path).status_code == 403, (code, path)
        assert client.post(f"/admin/decisions/{log.id}/review", data={"review_status": "ACCEPTED"}).status_code == 403
        assert client.post("/admin/decisions/run", data={"semester": "1"}).status_code == 403
        client.post("/logout")
    _login(client)
    assert client.get("/admin/decisions/unknown-id").status_code == 404
    assert client.post("/admin/decisions/unknown-id/review", data={"review_status": "ACCEPTED"}).status_code == 404


# ---------------------------------------------------------------------------
# List: run selector, summary strip, order, live filters
# ---------------------------------------------------------------------------


def test_decisions_list_shows_selected_run_summary_and_level_order(app, client):
    _seed_answers(app)
    _login(client)
    html = client.get("/admin/decisions").get_data(as_text=True)
    assert 'data-run-select' in html
    assert re.search(r"اجرای [0-9]{4}/[0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2}", html)
    assert "data-run-summary" in html
    assert 'data-toggle="tooltip"' not in html
    for level in ("بحرانی", "نیازمند توجه", "داده ناکافی", "عادی", "عالی"):
        assert level in html
    assert 'data-pending-count>7<' in html
    assert "3 مورد به دلیل نبود داده کافی بررسی نشد." in html
    assert "تحلیل و ثبت پیشنهادها" in html
    assert 'data-confirm="یک اجرای جدید با داده‌های فعلی ثبت می‌شود؛ اجراهای قبلی تغییر نمی‌کنند"' in html
    assert re.search(r'<form[^>]*data-confirm="یک اجرای جدید', html)

    rows = _rows(html)
    assert len(rows) == 7
    labels = [
        re.search(r'<a class="row-link"[^>]*>(.*?)</a>', row, re.S).group(1)
        for row in rows
    ]
    # Order: ATTENTION first, then INSUFFICIENT_DATA, NORMAL, EXCELLENT.
    assert labels[0] == "آمار و احتمال · گروه 01 · حسین محمدی"
    assert set(labels[1:3]) == {"مریم کریمی", "حسین محمدی"}
    assert labels[3] == "ساختمان داده‌ها · گروه 01 · مریم کریمی"
    assert set(labels[4:]) == {
        "علی رضایی",
        "ساختمان داده‌ها · گروه 02 · علی رضایی",
        "مبانی برنامه‌نویسی · گروه 01 · علی رضایی",
    }
    row_links = [re.search(r'<a class="row-link"[^>]*href="([^"]+)"', row).group(1) for row in rows]
    for href in row_links:
        assert re.fullmatch(r"/admin/decisions/[0-9a-f]+\?next=[^\"&]+", href), href

    # Whole row is the link; no extra row buttons or menus.
    for row in rows:
        assert "row-actions" not in row
        assert "<button" not in row
        assert "<details" not in row
    assert "data-primary-recommendation" in html
    assert "در انتظار بررسی" in html


def test_decisions_live_filters_search_and_partial(app, client):
    _seed_answers(app)
    _login(client)
    html = client.get("/admin/decisions?subject_type=PROFESSOR").get_data(as_text=True)
    assert len(_rows(html)) == 3
    assert "۳" not in html
    assert "3 پیشنهاد پیدا شد." in html
    html = client.get("/admin/decisions?subject_type=CLASS").get_data(as_text=True)
    assert len(_rows(html)) == 4
    html = client.get("/admin/decisions?level=EXCELLENT").get_data(as_text=True)
    assert len(_rows(html)) == 3
    assert all("عالی" in row for row in _rows(html))
    html = client.get("/admin/decisions?q=کریمی").get_data(as_text=True)
    assert len(_rows(html)) == 2
    html = client.get("/admin/decisions?q=مباني").get_data(as_text=True)
    assert len(_rows(html)) == 1
    assert "مبانی برنامه‌نویسی" in html

    partial = client.get("/admin/decisions?subject_type=PROFESSOR&partial=1")
    assert partial.status_code == 200
    text = partial.get_data(as_text=True)
    assert "<html" not in text
    assert "data-live-fragment" in text
    assert len(_rows(text)) == 3

    # Each level filter shows the level label and no number for hidden classes.
    html = client.get("/admin/decisions?review_status=PENDING").get_data(as_text=True)
    assert len(_rows(html)) == 7
    html = client.get("/admin/decisions?review_status=ACCEPTED").get_data(as_text=True)
    assert len(_rows(html)) == 0
    assert "پیشنهادی با این فیلترها پیدا نشد" in html
    assert "0 پیشنهاد پیدا شد." in html


# ---------------------------------------------------------------------------
# New run: button disabled without eligible data, new run leaves the old one
# ---------------------------------------------------------------------------


def test_run_button_is_disabled_when_the_semester_has_no_eligible_data(app, client):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output
    _login(client)
    html = client.get("/admin/decisions").get_data(as_text=True)
    assert re.search(r"<button[^>]*data-run-button[^>]*disabled", html)
    assert "data-run-disabled-reason" in html
    assert "هیچ ارزشیابی واجد شرایطی" in html
    assert db.session.query(DecisionRun).count() == 0


def test_no_active_semester_explains_disabled_run_and_renders_empty_state(client):
    _login(client)
    html = client.get("/admin/decisions").get_data(as_text=True)
    assert "هنوز نیم‌سال فعالی تعیین نشده است" in html
    assert "data-run-disabled-reason" in html
    assert re.search(r"<button[^>]*data-run-button[^>]*disabled", html)


def test_run_route_creates_a_second_run_and_leaves_the_first_intact(app, client):
    _seed_answers(app)
    semester = _active_semester()
    first = db.session.query(DecisionRun).one()
    first_ids = sorted(
        log.id
        for log in db.session.query(RecommendationLog).filter_by(run_id=first.id).all()
    )
    _login(client)
    response = client.post(
        "/admin/decisions/run",
        data={"semester": str(semester.id), "next": f"/admin/decisions?semester={semester.id}"},
    )
    assert response.status_code == 302
    assert db.session.query(DecisionRun).count() == 2
    second = (
        db.session.query(DecisionRun)
        .filter(DecisionRun.id != first.id)
        .one()
    )
    assert response.headers["Location"].endswith(
        f"/admin/decisions?semester={semester.id}"
    )
    page = client.get(response.headers["Location"]).get_data(as_text=True)
    assert f'value="{second.id}" selected' in page
    # The first run and its logs did not change.
    assert sorted(
        log.id
        for log in db.session.query(RecommendationLog).filter_by(run_id=first.id).all()
    ) == first_ids
    # Selecting the older run explicitly shows it again.
    old_page = client.get(
        f"/admin/decisions?semester={semester.id}&run={first.id}"
    ).get_data(as_text=True)
    assert f'value="{first.id}" selected' in old_page
    assert len(_rows(old_page)) == 7
    # >8 characters message shown for the new run.
    assert "اجرای تحلیل ثبت شد" in page


# ---------------------------------------------------------------------------
# Detail: explanation, matched rules, snapshot, report link
# ---------------------------------------------------------------------------


def test_detail_page_shows_explanation_matched_rules_and_snapshot(app, client):
    _seed_answers(app)
    _login(client)
    class_log = _log_for(course_name="آمار و احتمال")
    html = client.get(f"/admin/decisions/{class_log.id}").get_data(as_text=True)
    assert "آمار و احتمال · گروه 01 · حسین محمدی" in html
    assert "چرا این پیشنهاد؟" in html
    assert "میانگین کلاس 2.2 کمتر از 2.5 است" in html
    assert "میانگین کلاس پایین" in html
    assert "میانگین کلاس کمتر از 2.5" in html
    assert "پیشنهاد می‌شود نتایج این کلاس با استاد مرور و حمایت آموزشی در نظر گرفته شود." in html
    assert f'href="/admin/reports/classes/{class_log.class_evaluation_id}"' in html
    # Metrics snapshot: label, value, unit.
    assert 'data-metric-value="average">2.2<' in html
    assert 'data-metric-value="response_count">6<' in html
    assert "امتیاز" in html and "پاسخ" in html
    assert "درصد" in html
    assert "data-review-section" in html
    for control in ("پذیرفته شد", "رد شد", "در انتظار"):
        assert control in html
    assert 'name="review_note"' in html
    assert 'name="csrf_token"' in html
    # Breadcrumbs and Back.
    assert "breadcrumbs" in html
    assert "data-back-link" in html


def test_detail_page_explains_insufficient_data_instead_of_rules(app, client):
    _seed_answers(app)
    _login(client)
    log = _log_for(professor_code="9003")
    assert log.level == "INSUFFICIENT_DATA"
    html = client.get(f"/admin/decisions/{log.id}").get_data(as_text=True)
    assert "داده ناکافی" in html
    assert "کمتر از 10 است" in html
    assert "6" in html
    assert "data-insufficient-note" in html
    assert "data-matched-rule" not in html
    assert f'href="/admin/reports/professors/{log.professor_id}"' in html
    assert "متن پیام" not in html
    assert "عکس فوری شاخص‌ها" in html
    assert 'data-metric-value="weighted_average">1.0<' not in html
    assert 'data-metric-value="eligible_responses">6<' in html
    assert 'data-metric-value="delta_vs_previous_semester">—<' in html


# ---------------------------------------------------------------------------
# Review: persists reviewer and time; dashboard tile; report cards
# ---------------------------------------------------------------------------


def test_review_saves_status_note_reviewer_and_time_without_changing_snapshot(app, client):
    _seed_answers(app)
    _login(client)
    log = _log_for(course_name="مبانی برنامه‌نویسی")
    snapshot = (log.metrics_snapshot, log.matched_rules, log.explanation, log.level)
    response = client.post(
        f"/admin/decisions/{log.id}/review",
        data={
            "review_status": "ACCEPTED",
            "review_note": "با استاد جلسه هماهنگ شد.",
            "next": f"/admin/decisions/{log.id}",
        },
    )
    assert response.status_code == 302
    db.session.refresh(log)
    assert log.review_status == "ACCEPTED"
    assert log.review_note == "با استاد جلسه هماهنگ شد."
    assert log.reviewed_at is not None
    assert log.reviewed_by_admin_id is not None
    assert (log.metrics_snapshot, log.matched_rules, log.explanation, log.level) == snapshot

    html = client.get(f"/admin/decisions/{log.id}").get_data(as_text=True)
    assert "بررسی‌شده توسط مدیر سیستم در" in html
    assert re.search(r"data-review-meta.*?[0-9]{4}/[0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2}", html, re.S)
    assert "با استاد جلسه هماهنگ شد." in html
    assert "پذیرفته شد" in html
    # Live filters reflect the new review status.
    pending = client.get("/admin/decisions?review_status=PENDING").get_data(as_text=True)
    assert len(_rows(pending)) == 6
    accepted = client.get("/admin/decisions?review_status=ACCEPTED").get_data(as_text=True)
    assert len(_rows(accepted)) == 1
    assert "مبانی برنامه‌نویسی" in accepted

    # Back to waiting clears the reviewer and time again.
    client.post(
        f"/admin/decisions/{log.id}/review",
        data={"review_status": "PENDING", "review_note": "", "next": f"/admin/decisions/{log.id}"},
    )
    db.session.refresh(log)
    assert log.reviewed_at is None
    assert log.reviewed_by_admin_id is None
    assert log.review_note is None

    # Validation errors flash and leave the review untouched.
    too_long = client.post(
        f"/admin/decisions/{log.id}/review",
        data={"review_status": "DISMISSED", "review_note": "x" * 501},
        follow_redirects=True,
    )
    assert too_long.status_code == 200
    assert "یادداشت بررسی حداکثر 500 نویسه" in too_long.get_data(as_text=True)
    db.session.refresh(log)
    assert log.review_status == "PENDING"


def test_dashboard_pending_tile_links_to_pending_filter(app, client):
    _seed_answers(app)
    _login(client)
    html = client.get("/admin").get_data(as_text=True)
    match = re.search(
        r'<a [^>]*data-stat-tile="pending_recommendations"[^>]*>.*?data-stat-value[^>]*>(.*?)<',
        html,
        re.S,
    )
    assert match, "pending tile missing"
    assert match.group(1).strip() == "7"
    tile = re.search(
        r'<a [^>]*data-stat-tile="pending_recommendations"[^>]*', html
    ).group(0)
    assert 'href="/admin/decisions?review_status=PENDING"' in tile
    log = _log_for(course_name="مبانی برنامه‌نویسی")
    client.post(
        f"/admin/decisions/{log.id}/review",
        data={"review_status": "DISMISSED", "review_note": ""},
    )
    html = client.get("/admin").get_data(as_text=True)
    match = re.search(
        r'data-stat-tile="pending_recommendations".*?data-stat-value[^>]*>(.*?)<',
        html,
        re.S,
    )
    assert match.group(1).strip() == "6"


def test_report_detail_pages_show_the_latest_recommendation_card(app, client):
    _seed_answers(app)
    _login(client)
    professor = db.session.query(Professors).filter_by(personnel_code="9001").one()
    log = _log_for(professor_code="9001")
    html = client.get(f"/admin/reports/professors/{professor.id}").get_data(as_text=True)
    assert "آخرین پیشنهاد تصمیم‌یار" in html
    assert f'href="/admin/decisions/{log.id}"' in html
    assert log.primary_recommendation in html

    class_log = _log_for(course_name="آمار و احتمال")
    html = client.get(
        f"/admin/reports/classes/{class_log.class_evaluation_id}"
    ).get_data(as_text=True)
    assert "آخرین پیشنهاد تصمیم‌یار" in html
    assert f'href="/admin/decisions/{class_log.id}"' in html

    # A professor without any recommendation shows no card.
    silent = db.session.query(Professors).filter_by(personnel_code="9004").one()
    html = client.get(f"/admin/reports/professors/{silent.id}").get_data(as_text=True)
    assert "آخرین پیشنهاد تصمیم‌یار" not in html


# ---------------------------------------------------------------------------
# Demo data: one run with the expected mix of levels, repeatable
# ---------------------------------------------------------------------------


def test_demo_answers_create_one_run_with_attention_excellent_and_insufficient(app):
    _seed_answers(app)
    runs = db.session.query(DecisionRun).all()
    assert len(runs) == 1
    run = runs[0]
    logs = db.session.query(RecommendationLog).filter_by(run_id=run.id).all()
    levels = {}
    for log in logs:
        levels.setdefault(log.level, []).append(decision_service.log_subject_label(log))
    assert set(levels) >= {"ATTENTION", "EXCELLENT", "INSUFFICIENT_DATA"}
    professor_levels = {}
    for log in logs:
        if log.subject_type == "PROFESSOR":
            professor = db.session.get(Professors, log.professor_id)
            professor_levels[professor.personnel_code] = log.level
    assert professor_levels == {
        "9001": "EXCELLENT",
        "9002": "INSUFFICIENT_DATA",
        "9003": "INSUFFICIENT_DATA",
    }
    assert levels["ATTENTION"] == ["آمار و احتمال · گروه 01 · حسین محمدی"]
    assert run.counts["skipped_no_data"] == 3

    # Repeating the command does not add a second run.
    _seed_answers(app)
    assert db.session.query(DecisionRun).count() == 1
    assert db.session.query(RecommendationLog).count() == len(logs)
