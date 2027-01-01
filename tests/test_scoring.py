"""The scoring engine: bands, rounding, distributions and professor scores."""

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    Answers,
    ClassEvaluations,
    ClassOfferings,
    Courses,
    Departments,
    Enrollments,
    EvaluationParticipation,
    EvaluationSubmissions,
    Professors,
    Semesters,
    Students,
    Users,
)
from app.services import question_sets as question_set_service
from app.services import scoring
from app.services.semesters import parse_jalali_date
from app.utils.search import normalize_label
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


def _department():
    department = Departments(name=normalize_label("کامپیوتر"), code="COMP", is_active=True)
    db.session.add(department)
    db.session.flush()
    return department


def _professor(code="9001"):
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
        first_name="علی",
        last_name="رضایی",
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def _student(code="7001"):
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
        first_name="سارا",
        last_name="محمدی",
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def _semester(active=True, title="نیم‌سال اول ۱۴۰۵-۱۴۰۶"):
    semester = Semesters(
        title=normalize_label(title),
        start_date=parse_jalali_date(1405, 7, 1),
        end_date=parse_jalali_date(1405, 11, 10),
        is_active=active,
    )
    db.session.add(semester)
    db.session.commit()
    return semester


def _offering(professor, semester, *, course_code="COMP101", class_code="01"):
    department = db.session.query(Departments).filter_by(code="COMP").first() or _department()
    course = (
        db.session.query(Courses).filter_by(course_code=course_code).first()
        or Courses(
            department_id=department.id,
            name=normalize_label(f"درس {course_code}"),
            course_code=course_code,
            is_active=True,
        )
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


def _evaluation(offering, question_set, *, state="closed"):
    """One evaluation; ``closed`` by default, because results only show then."""
    if state == "open":
        opens_at, closes_at = NOW - timedelta(days=1), NOW + timedelta(days=5)
    elif state == "scheduled":
        opens_at, closes_at = NOW + timedelta(days=2), NOW + timedelta(days=5)
    else:
        opens_at, closes_at = NOW - timedelta(days=5), NOW - timedelta(days=1)
    evaluation = ClassEvaluations(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=opens_at,
        closes_at=closes_at,
        status="OPEN",
    )
    db.session.add(evaluation)
    db.session.commit()
    return evaluation


def _question_options(question_set_id):
    detail = question_set_service.question_set_detail(question_set_id)
    return [
        (question.id, {option.score: option.id for option in options})
        for question, options in detail[1]
        if question.is_active
    ]


def _submit(evaluation, question_set_id, scores):
    """Store one anonymous sheet; ``scores`` holds one score per question."""
    submission = EvaluationSubmissions(
        class_evaluation_id=evaluation.id, submitted_on=NOW.date()
    )
    db.session.add(submission)
    db.session.flush()
    for (question_id, options), score in zip(
        _question_options(question_set_id), scores
    ):
        db.session.add(
            Answers(
                submission_id=submission.id,
                question_id=question_id,
                answer_option_id=options[score],
            )
        )
    db.session.commit()
    return submission


def _participate(evaluation, student):
    db.session.add(
        EvaluationParticipation(
            student_id=student.id, class_evaluation_id=evaluation.id
        )
    )
    db.session.commit()


def _enroll(offering, student):
    db.session.add(
        Enrollments(
            student_id=student.id,
            class_offering_id=offering.id,
            status="ACTIVE",
        )
    )
    db.session.commit()


# ---------------------------------------------------------------------------
# Pure helpers: rounding, percentages and bands
# ---------------------------------------------------------------------------


def test_rounding_is_half_up_not_bankers():
    # 2.675 and 3.445 are exactly the cases Python's round() sends the wrong way.
    assert scoring.round_score(2.675) == Decimal("2.68")
    assert scoring.round_score(3.445) == Decimal("3.45")
    assert scoring.round_score(3.6) == Decimal("3.60")
    assert scoring.round_score(3.444) == Decimal("3.44")
    assert scoring.round_score(None) is None


def test_percent_is_whole_and_half_up():
    assert scoring.percent(1, 3) == 33
    assert scoring.percent(2, 3) == 67
    assert scoring.percent(1, 8) == 13  # 12.5 rounds up, not to even
    assert scoring.percent(0, 0) == 0
    assert scoring.percent(4, 4) == 100


def test_band_boundaries_belong_to_the_upper_band():
    assert scoring.band_of(Decimal("1.74")) == ("weak", "ضعیف")
    assert scoring.band_of(Decimal("1.75")) == ("average", "متوسط")
    assert scoring.band_of(Decimal("2.49")) == ("average", "متوسط")
    assert scoring.band_of(Decimal("2.50")) == ("good", "خوب")
    assert scoring.band_of(Decimal("3.24")) == ("good", "خوب")
    assert scoring.band_of(Decimal("3.25")) == ("excellent", "عالی")
    assert scoring.band_of(Decimal("4.00")) == ("excellent", "عالی")
    assert scoring.band_of(None) == ("", "")


# ---------------------------------------------------------------------------
# One class: eligibility, averages, distributions, participation
# ---------------------------------------------------------------------------


def test_class_result_is_hidden_below_three_submissions():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=2)
    evaluation = _evaluation(offering, question_set)

    empty = scoring.class_result(evaluation, now=NOW)
    assert empty["visible"] is False
    assert empty["average"] is None
    assert empty["band_label"] == ""
    assert empty["submissions"] == 0
    assert "حداقل 3 پاسخ" in empty["hidden_reason"]

    _submit(evaluation, question_set.id, [4, 4])
    _submit(evaluation, question_set.id, [4, 4])
    below = scoring.class_result(evaluation, now=NOW)
    assert below["visible"] is False
    assert below["submissions"] == 2
    assert "اکنون 2 پاسخ" in below["hidden_reason"]

    _submit(evaluation, question_set.id, [4, 4])
    visible = scoring.class_result(evaluation, now=NOW)
    assert visible["visible"] is True
    assert visible["hidden_reason"] is None
    assert visible["submissions"] == 3
    assert visible["average"] == Decimal("4.00")


