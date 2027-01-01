"""Administrator report pages, detail views, CSV exports and print view.

Every number is built through the real submission service with controlled
answers and asserted against the scoring engine and against exact values, so a
tampered template or a second computation path fails here.
"""

import csv
import io
import json
import re
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote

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
from app.services import reports as report_service
from app.services import scoring
from app.services.semesters import parse_jalali_date
from app.utils.search import normalize_label
from app.utils.times import utc_now_naive
from config import TestingConfig

# Controlled dataset (active semester, unless stated otherwise):
#   COMP / A «علی رضایی»      COMP101 closed  4×[4,4] → 4.00, weight 4
#   COMP / B «مریم کریمی»     COMP102 closed  5×[4,4] → 4.00, weight 5
#   COMP / B «مریم کریمی»     COMP103 closed  5×[4,4] → 4.00, weight 5
#   COMP / F «=SUM(A1) تست»   COMP104 closed  3×[3,3] → 3.00, weight 3
#   COMP / G «سارا احمدی»     COMP105 closed  3×[4,4] → 4.00, weight 3
#   MATH / G «سارا احمدی»     MATH101 closed  3×[2,2] → 2.00, weight 3
#   MATH / D «زهرا نوری»      MATH102 closed  3×[2,2] → 2.00, weight 3
#   MATH / C «حسین محمدی»     MATH103 closed  2×[1,1] → hidden (fewer than 3)
#   MATH / C «حسین محمدی»     MATH104 open    3×[1,1] → hidden (still open)
#   MATH / C «حسین محمدی»     MATH105 scheduled (class code 07) → hidden
#   past / B «مریم کریمی»     COMP201/COMP202 closed 3×[1,1] each → 1.00 each
#
# Active-semester aggregates:
#   overview average = 89/26 = 3.42 (excellent), eligible responses 26,
#   eligible classes 7, hidden classes 3 (1 few / 1 open / 1 scheduled),
#   distribution counts [0, 12, 6, 34] → [0, 23, 12, 65],
#   question averages [3.42, 3.42],
#   department averages COMP 3.85, MATH 2.00,
#   participation = 31/60 → 52%.
# Ranking: B 4.00 r1 (10), A 4.00 r1 (4), G 3.00 r3 (6), F 3.00 r3 (3),
#          D 2.00 r5 (3), C unranked (no eligible class).

EXPECTED_PROFESSOR_HEADERS = [
    "رتبه",
    "نام استاد",
    "کد پرسنلی",
    "امتیاز وزنی",
    "رده",
    "کلاس‌های واجد شرایط",
    "تعداد پاسخ‌ها",
    "نمونه کم",
    "وضعیت",
]
EXPECTED_CLASS_HEADERS = [
    "درس",
    "کد درس",
    "گروه",
    "استاد",
    "نیم‌سال",
    "وضعیت ارزشیابی",
    "تعداد پاسخ‌ها",
    "تعداد دانشجویان",
    "درصد مشارکت",
    "میانگین",
    "رده",
    "توضیح",
]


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


