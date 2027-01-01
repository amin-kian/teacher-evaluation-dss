"""Professor result pages: own classes, visibility rule, charts and access."""

import json
import re
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    ClassEvaluations,
    ClassOfferings,
    Courses,
    Departments,
    Enrollments,
    Professors,
    Semesters,
    Students,
    Users,
)
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services import scoring
from app.services.semesters import parse_jalali_date
from app.utils.search import normalize_label
from app.utils.times import utc_now_naive
from config import TestingConfig

# A fixed naive-UTC moment inside every evaluation window created below.
NOW = datetime(2026, 4, 20, 9, 0)


@pytest.fixture(autouse=True)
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


def _login(client, code, password="Demo@1234"):
    response = client.post("/login", data={"code": code, "password": password})
    assert response.status_code == 302, response.get_data(as_text=True)[:200]


def _department():
    department = Departments(name=normalize_label("کامپیوتر"), code="COMP", is_active=True)
    db.session.add(department)
    db.session.flush()
    return department


def _professor(code="9001", first="علی", last="رضایی"):
    user = Users(
        username=code,
        password_hash=generate_password_hash("Demo@1234"),
        role="PROFESSOR",
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.flush()
    profile = Professors(
        user_id=user.id,
        personnel_code=code,
        first_name=first,
        last_name=last,
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def _student(code="7001", first="سارا", last="محمدی"):
    user = Users(
        username=code,
        password_hash=generate_password_hash("Demo@1234"),
        role="STUDENT",
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.flush()
    profile = Students(
        user_id=user.id,
        student_number=code,
        first_name=first,
        last_name=last,
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def _semester(*, active=True, title="نیم‌سال اول ۱۴۰۵-۱۴۰۶", start=(1405, 7, 1)):
    semester = Semesters(
        title=normalize_label(title),
        start_date=parse_jalali_date(*start),
        end_date=parse_jalali_date(1405, 11, 10),
        is_active=active,
    )
    db.session.add(semester)
    db.session.commit()
    return semester


def _offering(professor, semester, *, course_code="COMP101", class_code="01", name=None):
    department = db.session.query(Departments).filter_by(code="COMP").first() or _department()
    course = db.session.query(Courses).filter_by(course_code=course_code).first()
    if course is None:
        course = Courses(
            department_id=department.id,
            name=normalize_label(name or f"درس {course_code}"),
            course_code=course_code,
            is_active=True,
        )
        db.session.add(course)
        db.session.flush()
    offering = ClassOfferings(
        course_id=course.id,
        professor_id=professor.id,
        semester_id=semester.id,
        class_code=class_code,
        is_active=True,
    )
    db.session.add(offering)
    db.session.commit()
    return offering


def _enroll(offering, *students):
    for student in students:
        db.session.add(
            Enrollments(
                student_id=student.id,
                class_offering_id=offering.id,
                status="ACTIVE",
            )
        )
    db.session.commit()


def _question_set(questions=2):
    question_set = question_set_service.create_question_set(
        title="پرسش‌نامه ارزشیابی", version="نسخه ۱", description="توضیح"
    )
    for index in range(questions):
        question_set_service.add_question(
            question_set, text=f"سؤال شماره {index + 1} درباره تدریس"
        )
    question_set_service.publish_question_set(question_set)
    db.session.refresh(question_set)
    return question_set


def _answers(question_set_id, scores):
    """One option id per active question, chosen by the score asked for."""
    detail = question_set_service.question_set_detail(question_set_id)
    mapping = {}
    for (question, options), score in zip(
        [(question, options) for question, options in detail[1] if question.is_active],
        scores,
    ):
        mapping[question.id] = next(option.id for option in options if option.score == score)
    return mapping


def _evaluation(offering, question_set, *, state="open", moment=NOW):
    if state == "open":
        opens_at, closes_at = moment - timedelta(days=1), moment + timedelta(days=5)
    elif state == "scheduled":
        opens_at, closes_at = moment + timedelta(days=2), moment + timedelta(days=6)
    else:
        opens_at, closes_at = moment - timedelta(days=6), moment + timedelta(days=2)
    return evaluation_service.create_evaluation(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=opens_at,
        closes_at=closes_at,
    )


def _answer_by_service(evaluation, question_set, student, scores, moment=NOW):
    """Submit through the student service, the way a student does."""
    return evaluation_service.submit_evaluation(
        evaluation, student.id, _answers(question_set.id, scores), now=moment
    )


def _collect(evaluation, question_set, students, scores_per_student, moment=NOW):
    for student, scores in zip(students, scores_per_student):
        _answer_by_service(evaluation, question_set, student, scores, moment)


def _close(evaluation):
    evaluation_service.close_evaluation(evaluation)
    return evaluation



def _build(*, trend=False):
    """One professor with eligible, thin, open and scheduled classes.

    * A: closed, 4 submissions of [4, 4] → 4.00 (excellent), weight 4
    * B: closed, 3 submissions of [3, 3] → 3.00 (good), weight 3
    * C: closed, 2 submissions → hidden (anonymity message)
    * D: open, 3 submissions of [2, 2] → hidden (still open)
    * E: scheduled, no submissions → hidden (not started)
    Weighted score of the semester: (4×4 + 3×3) / 7 = 3.57.
    """
    professor = _professor()
    students = [_student(f"700{index}") for index in range(1, 5)]
    question_set = _question_set(questions=2)
    semester = _semester()
    moment = utc_now_naive()

    def class_offering(code, name, state="closed", scores=None):
        offering = _offering(professor, semester, course_code=code, name=name)
        _enroll(offering, *students)
        evaluation = _evaluation(offering, question_set, state=state, moment=moment)
        if scores:
            _collect(
                evaluation, question_set, students[: len(scores)], scores, moment
            )
        if state == "closed":
            _close(evaluation)
        return offering, evaluation

    a, a_eval = class_offering("COMP101", "مبانی برنامه‌نویسی", scores=[[4, 4]] * 4)
    b, b_eval = class_offering("COMP102", "ساختمان داده‌ها", scores=[[3, 3]] * 3)
    c, c_eval = class_offering("COMP103", "سیستم‌های عامل", scores=[[1, 1]] * 2)
    d, d_eval = class_offering(
        "COMP104", "شبکه‌های کامپیوتری", state="open", scores=[[2, 2]] * 3
    )
    e, e_eval = class_offering("COMP105", "پایگاه داده", state="scheduled")

    past = None
    if trend:
        past = _semester(
            active=False, title="نیم‌سال دوم ۱۴۰۴-۱۴۰۵", start=(1404, 6, 1)
        )
        for code, name in (("MATH101", "ریاضی عمومی ۱"), ("MATH102", "ریاضی عمومی ۲")):
            offering = _offering(professor, past, course_code=code, name=name)
            _enroll(offering, *students[:3])
            evaluation = _evaluation(offering, question_set, moment=moment)
            _collect(evaluation, question_set, students[:3], [[4, 4]] * 3, moment)
            _close(evaluation)
    return {
        "professor": professor,
        "students": students,
        "question_set": question_set,
        "semester": semester,
        "past": past,
        "a": a_eval,
        "b": b_eval,
        "c": c_eval,
        "d": d_eval,
        "e": e_eval,
        "offerings": {"a": a, "b": b, "c": c, "d": d, "e": e},
    }


def _payload(html, kind):
    """The JSON a chart canvas carries in its ``data-chart-payload``."""
    match = re.search(
        r'data-chart="%s"[^>]*data-chart-payload=\'([^\']*)\'' % kind, html
    )
    assert match, f"no «{kind}» chart canvas in the page"
    return json.loads(match.group(1))


# ---------------------------------------------------------------------------
# Navigation and the dashboard tile
# ---------------------------------------------------------------------------


def test_navigation_item_and_dashboard_tile_point_at_the_result_page(client):
    _build()
    _login(client, "9001")

    dashboard = client.get("/professor").get_data(as_text=True)
    assert 'href="/professor/results"' in dashboard
    assert "نتایج ارزشیابی" in dashboard
    assert "امتیاز ارزشیابی نیم‌سال فعال" in dashboard
    # The tile carries the weighted score of the active semester.
    assert "3.57" in dashboard

    page = client.get("/professor/classes").get_data(as_text=True)
    assert "نتایج ارزشیابی" in page


def test_dashboard_tile_shows_a_dash_while_nothing_is_eligible(client):
    professor = _professor()
    _login(client, "9001")
    assert professor.id
    dashboard = client.get("/professor").get_data(as_text=True)
    assert "امتیاز ارزشیابی نیم‌سال فعال" in dashboard
    assert "—" in dashboard


# ---------------------------------------------------------------------------
# /professor/results
# ---------------------------------------------------------------------------


def test_results_page_scores_own_classes_and_explains_every_hidden_one(client):
    data = _build()
    _login(client, "9001")

    html = client.get("/professor/results").get_data(as_text=True)

    # (4×4 + 3×3) / 7 = 3.57, band خوب.
    assert 'data-overall-score>3.57' in html
    assert "خوب" in html
    assert "data-eligible-submissions>7<" in html
    assert "data-eligible-classes>2<" in html

    # Counts of every class, whatever its state.
    for count in ("4 از 4 دانشجو", "3 از 4 دانشجو", "2 از 4 دانشجو", "0 از 4 دانشجو"):
        assert count in html

    # The three hidden reasons, one per situation.
    assert scoring.HIDDEN_SUMMARY_OPEN in html
    assert scoring.HIDDEN_SUMMARY_SCHEDULED in html
    assert "دست‌کم 3 پاسخ لازم است (اکنون 2)" in html

    # Only the eligible classes show an average: 4.00 and 3.00, never 2.00, 1.00.
    assert "4.00" in html
    assert "3.00" in html
    assert "2.00" not in html
    assert "1.00" not in html

    # Each row links to its own result page, and the state badges are there.
    for key in ("a", "b", "c", "d", "e"):
        assert f"/professor/results/{data[key].id}" in html
    assert "زمان‌بندی‌شده" in html
    assert "باز" in html
    assert "بسته‌شده" in html


def test_results_page_never_shows_another_professors_class(client):
    _build()
    other = _professor("9002", "مریم", "کریمی")
    _login(client, other.personnel_code)
    html = client.get("/professor/results").get_data(as_text=True)
    assert "مبانی برنامه‌نویسی" not in html
    assert "کلاس پیدا شد" in html
    assert "نتیجه‌ای برای نمایش نیست" in html



def test_all_semesters_hides_the_single_score_and_search_filters_rows(client):
    data = _build(trend=True)
    _login(client, "9001")

    everything = client.get(
        "/professor/results", query_string={"semester": "all"}
    ).get_data(as_text=True)
    assert "data-overall-score" not in everything
    assert "data-score-summary" not in everything
    # Both semesters are listed and the trend chart has its two bars.
    assert data["past"].title in everything
    assert data["semester"].title in everything
    assert 'data-chart="trend"' in everything
    payload = _payload(everything, "trend")
    assert payload["labels"] == [data["semester"].title, data["past"].title]
    assert payload["values"] == [3.57, 4.0]

    searched = client.get(
        "/professor/results", query_string={"q": "COMP103"}
    ).get_data(as_text=True)
    assert "سیستم‌های عامل" in searched
    assert "مبانی برنامه‌نویسی" not in searched

    by_group = client.get(
        "/professor/results", query_string={"q": "01", "semester": "all"}
    ).get_data(as_text=True)
    assert "کلاس پیدا شد" in by_group

    partial = client.get(
        "/professor/results", query_string={"partial": "1"}
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial


def test_trend_chart_needs_two_semesters_with_eligible_classes(client):
    _build()
    _login(client, "9001")
    one_semester = client.get("/professor/results").get_data(as_text=True)
    assert "data-trend-chart" not in one_semester
    assert 'data-chart="trend"' not in one_semester


# ---------------------------------------------------------------------------
# /professor/results/<id>
# ---------------------------------------------------------------------------


def test_detail_page_tiles_charts_and_table_agree_with_the_engine(client):
    data = _build()
    _login(client, "9001")

    html = client.get(f"/professor/results/{data['a'].id}").get_data(as_text=True)
    detail = scoring.class_result(data["a"])

    assert detail["visible"] is True
    assert detail["average"] == Decimal("4.00")
    assert "4.00" in html
    assert "عالی" in html
    assert "4 از 4 دانشجو" in html
    assert "100%" in html
    assert data["semester"].title in html
    assert "بسته‌شده" in html
    assert "پایان مهلت پاسخ‌دهی" in html

    doughnut = _payload(html, "doughnut")
    assert doughnut["labels"] == ["ضعیف", "متوسط", "خوب", "عالی"]
    assert doughnut["counts"] == [row["count"] for row in detail["distribution"]]
    assert doughnut["percents"] == [row["percent"] for row in detail["distribution"]]
    assert doughnut["bands"] == ["weak", "average", "good", "excellent"]
    assert sum(doughnut["counts"]) == 8

    bars = _payload(html, "questions")
    assert bars["labels"] == ["1", "2"]
    assert bars["values"] == [4.0, 4.0]
    assert bars["titles"] == [question["text"] for question in detail["questions"]]
    assert bars["bands"] == ["excellent", "excellent"]
    # The questions table repeats every question text as the text alternative.
    for question in detail["questions"]:
        assert question["text"] in html

    # No student is identifiable anywhere in the page or the JSON.
    for student in data["students"]:
        assert student.student_number not in html
        assert student.first_name not in html


def test_detail_page_of_a_thin_or_open_class_shows_only_the_reason(client):
    data = _build()
    _login(client, "9001")

    thin = client.get(f"/professor/results/{data['c'].id}").get_data(as_text=True)
    thin_detail = scoring.class_result(data["c"])
    assert thin_detail["visible"] is False
    assert thin_detail["hidden_reason"] in thin
    assert "حداقل 3 پاسخ" in thin
    assert "اکنون 2 پاسخ ثبت شده است" in thin
    assert 'data-chart="' not in thin
    assert "data-chart-payload" not in thin
    assert "2 از 4 دانشجو" in thin
    # No average reached the page: 1.00 is the average of its two answers.
    assert "1.00" not in thin

    running = client.get(f"/professor/results/{data['d'].id}").get_data(as_text=True)
    assert scoring.HIDDEN_OPEN in running
    assert 'data-chart="' not in running
    assert "2.00" not in running

    waiting = client.get(f"/professor/results/{data['e'].id}").get_data(as_text=True)
    assert scoring.HIDDEN_SCHEDULED in waiting
    assert scoring.HIDDEN_OPEN not in waiting
    assert "0 از 4 دانشجو" in waiting


def test_detail_page_is_404_for_another_professor_and_403_for_other_roles(client):
    data = _build()
    other = _professor("9002", "مریم", "کریمی")
    _login(client, other.personnel_code)
    assert client.get(f"/professor/results/{data['a'].id}").status_code == 404

    client.post("/logout")
    admin = Users(
        username="admin",
        password_hash=generate_password_hash("admin123"),
        role="ADMIN",
        status="ACTIVE",
    )
    db.session.add(admin)
    db.session.commit()
    _login(client, "admin", "admin123")
    assert client.get(f"/professor/results/{data['a'].id}").status_code == 403
    assert client.get("/professor/results").status_code == 403

    client.post("/logout")
    _login(client, data["students"][0].student_number)
    assert client.get(f"/professor/results/{data['a'].id}").status_code == 403
    assert client.get("/professor/results").status_code == 403

    client.post("/logout")
    anonymous = client.get("/professor/results")
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]
    assert client.get(f"/professor/results/{data['a'].id}").status_code == 302



# ---------------------------------------------------------------------------
# Charts: local asset, no external URL, aggregates only
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent


def test_no_template_loads_an_external_url():
    templates = sorted((ROOT / "app" / "templates").rglob("*.html"))
    assert templates
    offenders = []
    for path in templates:
        text = path.read_text(encoding="utf-8")
        for needle in ("http://", "https://", "//cdn", "unpkg.com", "jsdelivr"):
            if needle in text:
                offenders.append(f"{path.relative_to(ROOT)}: {needle}")
    assert not offenders, offenders


def test_chartjs_is_vendored_and_served_from_static(client):
    vendor = ROOT / "app" / "static" / "vendor" / "chart.umd.min.js"
    assert vendor.exists()
    assert vendor.stat().st_size > 100_000
    head = vendor.read_text(encoding="utf-8")[:400]
    assert "Chart.js" in head
    response = client.get("/static/vendor/chart.umd.min.js")
    assert response.status_code == 200
    chart_script = (ROOT / "app" / "static" / "js" / "results_charts.js").read_text(
        encoding="utf-8"
    )
    assert "data-chart-payload" in chart_script
    assert "http://" not in chart_script and "https://" not in chart_script


def test_chart_payloads_carry_aggregates_only(client):
    data = _build()
    _login(client, "9001")
    html = client.get(f"/professor/results/{data['a'].id}").get_data(as_text=True)

    for kind in ("doughnut", "questions"):
        payload = _payload(html, kind)
        assert set(payload) <= {
            "labels",
            "bands",
            "counts",
            "percents",
            "scores",
            "titles",
            "values",
            "texts",
        }
        blob = json.dumps(payload, ensure_ascii=False)
        for student in data["students"]:
            assert student.student_number not in blob
            assert student.id != 0
            assert f'"student' not in blob
        assert "submission" not in blob

    # A hidden class ships no payload at all.
    thin = client.get(f"/professor/results/{data['e'].id}").get_data(as_text=True)
    assert "data-chart-payload" not in thin