def test_class_average_is_mean_of_all_answers_with_half_up():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=2)
    evaluation = _evaluation(offering, question_set)

    # Eight answers totalling 21 → 2.625. Half-up gives 2.63; a float mean
    # rounded by Python would give 2.62.
    for scores in ([3, 3], [3, 3], [3, 2], [3, 1]):
        _submit(evaluation, question_set.id, scores)

    result = scoring.class_result(evaluation, now=NOW)
    assert result["average"] == Decimal("2.63")
    assert result["average"] != Decimal("2.62")
    assert result["band_key"] == "good"

    first, second = result["questions"]
    # Q1: 3,3,3,3 → 3.00 (good); Q2: 3,3,2,1 → 2.25 (average).
    assert first["average"] == Decimal("3.00")
    assert first["band_key"] == "good"
    assert first["count"] == 4
    assert second["average"] == Decimal("2.25")
    assert second["band_key"] == "average"
    assert second["count"] == 4


def test_distribution_counts_and_percentages_are_scoped():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=2)
    evaluation = _evaluation(offering, question_set)

    for scores in ([4, 4], [4, 3], [2, 4]):
        _submit(evaluation, question_set.id, scores)

    result = scoring.class_result(evaluation, now=NOW)
    # Overall: six answers → four excellent, one good and one average.
    assert [row["count"] for row in result["distribution"]] == [0, 1, 1, 4]
    assert [row["percent"] for row in result["distribution"]] == [0, 17, 17, 67]
    assert [row["label"] for row in result["distribution"]] == [
        "ضعیف",
        "متوسط",
        "خوب",
        "عالی",
    ]

    first = result["questions"][0]
    # Q1 only: 4, 4, 2 → two excellent and one average.
    assert [row["count"] for row in first["distribution"]] == [0, 1, 0, 2]
    assert [row["percent"] for row in first["distribution"]] == [0, 33, 0, 67]


def test_participation_is_participants_over_active_students_capped_at_100():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=2)
    evaluation = _evaluation(offering, question_set)

    students = [_student("7001"), _student("7002")]
    for student in students:
        _enroll(offering, student)
    for scores in ([4, 4], [4, 4], [4, 4]):
        _submit(evaluation, question_set.id, scores)
    for student in students:
        _participate(evaluation, student)
    # A third participant has no active enrollment row, so the raw ratio is
    # 3/2 = 150% and must be capped.
    _participate(evaluation, _student("7003"))

    result = scoring.class_result(evaluation, now=NOW)
    assert result["enrolled"] == 2
    assert result["participants"] == 3
    assert result["participation"] == 100


def test_class_result_lists_every_active_question_even_when_unanswered():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=3)
    evaluation = _evaluation(offering, question_set)

    result = scoring.class_result(evaluation, now=NOW)
    assert len(result["questions"]) == 3
    assert all(item["average"] is None for item in result["questions"])
    assert all(item["count"] == 0 for item in result["questions"])
    assert all(item["band_key"] == "" for item in result["questions"])