def _admin():
    user = Users(
        username="admin",
        password_hash=generate_password_hash("admin123"),
        role="ADMIN",
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.commit()
    return user


def _login(client, code="admin", password="admin123"):
    response = client.post("/login", data={"code": code, "password": password})
    assert response.status_code == 302, response.get_data(as_text=True)[:200]


def _department(code, name):
    department = Departments(name=normalize_label(name), code=code, is_active=True)
    db.session.add(department)
    db.session.commit()
    return department


def _professor(code, first, last):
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


def _student(code):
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
        first_name="نگار",
        last_name="آزمون",
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def _semester(*, active, title, start):
    semester = Semesters(
        title=normalize_label(title),
        start_date=parse_jalali_date(*start),
        end_date=parse_jalali_date(start[0], 11, 10),
        is_active=active,
    )
    db.session.add(semester)
    db.session.commit()
    return semester


def _question_set():
    question_set = question_set_service.create_question_set(
        title="پرسش‌نامه گزارش‌ها", version="نسخه ۱", description="توضیح"
    )
    for text in ("کیفیت تدریس", "رضایت از کلاس"):
        question_set_service.add_question(question_set, text=text)
    question_set_service.publish_question_set(question_set)
    db.session.refresh(question_set)
    return question_set


def _course(department, course_code, name):
    course = (
        db.session.query(Courses).filter_by(course_code=course_code).first()
    )
    if course is None:
        course = Courses(
            department_id=department.id,
            name=normalize_label(name),
            course_code=course_code,
            is_active=True,
        )
        db.session.add(course)
        db.session.commit()
    return course


def _offering(department, professor, semester, course_code, name, class_code="01"):
    course = _course(department, course_code, name)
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


def _answers(question_set_id, scores):
    detail = question_set_service.question_set_detail(question_set_id)
    active = [(question, options) for question, options in detail[1] if question.is_active]
    mapping = {}
    for (question, options), score in zip(active, scores):
        mapping[question.id] = next(option.id for option in options if option.score == score)
    return mapping


def _evaluation(offering, question_set, *, state, moment):
    if state == "open":
        opens_at, closes_at = moment - timedelta(days=1), moment + timedelta(days=5)
    elif state == "scheduled":
        opens_at, closes_at = moment + timedelta(days=2), moment + timedelta(days=6)
    else:
        opens_at, closes_at = moment - timedelta(days=3), moment + timedelta(days=3)
    return evaluation_service.create_evaluation(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=opens_at,
        closes_at=closes_at,
    )


def _add_class(
    department,
    professor,
    semester,
    students,
    question_set,
    *,
    course_code,
    name,
    state="closed",
    scores=(),
    class_code="01",
    moment=None,
):
    offering = _offering(
        department, professor, semester, course_code, name, class_code=class_code
    )
    for student in students:
        db.session.add(
            Enrollments(
                student_id=student.id,
                class_offering_id=offering.id,
                status="ACTIVE",
            )
        )
    db.session.commit()
    evaluation = _evaluation(offering, question_set, state=state, moment=moment)
    for index, sheet in enumerate(scores):
        evaluation_service.submit_evaluation(
            evaluation,
            students[index].id,
            _answers(question_set.id, sheet),
            now=moment,
        )
    if state == "closed":
        evaluation_service.close_evaluation(evaluation)
    return offering, evaluation


def _build():
    moment = utc_now_naive()
    admin = _admin()
    comp = _department("COMP", "کامپیوتر")
    math = _department("MATH", "ریاضی")
    active = _semester(active=True, title="نیم‌سال اول ۱۴۰۵-۱۴۰۶", start=(1405, 7, 1))
    past = _semester(active=False, title="نیم‌سال دوم ۱۴۰۴-۱۴۰۵", start=(1404, 6, 1))
    question_set = _question_set()
    students = [_student(f"700{index}") for index in range(1, 7)]

    a = _professor("9001", "علی", "رضایی")
    b = _professor("9002", "مریم", "کریمی")
    d = _professor("9003", "زهرا", "نوری")
    c = _professor("9004", "حسین", "محمدی")
    formula = _professor("9005", "=SUM(A1)", "تست")
    g = _professor("9006", "سارا", "احمدی")

    evaluations = {}

    def add(key, department, professor, course_code, name, **kwargs):
        kwargs.setdefault("moment", moment)
        offering, evaluation = _add_class(
            department,
            professor,
            kwargs.pop("semester", active),
            students,
            question_set,
            course_code=course_code,
            name=name,
            **kwargs,
        )
        evaluations[key] = evaluation
        return offering, evaluation

    add("a_comp", comp, a, "COMP101", "مبانی برنامه‌نویسی", scores=[[4, 4]] * 4)
    add("b_comp1", comp, b, "COMP102", "ساختمان داده‌ها", scores=[[4, 4]] * 5)
    add("b_comp2", comp, b, "COMP103", "الگوریتم‌ها", scores=[[4, 4]] * 5)
    add("formula_comp", comp, formula, "COMP104", "مدارهای منطقی", scores=[[3, 3]] * 3)
    add("g_comp", comp, g, "COMP105", "شبکه‌های کامپیوتری", scores=[[4, 4]] * 3)
    add("g_math", math, g, "MATH101", "ریاضی عمومی ۱", scores=[[2, 2]] * 3)
    add("d_math", math, d, "MATH102", "ریاضی عمومی ۲", scores=[[2, 2]] * 3)
    add("c_few", math, c, "MATH103", "آمار و احتمال", scores=[[1, 1]] * 2)
    add(
        "c_open",
        math,
        c,
        "MATH104",
        "معادلات دیفرانسیل",
        state="open",
        scores=[[1, 1]] * 3,
        class_code="07",
    )
    add("c_scheduled", math, c, "MATH105", "جبر خطی", state="scheduled")
    add(
        "b_past1",
        comp,
        b,
        "COMP201",
        "ساختمان داده‌های پیشرفته",
        semester=past,
        scores=[[1, 1]] * 3,
    )
    add(
        "b_past2",
        comp,
        b,
        "COMP202",
        "طراحی الگوریتم",
        semester=past,
        scores=[[1, 1]] * 3,
    )
    return {
        "moment": moment,
        "admin": admin,
        "comp": comp,
        "math": math,
        "active": active,
        "past": past,
        "question_set": question_set,
        "students": students,
        "professors": {
            "a": a,
            "b": b,
            "c": c,
            "d": d,
            "formula": formula,
            "g": g,
        },
        "evaluations": evaluations,
    }


def _payload(html, kind):
    match = re.search(
        r'data-chart="%s"[^>]*data-chart-payload=\'([^\']*)\'' % kind, html
    )
    assert match, f"no «{kind}» chart canvas in the page"
    return json.loads(match.group(1))


def _rows(html):
    body = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    assert body, "no table body in the page"
    return re.findall(r"<tr\b.*?</tr>", body.group(1), re.S)


def _row_text(row):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", row)).strip()


def _csv(response):
    assert response.status_code == 200
    assert response.data[:3] == b"\xef\xbb\xbf", "missing UTF-8 BOM"
    text = response.data.decode("utf-8-sig")
    assert "\r\n" in text, "CSV must use CRLF line endings"
    return list(csv.reader(io.StringIO(text)))


def _payloads(html):
    return [
        json.loads(value)
        for value in re.findall(r"data-chart-payload='([^']*)'", html)
    ]


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


def test_overview_renders_exact_engine_numbers_tiles_and_charts(client, app):
    data = _build()
    _login(client)
    html = client.get("/admin/reports").get_data(as_text=True)

    overview = scoring.semester_overview(semester_id=data["active"].id)
    assert overview["average"] == Decimal("3.42")
    assert overview["eligible_responses"] == 26
    assert overview["eligible_classes"] == 7
    assert overview["hidden_classes"] == 3
    assert overview["hidden_by_reason"] == {
        scoring.REASON_FEW: 1,
        scoring.REASON_OPEN: 1,
        scoring.REASON_SCHEDULED: 1,
    }
    assert overview["participation_rate"] == 52
    assert [row["count"] for row in overview["distribution"]] == [0, 12, 6, 34]
    assert [row["percent"] for row in overview["distribution"]] == [0, 23, 12, 65]
    assert [row["average"] for row in overview["questions"]] == [
        Decimal("3.42"),
        Decimal("3.42"),
    ]
    assert {row["name"]: row["average"] for row in overview["departments"]} == {
        normalize_label("کامپیوتر"): Decimal("3.85"),
        normalize_label("ریاضی"): Decimal("2.00"),
    }

    # Tiles print the same numbers.
    assert 'data-stat-tile="overview_average"' in html
    assert "3.42" in html
    assert "عالی" in html
    assert 'data-stat-tile="eligible_responses"' in html
    assert ">26<" in html
    assert 'data-stat-tile="eligible_classes"' in html
    assert 'data-stat-tile="hidden_classes"' in html
    assert "52%" in html
    # Hidden reasons breakdown with the three counters.
    for key, label in (
        (scoring.REASON_FEW, scoring.REASON_LABELS[scoring.REASON_FEW]),
        (scoring.REASON_OPEN, scoring.REASON_LABELS[scoring.REASON_OPEN]),
        (scoring.REASON_SCHEDULED, scoring.REASON_LABELS[scoring.REASON_SCHEDULED]),
    ):
        assert f'data-hidden-reason="{key}"' in html
        assert label in html

    # Three charts with payloads equal to the engine's aggregates.
    doughnut = _payload(html, "doughnut")
    assert doughnut["counts"] == [0, 12, 6, 34]
    assert doughnut["percents"] == [0, 23, 12, 65]
    assert doughnut["labels"] == ["ضعیف", "متوسط", "خوب", "عالی"]
    departments = _payload(html, "departments")
    assert departments["values"] == [3.85, 2.0]
    assert departments["labels"] == [normalize_label("کامپیوتر"), normalize_label("ریاضی")]
    weakest = _payload(html, "weakest")
    assert weakest["values"] == [3.42, 3.42]
    assert weakest["titles"] == ["کیفیت تدریس", "رضایت از کلاس"]
    assert weakest["labels"] == ["1", "2"]

    # The all-questions table lists every question with its average.
    for question in overview["questions"]:
        assert question["text"] in html
    assert "کیفیت تدریس" in html and "رضایت از کلاس" in html

    # Nothing identifying a student anywhere.
    for student in data["students"]:
        assert student.student_number not in html
        assert student.first_name not in html
    for payload in _payloads(html):
        blob = json.dumps(payload, ensure_ascii=False)
        for student in data["students"]:
            assert student.student_number not in blob
            assert "student" not in blob
            assert "submission" not in blob


def test_overview_filters_recompute_and_show_a_friendly_empty_state(client, app):
    data = _build()
    _login(client)
    only_math = client.get(
        "/admin/reports", query_string={"department": data["math"].id}
    ).get_data(as_text=True)
    assert "2.00" in only_math
    assert "3.85" not in only_math
    # Only the MATH classes are in scope: 3 eligible and 3 hidden.
    assert 'data-stat-tile="eligible_classes"' in only_math
    assert 'data-stat-tile="hidden_classes"' in only_math

    past = client.get(
        "/admin/reports", query_string={"semester": data["past"].id}
    ).get_data(as_text=True)
    assert "1.00" in past
    assert "3.85" not in past

    partial = client.get(
        "/admin/reports", query_string={"partial": "1", "semester": "all"}
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial

    # No active semester selected and nothing eligible in a fresh scope: build
    # an empty department with one hidden class.
    art = _department("ART", "هنر")
    offering = _offering(art, data["professors"]["c"], data["active"], "ART101", "نقاشی")
    evaluation = _evaluation(
        offering, data["question_set"], state="open", moment=data["moment"]
    )
    assert evaluation.id
    empty = client.get(
        "/admin/reports", query_string={"department": art.id}
    ).get_data(as_text=True)
    assert "هنوز نتیجه‌ای برای نمایش نیست" in empty
    assert 'data-chart="' not in empty
    assert "data-chart-payload" not in empty
    assert 'data-hidden-reason="open"' in empty
    # The open class has no submission, so no average can leak either way.
    assert "2.00" not in empty
    assert "1.00" not in empty


def test_overview_only_hidden_classes_never_show_numbers(client, app):
    _admin()
    comp = _department("COMP", "کامپیوتر")
    active = _semester(active=True, title="نیم‌سال اول ۱۴۰۵-۱۴۰۶", start=(1405, 7, 1))
    question_set = _question_set()
    students = [_student(f"700{index}") for index in range(1, 6)]
    professor = _professor("9001", "علی", "رضایی")
    moment = utc_now_naive()
    _add_class(
        comp, professor, active, students, question_set,
        course_code="COMP101", name="درس پنهان",
        scores=[[1, 1]] * 2, moment=moment,
    )
    _add_class(
        comp, professor, active, students, question_set,
        course_code="COMP102", name="درس باز",
        state="open", scores=[[1, 1]] * 3, moment=moment,
    )
    _login(client)
    html = client.get("/admin/reports").get_data(as_text=True)
    assert "هنوز نتیجه‌ای برای نمایش نیست" in html
    assert 'data-chart="' not in html
    assert "data-chart-payload" not in html
    # Neither the closed two-answer average (1.00) nor the open one leaks.
    assert "1.00" not in html
    assert "2.00" not in html
    assert 'data-hidden-reason="few"' in html
    assert 'data-hidden-reason="open"' in html
    assert scoring.REASON_LABELS[scoring.REASON_FEW] in html


# ---------------------------------------------------------------------------
# Professor comparison
# ---------------------------------------------------------------------------


def test_professor_ranking_page_shows_ties_low_sample_and_unranked_last(client, app):
    data = _build()
    _login(client)
    html = client.get("/admin/reports/professors").get_data(as_text=True)
    ranking = scoring.professor_ranking(semester_id=data["active"].id)
    assert [row["personnel_code"] for row in ranking] == [
        "9002", "9001", "9006", "9005", "9003", "9004"
    ]
    assert [row["rank"] for row in ranking] == [1, 1, 3, 3, 5, None]
    assert [row["average"] for row in ranking[:5]] == [
        Decimal("4.00"), Decimal("4.00"), Decimal("3.00"), Decimal("3.00"), Decimal("2.00")
    ]
    assert [(row["low_sample"]) for row in ranking] == [False, True, True, True, True, False]

    rows = _rows(html)
    assert len(rows) == 6
    # Tie order: more responses first, equal displayed scores share rank 1.
    first, second, third, fourth, fifth, sixth = rows
    assert "مریم کریمی" in _row_text(first) and "4.00" in _row_text(first)
    assert "علی رضایی" in _row_text(second) and "4.00" in _row_text(second)
    assert "سارا احمدی" in _row_text(third) and "3.00" in _row_text(third)
    assert "=SUM(A1) تست" in _row_text(fourth) and "3.00" in _row_text(fourth)
    assert "زهرا نوری" in _row_text(fifth) and "2.00" in _row_text(fifth)
    assert "حسین محمدی" in _row_text(sixth)

    # Rank badges 1, 1, 3, 3, 5 and «—» plus the reason for the unranked row.
    rank_badges = re.findall(
        r'data-mobile="check"[^>]*>.*?<span class="badge[^"]*">([^<]+)</span>',
        html,
        re.S,
    )
    assert rank_badges == ["1", "1", "3", "3", "5", "—"]
    assert ">4.00<" in html or ">4.00</bdi>" in html
    assert 'data-weight-score>4.00<' in html
    assert 'data-weight-score>3.00<' in html
    assert 'data-weight-score>2.00<' in html
    assert 'data-weight-score>—<' in html
    assert scoring.UNRANKED_REASON in html
    assert "نمونه کم" in html
    assert report_service.RANKING_EXPLANATION in html

    # The low-sample badge appears on the 4 flagged professors, not on B.
    assert html.count("نمونه کم") == 4
    assert "نمونه کم" not in _row_text(first)

    # The ranking chart has the top 15 weighted scores: rank labels, full names
    # in titles, fixed 1–4 handled by the renderer and one accent colour.
    chart = _payload(html, "ranking")
    assert chart["labels"] == ["1", "1", "3", "3", "5"]
    assert chart["titles"] == [
        "مریم کریمی",
        "علی رضایی",
        "سارا احمدی",
        "=SUM(A1) تست",
        "زهرا نوری",
    ]
    assert chart["values"] == [4.0, 4.0, 3.0, 3.0, 2.0]

    # Every row links to the professor report with the list state.
    hrefs = re.findall(r'<a class="row-link"[^>]*href="([^"]+)"', html)
    assert len(hrefs) == 6
    for href in hrefs:
        assert href.startswith("/admin/reports/professors/")
        assert "next=/admin/reports/professors" in href.replace("&amp;", "&")

    # No student data or hidden number in this page or its JSON.
    for student in data["students"]:
        assert student.student_number not in html
    for payload in _payloads(html):
        assert "student" not in json.dumps(payload, ensure_ascii=False)
    assert "1.00" not in html


def test_professor_filters_search_sort_and_department_recompute(client, app):
    data = _build()
    _login(client)

    # Search by professor name.
    searched = client.get(
        "/admin/reports/professors", query_string={"q": "کریمی"}
    ).get_data(as_text=True)
    assert len(_rows(searched)) == 1
    assert "مریم کریمی" in _row_text(_rows(searched)[0])
    assert "علی رضایی" not in searched

    # Search by personnel code works too.
    by_code = client.get(
        "/admin/reports/professors", query_string={"q": "9003"}
    ).get_data(as_text=True)
    assert "زهرا نوری" in by_code
    assert "مریم کریمی" not in by_code

    # Sort by name: same ranking rows, ordered alphabetically by name.
    by_name = client.get(
        "/admin/reports/professors", query_string={"sort": "name"}
    ).get_data(as_text=True)
    names = [
        re.sub(r"<[^>]+>", "", match).strip()
        for match in re.findall(
            r'<a class="row-link"[^>]*>(.*?)</a>', by_name, re.S
        )
    ]
    assert names == sorted(names)
    assert set(names) == {
        "علی رضایی",
        "مریم کریمی",
        "زهرا نوری",
        "حسین محمدی",
        "=SUM(A1) تست",
        "سارا احمدی",
    }

    # Sort by responses: most eligible responses first.
    by_responses = client.get(
        "/admin/reports/professors", query_string={"sort": "responses"}
    ).get_data(as_text=True)
    response_names = [
        re.sub(r"<[^>]+>", "", match).strip()
        for match in re.findall(
            r'<a class="row-link"[^>]*>(.*?)</a>', by_responses, re.S
        )
    ]
    assert response_names[:5] == [
        "مریم کریمی",
        "سارا احمدی",
        "علی رضایی",
        "=SUM(A1) تست",
        "زهرا نوری",
    ]
    assert response_names[5] == "حسین محمدی"

    # Department filter recomputes each professor's score from that department.
    math_page = client.get(
        "/admin/reports/professors", query_string={"department": data["math"].id}
    ).get_data(as_text=True)
    math_ranking = scoring.professor_ranking(
        semester_id=data["active"].id, department_id=data["math"].id
    )
    assert [row["personnel_code"] for row in math_ranking] == [
        "9003", "9006", "9004"
    ]
    assert [row["average"] for row in math_ranking] == [
        Decimal("2.00"), Decimal("2.00"), None
    ]
    assert [row["rank"] for row in math_ranking] == [1, 1, None]
    math_rows = _rows(math_page)
    assert len(math_rows) == 3
    # G is 3.00 overall but 2.00 inside MATH; D was rank 5 overall and is rank 1.
    assert "2.00" in _row_text(math_rows[0])
    assert "3.00" not in math_page
    assert "مریم کریمی" not in math_page

    comp_page = client.get(
        "/admin/reports/professors", query_string={"department": data["comp"].id}
    ).get_data(as_text=True)
    assert "4.00" in comp_page
    assert "مریم کریمی" in comp_page
    assert "حسین محمدی" not in comp_page  # only MATH classes
    # G is 4.00 inside COMP; its MATH-only 2.00 must not appear in this scope.
    assert "2.00" not in comp_page

    # Semester filter: past semester only has B with 1.00; «all» re-weights B.
    past_page = client.get(
        "/admin/reports/professors", query_string={"semester": data["past"].id}
    ).get_data(as_text=True)
    assert len(_rows(past_page)) == 1
    assert "مریم کریمی" in _row_text(_rows(past_page)[0])
    assert "1.00" in past_page
    assert "علی رضایی" not in past_page

    all_page = client.get(
        "/admin/reports/professors", query_string={"semester": "all"}
    ).get_data(as_text=True)
    all_ranking = {
        row["personnel_code"]: row for row in scoring.professor_ranking(semester_id="all")
    }
    # B: (4.00×10 + 1.00×6) / 16 = 46/16 = 2.875 → 2.88 half-up.
    assert all_ranking["9002"]["average"] == Decimal("2.88")
    assert "2.88" in all_page

    partial = client.get(
        "/admin/reports/professors",
        query_string={"partial": "1", "department": data["math"].id},
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial

    # Empty state for a search with no match.
    none = client.get(
        "/admin/reports/professors", query_string={"q": "ناموجود"}
    ).get_data(as_text=True)
    assert "استادی پیدا نشد" in none


# ---------------------------------------------------------------------------
# Class report
# ---------------------------------------------------------------------------


def test_class_report_lists_every_evaluation_with_average_or_reason(client, app):
    data = _build()
    _login(client)
    html = client.get("/admin/reports/classes").get_data(as_text=True)
    rows = scoring.class_report_rows(semester_id=data["active"].id)
    assert len(rows) == 10
    assert len(_rows(html)) == 10

    visible = [row for row in rows if row["visible"]]
    hidden = [row for row in rows if not row["visible"]]
    assert len(visible) == 7
    assert len(hidden) == 3
    assert {row["hidden_key"] for row in hidden} == {
        scoring.REASON_FEW,
        scoring.REASON_OPEN,
        scoring.REASON_SCHEDULED,
    }
    for row in visible:
        assert row["average"] is not None
        assert row["band_label"]
    for row in hidden:
        assert row["average"] is None
        assert row["hidden_reason"]
        assert row["hidden_summary"]

    # Titles are course names; rows link to the admin class detail.
    for row in rows:
        assert row["course_name"] in html
    hrefs = re.findall(r'<a class="row-link"[^>]*href="([^"]+)"', html)
    assert len(hrefs) == 10
    for href in hrefs:
        assert href.startswith("/admin/reports/classes/")
        assert "next=/admin/reports/classes" in href.replace("&amp;", "&")

    # Eligible rows show the average + band badge; hidden rows show the state
    # badge and the reason text with no average.
    assert "4.00" in html
    assert "عالی" in html
    assert "خوب" in html
    assert "بسته‌شده" in html
    assert "باز" in html
    assert "زمان‌بندی‌شده" in html
    assert scoring.HIDDEN_SUMMARY_OPEN in html
    assert scoring.HIDDEN_SUMMARY_SCHEDULED in html
    assert "دست‌کم 3 پاسخ لازم است (اکنون 2)" in html
    # Hidden answers were all score 1; their average (1.00) never appears.
    assert "1.00" not in html
    for student in data["students"]:
        assert student.student_number not in html
        assert student.first_name not in html


def test_class_report_filters_state_search_and_semester(client, app):
    data = _build()
    _login(client)

    def titles(html):
        return [
            re.sub(r"<[^>]+>", "", match).strip()
            for match in re.findall(r'<a class="row-link"[^>]*>(.*?)</a>', html, re.S)
        ]

    eligible = client.get(
        "/admin/reports/classes", query_string={"state": "eligible"}
    ).get_data(as_text=True)
    assert len(_rows(eligible)) == 7
    assert "آمار و احتمال" not in eligible

    few = client.get(
        "/admin/reports/classes", query_string={"state": "few"}
    ).get_data(as_text=True)
    assert titles(few) == ["آمار و احتمال"]
    assert "دست‌کم 3 پاسخ لازم است (اکنون 2)" in few
    assert "1.00" not in few

    open_page = client.get(
        "/admin/reports/classes", query_string={"state": "open"}
    ).get_data(as_text=True)
    assert titles(open_page) == ["معادلات دیفرانسیل"]
    assert scoring.HIDDEN_SUMMARY_OPEN in open_page
    assert "1.00" not in open_page

    scheduled = client.get(
        "/admin/reports/classes", query_string={"state": "scheduled"}
    ).get_data(as_text=True)
    assert titles(scheduled) == ["جبر خطی"]
    assert scoring.HIDDEN_SUMMARY_SCHEDULED in scheduled

    # Live search over course, professor and group.
    by_course = client.get(
        "/admin/reports/classes", query_string={"q": "COMP101"}
    ).get_data(as_text=True)
    assert titles(by_course) == ["مبانی برنامه‌نویسی"]

    by_professor = client.get(
        "/admin/reports/classes", query_string={"q": "کریمی"}
    ).get_data(as_text=True)
    assert len(_rows(by_professor)) == 2

    by_group = client.get(
        "/admin/reports/classes", query_string={"q": "07"}
    ).get_data(as_text=True)
    assert titles(by_group) == ["معادلات دیفرانسیل"]

    by_department = client.get(
        "/admin/reports/classes", query_string={"department": data["math"].id}
    ).get_data(as_text=True)
    assert len(_rows(by_department)) == 5

    by_semester = client.get(
        "/admin/reports/classes", query_string={"semester": data["past"].id}
    ).get_data(as_text=True)
    assert len(_rows(by_semester)) == 2

    partial = client.get(
        "/admin/reports/classes", query_string={"partial": "1", "state": "few"}
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial

    none = client.get(
        "/admin/reports/classes", query_string={"q": "ناموجود"}
    ).get_data(as_text=True)
    assert "کلاسی پیدا نشد" in none


# ---------------------------------------------------------------------------
# Detail views
# ---------------------------------------------------------------------------


def test_admin_professor_detail_reuses_the_result_partials(client, app):
    data = _build()
    professor = data["professors"]["b"]
    _login(client)
    html = client.get(f"/admin/reports/professors/{professor.id}").get_data(as_text=True)

    assert "مریم کریمی" in html
    assert 'data-professor-code' in html
    assert "9002" in html
    # Same summary and class list partials as the professor report page.
    assert 'data-score-summary' in html
    assert 'data-live-fragment' in html
    assert 'data-overall-score>4.00<' in html
    assert 'data-eligible-submissions>10<' in html
    assert 'data-eligible-classes>2<' in html
    # Two semesters with two eligible classes each → the trend chart renders.
    trend = _payload(html, "trend")
    assert trend["labels"] == [data["active"].title, data["past"].title]
    assert trend["values"] == [4.0, 1.0]

    # Class rows link to the administrator class detail, keeping the report URL.
    hrefs = re.findall(r'<a class="row-link"[^>]*href="([^"]+)"', html)
    assert len(hrefs) == 2
    for href in hrefs:
        assert href.startswith("/admin/reports/classes/")
        assert f"next=/admin/reports/professors/{professor.id}" in href.replace("&amp;", "&")

    # Semester filter with live partial refresh.
    past = client.get(
        f"/admin/reports/professors/{professor.id}",
        query_string={"semester": data["past"].id},
    ).get_data(as_text=True)
    assert "1.00" in past
    assert 'data-overall-score>4.00<' not in past

    partial = client.get(
        f"/admin/reports/professors/{professor.id}",
        query_string={"partial": "1", "semester": "all"},
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial

    # Unknown professor id is a 404.
    assert client.get("/admin/reports/professors/999999").status_code == 404


def test_admin_class_detail_reuses_class_result_parts_and_hides_numbers(client, app):
    data = _build()
    _login(client)
    eligible_id = data["evaluations"]["a_comp"].id
    html = client.get(f"/admin/reports/classes/{eligible_id}").get_data(as_text=True)
    detail = scoring.class_result(db.session.get(ClassEvaluations, eligible_id))
    assert detail["visible"] is True
    assert detail["average"] == Decimal("4.00")

    assert "مبانی برنامه‌نویسی" in html
    assert "4.00" in html
    assert "عالی" in html
    assert "4 از 6 دانشجو" in html
    assert "67%" in html  # 4 submissions / 6 enrolled = 66.67 → 67
    doughnut = _payload(html, "doughnut")
    assert doughnut["counts"] == [row["count"] for row in detail["distribution"]]
    assert doughnut["percents"] == [row["percent"] for row in detail["distribution"]]
    bars = _payload(html, "questions")
    assert bars["values"] == [4.0, 4.0]
    assert bars["titles"] == [question["text"] for question in detail["questions"]]
    for question in detail["questions"]:
        assert question["text"] in html

    for student in data["students"]:
        assert student.student_number not in html
        assert student.first_name not in html

    # Hidden class: reason message only, no chart and no average.
    hidden_id = data["evaluations"]["c_few"].id
    hidden = client.get(f"/admin/reports/classes/{hidden_id}").get_data(as_text=True)
    hidden_detail = scoring.class_result(db.session.get(ClassEvaluations, hidden_id))
    assert hidden_detail["visible"] is False
    assert hidden_detail["hidden_reason"] in hidden
    assert "اکنون 2 پاسخ ثبت شده است" in hidden
    assert "2 از 6 دانشجو" in hidden
    assert 'data-chart="' not in hidden
    assert "data-chart-payload" not in hidden
    assert "1.00" not in hidden

    open_html = client.get(
        f"/admin/reports/classes/{data['evaluations']['c_open'].id}"
    ).get_data(as_text=True)
    assert scoring.HIDDEN_OPEN in open_html
    assert 'data-chart="' not in open_html
    assert "1.00" not in open_html

    scheduled_html = client.get(
        f"/admin/reports/classes/{data['evaluations']['c_scheduled'].id}"
    ).get_data(as_text=True)
    assert scoring.HIDDEN_SCHEDULED in scheduled_html
    assert 'data-chart="' not in scheduled_html

    assert client.get("/admin/reports/classes/999999").status_code == 404


# ---------------------------------------------------------------------------
# CSV exports
# ---------------------------------------------------------------------------


def test_professors_csv_is_excel_ready_filtered_and_injection_safe(client, app):
    data = _build()
    _login(client)
    response = client.get("/admin/reports/professors.csv")
    rows = _csv(response)
    page = client.get("/admin/reports/professors").get_data(as_text=True)

    assert response.headers["Content-Type"] == "text/csv; charset=utf-8"
    disposition = response.headers["Content-Disposition"]
    assert disposition.startswith("attachment;")
    assert re.search(r'filename="professors-report-\d{8}\.csv"', disposition)
    assert "filename*=UTF-8''" in disposition

    assert rows[0] == EXPECTED_PROFESSOR_HEADERS
    assert len(rows) - 1 == len(_rows(page)) == 6
    # Row order and numbers match the page: B, A, G, F, D, then unranked C.
    body = rows[1:]
    assert [row[1] for row in body] == [
        "مریم کریمی",
        "علی رضایی",
        "سارا احمدی",
        "'=SUM(A1) تست",
        "زهرا نوری",
        "حسین محمدی",
    ]
    assert [row[0] for row in body] == ["1", "1", "3", "3", "5", ""]
    assert [row[3] for row in body] == ["4.00", "4.00", "3.00", "3.00", "2.00", ""]
    assert [row[4] for row in body] == ["عالی", "عالی", "خوب", "خوب", "متوسط", ""]
    assert [row[7] for row in body] == ["خیر", "بله", "بله", "بله", "بله", "خیر"]
    assert body[-1][8] == scoring.UNRANKED_REASON
    assert body[-2][8] == ""

    # Formula injection protection: the professor name starting with "=" is
    # prefixed with a single quote.
    formula_row = body[3]
    assert formula_row[1].startswith("'=")
    assert formula_row[1] == "'=SUM(A1) تست"

    # Hidden scores never leak into the export, and no student data is present.
    text = response.data.decode("utf-8-sig")
    assert "1.00" not in text
    for student in data["students"]:
        assert student.student_number not in text
        assert student.first_name not in text
    assert "student" not in text.lower()
    assert "submission_id" not in text
    assert not any("شماره دانشجو" in header for header in rows[0])

    # Filters and sort are honoured exactly like the page.
    math_rows = _csv(
        client.get(
            "/admin/reports/professors.csv",
            query_string={"department": data["math"].id},
        )
    )
    math_page = client.get(
        "/admin/reports/professors", query_string={"department": data["math"].id}
    ).get_data(as_text=True)
    assert len(math_rows) - 1 == len(_rows(math_page)) == 3
    assert [row[1] for row in math_rows[1:]] == ["زهرا نوری", "سارا احمدی", "حسین محمدی"]

    named = _csv(
        client.get("/admin/reports/professors.csv", query_string={"sort": "name"})
    )
    named_page = client.get(
        "/admin/reports/professors", query_string={"sort": "name"}
    ).get_data(as_text=True)
    page_names = [
        re.sub(r"<[^>]+>", "", match).strip()
        for match in re.findall(r'<a class="row-link"[^>]*>(.*?)</a>', named_page, re.S)
    ]
    csv_names = [row[1] for row in named[1:]]
    assert len(csv_names) == len(page_names) == 6
    # The formula-safe name carries a leading quote in CSV only.
    assert "'=SUM(A1) تست" in csv_names
    assert "=SUM(A1) تست" in page_names
    assert sorted(name.lstrip("'") for name in csv_names) == sorted(page_names)

    searched = _csv(
        client.get("/admin/reports/professors.csv", query_string={"q": "کریمی"})
    )
    assert len(searched) - 1 == 1
    assert searched[1][1] == "مریم کریمی"


def test_classes_csv_is_excel_ready_hidden_cells_empty_and_no_student_data(client, app):
    data = _build()
    _login(client)
    response = client.get("/admin/reports/classes.csv")
    rows = _csv(response)
    page = client.get("/admin/reports/classes").get_data(as_text=True)
    assert response.headers["Content-Type"] == "text/csv; charset=utf-8"
    disposition = response.headers["Content-Disposition"]
    assert re.search(r'filename="classes-report-\d{8}\.csv"', disposition)
    assert "filename*=UTF-8''" in disposition
    assert rows[0] == EXPECTED_CLASS_HEADERS
    assert len(rows) - 1 == len(_rows(page)) == 10

    by_course = {row[1]: row for row in rows[1:]}
    eligible = by_course["COMP101"]
    assert eligible[6] == "4"  # submissions
    assert eligible[7] == "6"  # active students
    assert eligible[8] == "67"  # 4/6 → 67%
    assert eligible[9] == "4.00"
    assert eligible[10] == "عالی"
    assert eligible[11] == ""

    # Hidden classes: empty average, band and participation, plus the reason.
    for course_code, state_label, reason_part in (
        ("MATH103", "بسته‌شده", "اکنون 2 پاسخ ثبت شده است"),
        ("MATH104", "باز", scoring.HIDDEN_OPEN[:30]),
        ("MATH105", "زمان‌بندی‌شده", scoring.HIDDEN_SCHEDULED[:30]),
    ):
        row = by_course[course_code]
        assert row[5] == state_label
        assert row[8] == ""
        assert row[9] == ""
        assert row[10] == ""
        assert reason_part in row[11]
    assert by_course["MATH103"][11] == scoring.class_result(
        db.session.get(ClassEvaluations, data["evaluations"]["c_few"].id)
    )["hidden_reason"]

    text = response.data.decode("utf-8-sig")
    assert "1.00" not in text
    for student in data["students"]:
        assert student.student_number not in text
        assert student.first_name not in text
    assert "submission" not in text.lower()
    assert not any("شماره دانشجو" in header for header in rows[0])

    # Filters honoured: state, department and search.
    few = _csv(
        client.get("/admin/reports/classes.csv", query_string={"state": "few"})
    )
    assert len(few) - 1 == 1
    assert few[1][1] == "MATH103"
    assert few[1][9] == ""

    eligible_rows = _csv(
        client.get("/admin/reports/classes.csv", query_string={"state": "eligible"})
    )
    assert len(eligible_rows) - 1 == 7
    assert all(row[9] for row in eligible_rows[1:])
    assert all(row[11] == "" for row in eligible_rows[1:])

    math_rows = _csv(
        client.get(
            "/admin/reports/classes.csv",
            query_string={"department": data["math"].id},
        )
    )
    assert len(math_rows) - 1 == 5

    searched = _csv(
        client.get("/admin/reports/classes.csv", query_string={"q": "کریمی"})
    )
    assert len(searched) - 1 == 2


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


REPORT_PATHS = (
    "/admin/reports",
    "/admin/reports/professors",
    "/admin/reports/classes",
    "/admin/reports/professors.csv",
    "/admin/reports/classes.csv",
)


def test_reports_are_admin_only(client, app):
    data = _build()
    professor_id = data["professors"]["a"].id
    evaluation_id = data["evaluations"]["a_comp"].id
    paths = list(REPORT_PATHS) + [
        f"/admin/reports/professors/{professor_id}",
        f"/admin/reports/classes/{evaluation_id}",
    ]

    anonymous = app.test_client()
    for path in paths:
        response = anonymous.get(path)
        assert response.status_code == 302, path
        assert "/login" in response.headers["Location"], path

    for code in ("9001", "7001"):
        member = app.test_client()
        _login(member, code, "Demo@1234")
        for path in paths:
            assert member.get(path).status_code == 403, (code, path)

    admin = app.test_client()
    _login(admin)
    for path in paths:
        assert admin.get(path).status_code == 200, path


def test_unknown_ids_are_404_and_professor_pages_still_own_data_only(client, app):
    data = _build()
    _login(client)
    assert client.get("/admin/reports/professors/999999").status_code == 404
    assert client.get("/admin/reports/classes/999999").status_code == 404

    # The professor-facing pages are unchanged and never show another
    # professor's class; the administrator still gets 403 there.
    professor = app.test_client()
    _login(professor, "9001", "Demo@1234")
    own = professor.get("/professor/results").get_data(as_text=True)
    assert "مبانی برنامه‌نویسی" in own
    assert "ساختمان داده‌ها" not in own
    assert professor.get("/professor/results").status_code == 200
    own_detail = professor.get(
        f"/professor/results/{data['evaluations']['a_comp'].id}"
    ).get_data(as_text=True)
    assert "4.00" in own_detail
    assert professor.get(
        f"/professor/results/{data['evaluations']['b_comp1'].id}"
    ).status_code == 404
    # The administrator cannot open the professor pages.
    assert client.get("/professor/results").status_code == 403
    assert client.get(
        f"/professor/results/{data['evaluations']['a_comp'].id}"
    ).status_code == 403


# ---------------------------------------------------------------------------
# Charts, assets and print view
# ---------------------------------------------------------------------------


def test_report_charts_are_local_and_canvases_match_the_engine(client, app):
    data = _build()
    _login(client)
    overview = client.get("/admin/reports").get_data(as_text=True)
    professors = client.get("/admin/reports/professors").get_data(as_text=True)
    detail_id = data["evaluations"]["b_comp1"].id
    detail = client.get(f"/admin/reports/classes/{detail_id}").get_data(as_text=True)

    assert "/static/vendor/chart.umd.min.js" in overview
    assert "/static/js/results_charts.js" in overview
    for html in (overview, professors, detail):
        for needle in ("http://", "https://", "//cdn", "unpkg.com", "jsdelivr"):
            assert needle not in html, needle
        for canvas in re.findall(r"<canvas\b[^>]*>", html):
            assert "aria-label=" in canvas, canvas
            assert "data-chart-payload=" in canvas, canvas

    engine_overview = scoring.semester_overview(semester_id=data["active"].id)
    distribution = _payload(overview, "doughnut")
    assert distribution["counts"] == [row["count"] for row in engine_overview["distribution"]]
    assert distribution["percents"] == [row["percent"] for row in engine_overview["distribution"]]
    assert _payload(overview, "departments")["values"] == [
        float(row["average"]) for row in engine_overview["departments"]
    ]

    ranking = scoring.professor_ranking(semester_id=data["active"].id)
    ranked = [row for row in ranking if row["average"] is not None]
    chart = _payload(professors, "ranking")
    assert chart["values"] == [float(row["average"]) for row in ranked]
    assert chart["titles"] == [row["name"] for row in ranked]
    assert chart["labels"] == [str(row["rank"]) for row in ranked]

    engine_detail = scoring.class_result(db.session.get(ClassEvaluations, detail_id))
    assert _payload(detail, "doughnut")["counts"] == [
        row["count"] for row in engine_detail["distribution"]
    ]
    assert _payload(detail, "questions")["values"] == [
        float(question["average"]) for question in engine_detail["questions"]
    ]


def test_print_view_has_filters_button_and_print_stylesheet(client, app):
    data = _build()
    _login(client)
    pages = [
        "/admin/reports",
        "/admin/reports/professors",
        "/admin/reports/classes",
        f"/admin/reports/professors/{data['professors']['b'].id}",
        f"/admin/reports/classes/{data['evaluations']['a_comp'].id}",
    ]
    for path in pages:
        html = client.get(path).get_data(as_text=True)
        assert "data-print" in html, path
        assert "چاپ گزارش" in html, path
        assert "data-print-filters" in html, path
        assert "فیلترهای اعمال‌شده:" in html, path
        assert "report-page" in html, path
    professors = client.get(
        "/admin/reports/professors",
        query_string={"q": "کریمی", "department": data["comp"].id},
    ).get_data(as_text=True)
    filters_block = re.search(
        r'<div class="print-filters".*?</div>', professors, re.S
    ).group(0)
    assert "کریمی" in filters_block
    assert normalize_label("کامپیوتر") in filters_block
    # The CSV button is a header action that carries the current query string.
    assert "data-export-csv" in professors
    export_link = re.search(r'href="([^"]+)"[^>]*data-export-csv', professors).group(1)
    export_link = export_link.replace("&amp;", "&")
    assert export_link.startswith("/admin/reports/professors.csv?")
    assert f"q={quote('کریمی')}" in export_link
    assert f"department={data['comp'].id}" in export_link

    css = open(f"{app.static_folder}/css/app.css", encoding="utf-8").read()
    assert "@media print" in css
    print_block = css.split("@media print", 1)[1]
    for token in (
        "@page { size: A4;",
        ".sidebar",
        ".app-bar",
        ".filters",
        ".page-header-actions",
        ".print-filters",
        "break-inside: avoid",
        "height: 300px !important",
        ".chart-box",
    ):
        assert token in print_block, token