def test_class_result_reports_the_derived_state():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=2)
    evaluation = _evaluation(offering, question_set, state="open")

    assert scoring.class_result(evaluation, now=NOW)["state"] == "OPEN"
    after = NOW + timedelta(days=10)
    assert scoring.class_result(evaluation, now=after)["state"] == "CLOSED"


def test_class_result_hides_every_number_until_closed_with_three_answers():
    semester = _semester()
    offering = _offering(_professor(), semester)
    question_set = _question_set(questions=2)

    scheduled = _evaluation(offering, question_set, state="scheduled")
    _submit(scheduled, question_set.id, [4, 4])
    _submit(scheduled, question_set.id, [4, 4])
    _submit(scheduled, question_set.id, [4, 4])
    waiting = scoring.class_result(scheduled, now=NOW)
    assert waiting["visible"] is False
    assert waiting["hidden_reason"] == scoring.HIDDEN_SCHEDULED
    assert waiting["average"] is None
    assert waiting["participation"] is None
    assert [row["count"] for row in waiting["distribution"]] == [0, 0, 0, 0]
    assert all(row["average"] is None for row in waiting["questions"])
    assert all(row["count"] == 0 for row in waiting["questions"])

    # The same three answers while the window is still open: still no number —
    # the rule is the same for the administrator as for everybody else.
    second_professor = _professor("9002")
    open_evaluation = _evaluation(
        _offering(second_professor, semester, course_code="COMP102"),
        question_set,
        state="open",
    )
    for scores in ([4, 2], [4, 2], [4, 2]):
        _submit(open_evaluation, question_set.id, scores)
    running = scoring.class_result(open_evaluation, now=NOW)
    assert running["state"] == "OPEN"
    assert running["submissions"] == 3
    assert running["visible"] is False
    assert running["hidden_reason"] == scoring.HIDDEN_OPEN
    assert running["average"] is None
    assert running["participation"] is None
    assert all(row["count"] == 0 for row in running["questions"])
    assert all(row["percent"] == 0 for row in running["distribution"])

    # Closed with only two answers: the anonymity message keeps the count.
    few = _evaluation(
        _offering(second_professor, semester, course_code="COMP103"),
        question_set,
    )
    _submit(few, question_set.id, [4, 4])
    _submit(few, question_set.id, [4, 4])
    anonymous = scoring.class_result(few, now=NOW)
    assert anonymous["visible"] is False
    assert anonymous["hidden_reason"] == (
        "نتایج تنها پس از ثبت حداقل 3 پاسخ نمایش داده می‌شود. اکنون 2 پاسخ ثبت شده است."
    )
    assert anonymous["average"] is None

    # Closed with three answers: the numbers appear.
    _submit(few, question_set.id, [4, 4])
    shown = scoring.class_result(few, now=NOW)
    assert shown["visible"] is True
    assert shown["hidden_reason"] is None
    assert shown["average"] == Decimal("4.00")
    assert shown["band_badge"] == "ACTIVE"
    assert [row["count"] for row in shown["distribution"]] == [0, 0, 0, 6]


# ---------------------------------------------------------------------------
# Professor score: weighted mean of the visible class averages
# ---------------------------------------------------------------------------


def _class(evaluation, question_set, *, score, submissions):
    for _ in range(submissions):
        _submit(evaluation, question_set.id, [score] * 2)


def test_professor_score_weights_classes_by_submissions_and_skips_hidden():
    semester = _semester()
    professor = _professor()
    question_set = _question_set(questions=2)

    strong = _evaluation(
        _offering(professor, semester, course_code="COMP101", class_code="01"),
        question_set,
    )
    weak = _evaluation(
        _offering(professor, semester, course_code="COMP102", class_code="01"),
        question_set,
    )
    hidden = _evaluation(
        _offering(professor, semester, course_code="COMP103", class_code="01"),
        question_set,
    )
    _class(strong, question_set, score=4, submissions=3)  # 4.00, weight 3
    _class(weak, question_set, score=2, submissions=3)  # 2.00, weight 3
    _class(hidden, question_set, score=4, submissions=2)  # below threshold

    score = scoring.professor_score(professor.id, semester_id=semester.id, now=NOW)
    # (4×3 + 2×3) / 6 = 3.00; the two-response class never contributes.
    assert score["average"] == Decimal("3.00")
    assert score["weight"] == 6
    assert len(score["classes"]) == 2
    assert {item["average"] for item in score["classes"]} == {
        Decimal("4.00"),
        Decimal("2.00"),
    }
    assert score["band_key"] == "good"


def test_professor_score_is_none_without_an_eligible_class():
    semester = _semester()
    professor = _professor()
    question_set = _question_set(questions=2)
    evaluation = _evaluation(_offering(professor, semester), question_set)
    _class(evaluation, question_set, score=4, submissions=2)

    assert scoring.professor_score(professor.id, now=NOW) is None

    results = scoring.professor_results(professor.id, now=NOW)
    assert results["average"] is None
    assert results["eligible_classes"] == 0
    assert results["total_submissions"] == 0
    assert results["classes"] == []
    assert results["trend"] == []


def test_professor_score_can_be_limited_to_one_semester():
    first_semester = _semester(title="نیم‌سال اول ۱۴۰۵-۱۴۰۶")
    second_semester = _semester(active=False, title="نیم‌سال دوم ۱۴۰۵-۱۴۰۶")
    professor = _professor()
    question_set = _question_set(questions=2)

    first_class = _evaluation(
        _offering(professor, first_semester), question_set
    )
    second_class = _evaluation(
        _offering(
            professor, second_semester, course_code="COMP102", class_code="01"
        ),
        question_set,
    )
    _class(first_class, question_set, score=2, submissions=3)
    _class(second_class, question_set, score=4, submissions=3)

    overall = scoring.professor_score(professor.id, now=NOW)
    assert overall["average"] == Decimal("3.00")

    only_first = scoring.professor_score(
        professor.id, semester_id=first_semester.id, now=NOW
    )
    assert only_first["average"] == Decimal("2.00")
    assert len(only_first["classes"]) == 1

    only_second = scoring.professor_score(
        professor.id, semester_id=second_semester.id, now=NOW
    )
    assert only_second["average"] == Decimal("4.00")


def test_professor_results_trend_needs_two_visible_classes_per_semester():
    semester = _semester()
    professor = _professor()
    question_set = _question_set(questions=2)

    first = _evaluation(
        _offering(professor, semester, course_code="COMP101", class_code="01"),
        question_set,
    )
    _class(first, question_set, score=3, submissions=3)

    # One visible class cannot draw a trend point yet.
    single = scoring.professor_results(professor.id, now=NOW)
    assert single["trend"] == []
    assert single["eligible_classes"] == 1
    assert single["total_submissions"] == 3

    second = _evaluation(
        _offering(professor, semester, course_code="COMP102", class_code="01"),
        question_set,
    )
    _class(second, question_set, score=4, submissions=3)

    results = scoring.professor_results(professor.id, now=NOW)
    assert len(results["trend"]) == 1
    point = results["trend"][0]
    assert point["semester_id"] == semester.id
    assert point["average"] == Decimal("3.50")
    assert results["eligible_classes"] == 2
    assert results["total_submissions"] == 6


# ---------------------------------------------------------------------------
# One computation path: no average lives outside this module
# ---------------------------------------------------------------------------

APP_ROOT = Path(__file__).resolve().parent.parent / "app"


def _python_sources():
    return sorted(APP_ROOT.rglob("*.py"))


def test_no_module_computes_an_average_of_answers_but_the_engine():
    """``func.avg``, ``statistics`` and weighted sums exist only in scoring.py."""
    forbidden = ("func.avg", "statistics", "weighted_total", "average *", "/ weight")
    offenders = []
    for path in _python_sources():
        if path.name == "scoring.py" and path.parent.name == "services":
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in forbidden:
            if pattern in text:
                offenders.append(f"{path.relative_to(APP_ROOT)}: {pattern}")
    assert not offenders, offenders


def test_the_legacy_float_aggregation_is_gone():
    evaluations = (APP_ROOT / "services" / "evaluations.py").read_text(encoding="utf-8")
    assert "def results(" not in evaluations
    assert "def professor_weighted_average(" not in evaluations
    assert "_score_rows" not in evaluations
    assert "AnswerOptions.score" not in evaluations
    # The one place that reads a score is the engine.
    engine = (APP_ROOT / "services" / "scoring.py").read_text(encoding="utf-8")
    assert "AnswerOptions.score" in engine
    assert "from decimal import ROUND_HALF_UP, Decimal" in engine
    assert "QUANT = Decimal(\"0.01\")" in engine


def test_the_admin_results_panel_reads_the_engine_not_its_own_numbers():
    template = (
        APP_ROOT / "templates" / "components" / "evaluation_answers.html"
    ).read_text(encoding="utf-8")
    assert "scoring.visible" in template
    assert "scoring.hidden_reason" in template
    assert "scoring.distribution" in template
    assert "results.average" not in template
    assert "results.visible" not in template
    detail = (APP_ROOT / "services" / "evaluations.py").read_text(encoding="utf-8")
    assert 'detail["scoring"] = scoring.class_result' in detail
