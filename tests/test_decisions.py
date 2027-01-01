"""Decision engine unit tests: operators, boundaries, priority, low sample.

Exact numbers only: every rule and metric below is a literal so a rounding or
comparison mistake fails loudly. Database tests build data through the student
submission service and check snapshots, runs and the review fields.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    AnswerOptions,
    ClassEvaluations,
    ClassOfferings,
    Courses,
    DecisionRule,
    DecisionRun,
    Departments,
    Enrollments,
    Professors,
    QuestionSets,
    Questions,
    RecommendationLog,
    Semesters,
    Students,
    Users,
)
from app.services import decisions
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services import scoring
from app.services.decisions import (
    LEVEL_ATTENTION,
    LEVEL_CRITICAL,
    LEVEL_EXCELLENT,
    LEVEL_INSUFFICIENT_DATA,
    LEVEL_NORMAL,
    REVIEW_ACCEPTED,
    REVIEW_DISMISSED,
    REVIEW_PENDING,
    ServiceError,
)
from app.utils.search import normalize_label
from app.utils.times import utc_now_naive
from config import TestingConfig


@pytest.fixture(autouse=True)
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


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


def _account(code, role):
    user = Users(
        username=code,
        password_hash=generate_password_hash("Demo@1234"),
        role=role,
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.flush()
    return user


def _professor(code, first, last):
    user = _account(code, "PROFESSOR")
    profile = Professors(
        user_id=user.id, personnel_code=code, first_name=first, last_name=last
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def _students(count):
    students = []
    for index in range(1, count + 1):
        code = f"70{index:02d}"
        user = _account(code, "STUDENT")
        profile = Students(
            user_id=user.id,
            student_number=code,
            first_name="دانشجوی",
            last_name=f"شماره {index}",
        )
        db.session.add(profile)
        students.append(profile)
    db.session.commit()
    return students


def _department(code, name):
    department = Departments(name=normalize_label(name), code=code, is_active=True)
    db.session.add(department)
    db.session.commit()
    return department


def _semester(*, active, title, start_year, start_month):
    from app.services.semesters import parse_jalali_date

    semester = Semesters(
        title=normalize_label(title),
        start_date=parse_jalali_date(start_year, start_month, 1),
        end_date=parse_jalali_date(start_year, 11, 10),
        is_active=active,
    )
    db.session.add(semester)
    db.session.commit()
    return semester


def _question_set():
    question_set = question_set_service.create_question_set(
        title="پرسش‌نامه تصمیم‌یار", version="نسخه ۱"
    )
    for text in ("کیفیت تدریس", "رضایت از کلاس"):
        question_set_service.add_question(question_set, text=text)
    question_set_service.publish_question_set(question_set)
    db.session.refresh(question_set)
    return question_set


def _answers(question_set_id, scores):
    questions = (
        db.session.query(Questions)
        .filter(Questions.question_set_id == question_set_id)
        .order_by(Questions.display_order.asc())
        .all()
    )
    mapping = {}
    for question, score in zip(questions, scores):
        option = (
            db.session.query(AnswerOptions)
            .filter_by(question_id=question.id, score=score)
            .one()
        )
        mapping[question.id] = option.id
    return mapping


def _add_class(
    department,
    professor,
    semester,
    course_code,
    name,
    students,
    question_set,
    *,
    class_code="01",
    state="closed",
    scores=(),
    now,
):
    course = Courses(
        department_id=department.id,
        name=normalize_label(name),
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
    for student in students:
        db.session.add(
            Enrollments(
                student_id=student.id,
                class_offering_id=offering.id,
                status="ACTIVE",
            )
        )
    db.session.commit()
    if state == "closed":
        opens_at, closes_at = now - timedelta(days=4), now + timedelta(days=4)
    elif state == "open":
        opens_at, closes_at = now - timedelta(days=2), now + timedelta(days=5)
    else:
        opens_at, closes_at = now + timedelta(days=2), now + timedelta(days=9)
    evaluation = evaluation_service.create_evaluation(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=opens_at,
        closes_at=closes_at,
    )
    for index, sheet in enumerate(scores):
        evaluation_service.submit_evaluation(
            evaluation,
            students[index].id,
            _answers(question_set.id, sheet),
            now=now,
        )
    if state == "closed":
        evaluation_service.close_evaluation(evaluation)
    return offering, evaluation


def _rule(**overrides):
    values = {
        "id": 1,
        "name": "قانون آزمون",
        "scope": "PROFESSOR",
        "metric": "weighted_average",
        "operator": "LT",
        "threshold_min": Decimal("2.5"),
        "threshold_max": None,
        "level": LEVEL_ATTENTION,
        "recommendation_text": "پیشنهاد آزمون برای بررسی",
        "priority": 10,
        "is_active": True,
    }
    values.update(overrides)
    return values


def _form(**overrides):
    values = {
        "name": "قانون آزمون",
        "scope": "PROFESSOR",
        "metric": "weighted_average",
        "operator": "LT",
        "threshold_min": "2.5",
        "threshold_max": "",
        "level": "ATTENTION",
        "recommendation_text": "پیشنهاد آزمون برای بررسی",
        "priority": "10",
        "is_active": "on",
    }
    values.update(overrides)
    return values


# ---------------------------------------------------------------------------
# Pure engine: operators and boundaries
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "threshold_min", "threshold_max", "value", "matched"),
    [
        ("LT", Decimal("2.5"), None, Decimal("2.49"), True),
        ("LT", Decimal("2.5"), None, Decimal("2.5"), False),
        ("LT", Decimal("2.5"), None, Decimal("2.51"), False),
        ("LTE", Decimal("2.5"), None, Decimal("2.5"), True),
        ("LTE", Decimal("2.5"), None, Decimal("2.51"), False),
        ("GT", Decimal("2.5"), None, Decimal("2.5"), False),
        ("GT", Decimal("2.5"), None, Decimal("2.51"), True),
        ("GTE", Decimal("2.5"), None, Decimal("2.5"), True),
        ("GTE", Decimal("2.5"), None, Decimal("2.49"), False),
        ("BETWEEN", Decimal("2.5"), Decimal("3.25"), Decimal("2.5"), True),
        ("BETWEEN", Decimal("2.5"), Decimal("3.25"), Decimal("3.25"), True),
        ("BETWEEN", Decimal("2.5"), Decimal("3.25"), Decimal("2.49"), False),
        ("BETWEEN", Decimal("2.5"), Decimal("3.25"), Decimal("3.26"), False),
    ],
)
def test_each_operator_includes_exactly_its_boundaries(
    operator, threshold_min, threshold_max, value, matched
):
    rule = _rule(operator=operator, threshold_min=threshold_min, threshold_max=threshold_max)
    result = decisions.evaluate_subject({"weighted_average": value}, [rule])
    if matched:
        assert result["level"] == LEVEL_ATTENTION
        assert len(result["matched_rules"]) == 1
        assert result["primary_recommendation"] == "پیشنهاد آزمون برای بررسی"
    else:
        assert result["level"] == LEVEL_NORMAL
        assert result["matched_rules"] == []
        assert result["primary_recommendation"] == "نیاز به اقدام خاصی نیست"


def test_a_null_or_missing_metric_never_matches():
    rules = [
        _rule(operator="LT", threshold_min=Decimal("4")),
        _rule(id=2, priority=20, metric="participation_rate", operator="LT", threshold_min=Decimal("100")),
    ]
    null_result = decisions.evaluate_subject(
        {"weighted_average": None, "participation_rate": None}, rules
    )
    assert null_result["level"] == LEVEL_NORMAL
    assert null_result["matched_rules"] == []
    missing_result = decisions.evaluate_subject({}, rules)
    assert missing_result["level"] == LEVEL_NORMAL
    assert missing_result["matched_rules"] == []


def test_priority_order_picks_the_primary_and_records_every_match():
    rules = [
        _rule(
            id=2,
            priority=20,
            level=LEVEL_ATTENTION,
            recommendation_text="پیشنهاد سطح توجه",
            operator="LT",
            threshold_min=Decimal("2.5"),
        ),
        _rule(
            id=3,
            priority=10,
            level=LEVEL_CRITICAL,
            recommendation_text="پیشنهاد سطح بحرانی",
            operator="LT",
            threshold_min=Decimal("1.75"),
        ),
        _rule(
            id=4,
            priority=30,
            level=LEVEL_NORMAL,
            recommendation_text="پیشنهاد سطح عادی برای بازه",
            operator="BETWEEN",
            threshold_min=Decimal("1"),
            threshold_max=Decimal("2"),
        ),
    ]
    result = decisions.evaluate_subject({"weighted_average": Decimal("1.5")}, rules)
    assert result["level"] == LEVEL_CRITICAL
    assert result["primary_recommendation"] == "پیشنهاد سطح بحرانی"
    assert [entry["rule_id"] for entry in result["matched_rules"]] == [3, 2, 4]
    assert [entry["level"] for entry in result["matched_rules"]] == [
        LEVEL_CRITICAL,
        LEVEL_ATTENTION,
        LEVEL_NORMAL,
    ]
    assert result["explanation"] == "میانگین وزنی 1.5 کمتر از 1.75 است"


def test_explanation_uses_the_exact_value_and_inactive_rules_are_skipped():
    rules = [
        _rule(
            id=1,
            priority=10,
            operator="LT",
            threshold_min=Decimal("2.5"),
            is_active=False,
        ),
        _rule(
            id=2,
            priority=20,
            operator="LT",
            threshold_min=Decimal("2.5"),
            is_active=True,
        ),
    ]
    result = decisions.evaluate_subject({"weighted_average": Decimal("2.31")}, rules)
    assert result["level"] == LEVEL_ATTENTION
    assert [entry["rule_id"] for entry in result["matched_rules"]] == [2]
    assert result["explanation"] == "میانگین وزنی 2.31 کمتر از 2.5 است"


def test_condition_and_explanation_texts_use_english_digits():
    assert (
        decisions.condition_text(_rule(metric="weighted_average", operator="LT", threshold_min=Decimal("2.5")))
        == "میانگین وزنی کمتر از 2.5"
    )
    between = _rule(
        operator="BETWEEN",
        threshold_min=Decimal("2.5"),
        threshold_max=Decimal("3.25"),
    )
    assert decisions.condition_text(between) == "میانگین وزنی بین 2.5 تا 3.25"
    assert (
        decisions.explanation_for(
            "weighted_average", "BETWEEN", Decimal("2.5"), Decimal("3.25"), Decimal("3")
        )
        == "میانگین وزنی 3 بین 2.5 تا 3.25 است"
    )
    assert (
        decisions.condition_text(
            _rule(
                scope="PROFESSOR",
                metric="delta_vs_previous_semester",
                operator="LTE",
                threshold_min=Decimal("-0.5"),
            )
        )
        == "تغییر نسبت به نیم‌سال قبل کمتر یا مساوی -0.5"
    )
    class_rule = _rule(scope="CLASS", metric="average", operator="GTE", threshold_min=Decimal("3.25"))
    assert decisions.condition_text(class_rule) == "میانگین کلاس بیشتر یا مساوی 3.25"


# ---------------------------------------------------------------------------
# Rule validation
# ---------------------------------------------------------------------------


def test_validate_rule_accepts_a_valid_form_and_rejects_ranges_per_metric():
    cleaned = decisions.validate_rule(_form())
    assert cleaned["threshold_min"] == Decimal("2.5")
    assert cleaned["threshold_max"] is None
    assert cleaned["is_active"] is True
    assert cleaned["priority"] == 10
    assert decisions.validate_rule(_form(name="قانون دوم", scope="CLASS", metric="average", threshold_min="1"))[
        "metric"
    ] == "average"
    for overrides in (
        {"threshold_min": "0.5"},  # below 1
        {"threshold_min": "4.5"},  # above 4
        {"threshold_min": "abc"},
        {"threshold_min": ""},
        {"scope": "CLASS", "metric": "average", "threshold_min": "0"},
        {"scope": "CLASS", "metric": "average", "threshold_min": "4.01"},
        {"metric": "participation_rate", "threshold_min": "101"},
        {"metric": "participation_rate", "threshold_min": "-1"},
        {"metric": "eligible_responses", "threshold_min": "3.5"},
        {"metric": "eligible_responses", "threshold_min": "-1"},
        {"metric": "delta_vs_previous_semester", "threshold_min": "3.5"},
        {"metric": "delta_vs_previous_semester", "threshold_min": "-3.5"},
        {"metric": "lowest_question_average", "threshold_min": "0.99"},
    ):
        with pytest.raises(ServiceError):
            decisions.validate_rule(_form(name="قانون دیگر", **overrides))


def test_validate_rule_between_needs_both_thresholds_in_order():
    between = _form(operator="BETWEEN", threshold_min="2.5", threshold_max="3.25")
    cleaned = decisions.validate_rule(between)
    assert cleaned["threshold_min"] == Decimal("2.5")
    assert cleaned["threshold_max"] == Decimal("3.25")
    for overrides in (
        {"threshold_min": "2.5", "threshold_max": "2.5"},
        {"threshold_min": "3.25", "threshold_max": "2.5"},
        {"threshold_min": "2.5", "threshold_max": ""},
        {"threshold_min": "1", "threshold_max": "5"},
    ):
        with pytest.raises(ServiceError):
            decisions.validate_rule(
                _form(name="قانون بازه", operator="BETWEEN", **overrides)
            )


def test_validate_rule_checks_name_text_and_unique_name_priority():
    for overrides in (
        {"name": "اب"},
        {"name": "x" * 81},
        {"recommendation_text": "کم"},
        {"recommendation_text": "م" * 501},
        {"priority": "0"},
        {"priority": "abc"},
        {"priority": "100000"},
        {"scope": "OTHER"},
        {"metric": "average"},
        {"operator": "EQ"},
        {"level": "INSUFFICIENT_DATA"},
    ):
        with pytest.raises(ServiceError):
            decisions.validate_rule(_form(**overrides))

    decisions.create_rule(_form(name="قانون یکتا", priority="10"))
    with pytest.raises(ServiceError) as duplicate_name:
        decisions.validate_rule(_form(name="  قانون یکتا  ", priority="20"))
    assert duplicate_name.value.field == "name"
    with pytest.raises(ServiceError) as duplicate_priority:
        decisions.validate_rule(_form(name="قانون دیگری", priority="10"))
    assert duplicate_priority.value.field == "priority"
    # Priority is unique inside a scope; the same priority is free in the other scope.
    other_scope = decisions.validate_rule(
        _form(name="قانون دامنهٔ کلاس", scope="CLASS", metric="average", priority="10")
    )
    assert other_scope["scope"] == "CLASS"


def test_a_rule_is_deactivated_not_deleted_and_duplicate_active_rule_is_warned():
    rule = decisions.create_rule(_form())
    warning = decisions.duplicate_active_rule(
        decisions.validate_rule(_form(name="قانون هم‌شرط", priority="20"))
    )
    assert warning is not None and warning.id == rule.id
    decisions.set_rule_active(rule, False)
    db.session.refresh(rule)
    assert rule.is_active is False
    assert (
        decisions.duplicate_active_rule(
            decisions.validate_rule(_form(name="قانون هم‌شرط", priority="20"))
        )
        is None
    )
    assert db.session.query(DecisionRule).count() == 1


def test_default_rules_are_created_once_and_spaced_by_ten():
    first = decisions.ensure_default_rules()
    assert first == {"created": 10, "skipped": 0}
    second = decisions.ensure_default_rules()
    assert second == {"created": 0, "skipped": 10}
    rules = db.session.query(DecisionRule).all()
    assert len(rules) == 10
    professor = sorted(
        rule.priority for rule in rules if rule.scope == "PROFESSOR"
    )
    class_rules = sorted(rule.priority for rule in rules if rule.scope == "CLASS")
    assert professor == [10, 20, 30, 40, 50, 60]
    assert class_rules == [10, 20, 30, 40]


def test_init_db_and_seed_rules_create_the_defaults_idempotently(app):
    cli = app.test_cli_runner()
    first = cli.invoke(args=["init-db"])
    assert first.exit_code == 0, first.output
    assert db.session.query(DecisionRule).count() == 10
    again = cli.invoke(args=["seed-rules"])
    assert again.exit_code == 0, again.output
    assert "0 created, 10 already existed" in again.output
    assert db.session.query(DecisionRule).count() == 10


# ---------------------------------------------------------------------------
# Controlled dataset: 10-response professor, 9-response professor, delta, low sample
# ---------------------------------------------------------------------------


def _build_dataset():
    now = utc_now_naive()
    admin = _admin()
    department = _department("COMP", "کامپیوتر")
    active = _semester(
        active=True, title="نیم‌سال اول ۱۴۰۵-۱۴۰۶", start_year=1405, start_month=7
    )
    past = _semester(
        active=False, title="نیم‌سال دوم ۱۴۰۴-۱۴۰۵", start_year=1404, start_month=6
    )
    question_set = _question_set()
    students = _students(12)

    a = _professor("9001", "علی", "رضایی")
    b = _professor("9002", "مریم", "کریمی")
    c = _professor("9003", "زهرا", "نوری")
    d = _professor("9004", "حسین", "محمدی")

    # A: 10 eligible responses in the active semester (average 4.00) and four
    # eligible responses in the past semester (4.00) → delta 0.
    _add_class(
        department, a, active, "COMP101", "مبانی", students[:12],
        question_set, scores=[[4, 4]] * 10, now=now,
    )
    _add_class(
        department, a, past, "COMP102", "ساختمان داده", students[:4],
        question_set, class_code="02", scores=[[4, 4]] * 4, now=now,
    )
    # B: 9 eligible responses (average 1.00) → INSUFFICIENT_DATA, no rule.
    _add_class(
        department, b, active, "COMP103", "الگوریتم", students[:10],
        question_set, class_code="03", scores=[[1, 1]] * 9, now=now,
    )
    # C: 10 eligible responses (average 2.00) and three in the past (1.00).
    _add_class(
        department, c, active, "COMP104", "شبکه", students[:10],
        question_set, class_code="04", scores=[[2, 2]] * 10, now=now,
    )
    _add_class(
        department, c, past, "COMP105", "پایگاه داده", students[:3],
        question_set, class_code="05", scores=[[1, 1]] * 3, now=now,
    )
    # D: only an open class → no eligible data at all → not decided.
    _add_class(
        department, d, active, "COMP106", "سیستم عامل", students[:5],
        question_set, class_code="06", state="open", scores=[[1, 1]] * 3, now=now,
    )
    decisions.ensure_default_rules()
    return {
        "now": now,
        "admin": admin,
        "active": active,
        "past": past,
        "professors": {"A": a, "B": b, "C": c, "D": d},
        "question_set": question_set,
    }


def test_scoring_decision_metrics_have_exact_values_and_null_delta():
    data = _build_dataset()
    bundle = scoring.decision_metrics(data["active"].id)
    assert len(bundle["professors"]) == 3  # D has no eligible class
    by_name = {row["name"]: row for row in bundle["professors"]}
    assert by_name["علی رضایی"]["metrics"]["weighted_average"] == Decimal("4.00")
    assert by_name["علی رضایی"]["metrics"]["participation_rate"] == 83
    assert by_name["علی رضایی"]["metrics"]["eligible_responses"] == 10
    assert by_name["علی رضایی"]["metrics"]["delta_vs_previous_semester"] == Decimal("0.00")
    assert by_name["علی رضایی"]["metrics"]["lowest_question_average"] == Decimal("4.00")
    assert by_name["علی رضایی"]["low_sample"] is False
    assert by_name["مریم کریمی"]["metrics"]["weighted_average"] == Decimal("1.00")
    assert by_name["مریم کریمی"]["metrics"]["participation_rate"] == 90
    assert by_name["مریم کریمی"]["metrics"]["delta_vs_previous_semester"] is None
    assert by_name["مریم کریمی"]["low_sample"] is True
    assert by_name["زهرا نوری"]["metrics"]["weighted_average"] == Decimal("2.00")
    assert by_name["زهرا نوری"]["metrics"]["delta_vs_previous_semester"] == Decimal("1.00")
    assert by_name["زهرا نوری"]["metrics"]["lowest_question_average"] == Decimal("2.00")
    assert by_name["زهرا نوری"]["low_sample"] is False
    # D has no eligible class: it is not part of the metric list at all.
    assert "حسین محمدی" not in by_name

    # Only eligible classes get metrics; the open class of D is skipped.
    assert len(bundle["classes"]) == 3
    classes = {row["course_name"]: row for row in bundle["classes"]}
    assert classes["مبانی"]["metrics"] == {
        "average": Decimal("4.00"),
        "participation_rate": 83,
        "response_count": 10,
        "lowest_question_average": Decimal("4.00"),
    }
    assert classes["شبکه"]["metrics"]["average"] == Decimal("2.00")
    assert classes["شبکه"]["metrics"]["response_count"] == 10
    assert bundle["skipped_no_data"] == 2  # professor D + D's open class
    assert bundle["skipped_professors"] == 1
    assert bundle["skipped_classes"] == 1


def test_low_sample_professor_gets_insufficient_data_without_rule_evaluation():
    data = _build_dataset()
    admin = data["admin"]
    run = decisions.run_decisions(data["active"].id, admin.id)
    logs = (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == run.id)
        .all()
    )
    by_subject = {
        (log.subject_type, log.professor_id, log.class_evaluation_id): log for log in logs
    }
    low = by_subject[("PROFESSOR", data["professors"]["B"].id, None)]
    assert low.level == LEVEL_INSUFFICIENT_DATA
    assert low.matched_rules == []
    assert low.primary_recommendation == decisions.INSUFFICIENT_RECOMMENDATION
    assert "9" in low.explanation and "10" in low.explanation
    assert "کمتر از" in low.explanation
    assert low.metrics_snapshot["weighted_average"] == 1.0
    assert low.metrics_snapshot["eligible_responses"] == 9

    # Ten responses are evaluated normally.
    ten = by_subject[("PROFESSOR", data["professors"]["A"].id, None)]
    assert ten.level == LEVEL_EXCELLENT
    assert [entry["name"] for entry in ten.matched_rules] == ["عملکرد عالی"]
    assert ten.primary_recommendation == (
        "پیشنهاد می‌شود از تجربه این استاد برای بهبود سایر دروس استفاده و از او تقدیر شود."
    )
    assert ten.explanation == "میانگین وزنی 4 بیشتر یا مساوی 3.25 است"

    weak = by_subject[("PROFESSOR", data["professors"]["C"].id, None)]
    assert weak.level == LEVEL_ATTENTION
    assert [entry["name"] for entry in weak.matched_rules] == ["میانگین پایین‌تر از حد انتظار"]
    assert weak.explanation == "میانگین وزنی 2 کمتر از 2.5 است"

    # Class rules: B's class is critical and also weak on the lowest question.
    class_logs = [log for log in logs if log.subject_type == "CLASS"]
    assert len(class_logs) == 3
    class_by_eval = {log.class_evaluation_id: log for log in class_logs}
    for log in class_logs:
        assert log.run_id == run.id
    critical_class = next(
        log for log in class_logs if log.level == LEVEL_CRITICAL
    )
    assert [entry["name"] for entry in critical_class.matched_rules] == [
        "میانگین کلاس بسیار پایین",
        "میانگین کلاس پایین",
        "ضعف در یک پرسش",
    ]
    assert critical_class.explanation == "میانگین کلاس 1 کمتر از 1.75 است"
    excellent_class = next(log for log in class_logs if log.level == LEVEL_EXCELLENT)
    assert excellent_class.explanation == "میانگین کلاس 4 بیشتر یا مساوی 3.25 است"

    assert run.counts["professors_decided"] == 3
    assert run.counts["classes_decided"] == 3
    assert run.counts["skipped_no_data"] == 2
    assert run.counts["levels"] == {
        "CRITICAL": 1,
        "ATTENTION": 2,
        "INSUFFICIENT_DATA": 1,
        "NORMAL": 0,
        "EXCELLENT": 2,
    }
    # Nothing was recorded for D or its open class.
    assert ("PROFESSOR", data["professors"]["D"].id, None) not in by_subject
    assert None not in class_by_eval


def test_editing_or_deactivating_a_rule_never_changes_a_saved_snapshot():
    data = _build_dataset()
    run = decisions.run_decisions(data["active"].id, data["admin"].id)
    log = (
        db.session.query(RecommendationLog)
        .filter(
            RecommendationLog.run_id == run.id,
            RecommendationLog.professor_id == data["professors"]["A"].id,
        )
        .one()
    )
    before = {
        "level": log.level,
        "metrics_snapshot": dict(log.metrics_snapshot),
        "matched_rules": [dict(entry) for entry in log.matched_rules],
        "primary_recommendation": log.primary_recommendation,
        "explanation": log.explanation,
    }
    rule = (
        db.session.query(DecisionRule)
        .filter(DecisionRule.name == "عملکرد عالی")
        .one()
    )
    old_rule_id = rule.id
    decisions.update_rule(
        rule,
        _form(
            name="عملکرد عالی",
            metric="weighted_average",
            operator="GTE",
            threshold_min="3.25",
            level="EXCELLENT",
            recommendation_text="متن ویرایش‌شدهٔ قانون برای آزمون",
            priority=str(rule.priority),
        ),
    )
    decisions.set_rule_active(rule, False)
    db.session.expire_all()
    saved = db.session.get(RecommendationLog, log.id)
    assert saved.matched_rules == before["matched_rules"]
    assert saved.matched_rules[0]["rule_id"] == old_rule_id
    assert saved.matched_rules[0]["recommendation_text"] != "متن ویرایش‌شدهٔ قانون برای آزمون"
    assert saved.metrics_snapshot == before["metrics_snapshot"]
    assert saved.primary_recommendation == before["primary_recommendation"]
    assert saved.explanation == before["explanation"]
    assert saved.level == before["level"]


def test_second_run_leaves_the_first_intact_and_reflects_new_rules():
    data = _build_dataset()
    first = decisions.run_decisions(data["active"].id, data["admin"].id)
    first_logs = (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == first.id)
        .order_by(RecommendationLog.id.asc())
        .all()
    )
    first_state = {
        log.id: (
            log.level,
            dict(log.metrics_snapshot),
            [dict(entry) for entry in log.matched_rules],
            log.primary_recommendation,
            log.explanation,
        )
        for log in first_logs
    }
    rule = (
        db.session.query(DecisionRule)
        .filter(DecisionRule.name == "عملکرد عالی")
        .one()
    )
    decisions.set_rule_active(rule, False)

    second = decisions.run_decisions(data["active"].id, data["admin"].id)
    assert second.id != first.id
    assert db.session.query(DecisionRun).count() == 2
    assert (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == first.id)
        .count()
        == len(first_logs)
    )
    for log in first_logs:
        db.session.refresh(log)
        assert (
            log.level,
            dict(log.metrics_snapshot),
            [dict(entry) for entry in log.matched_rules],
            log.primary_recommendation,
            log.explanation,
        ) == first_state[log.id]

    second_logs = (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == second.id)
        .all()
    )
    second_professor_a = next(
        log for log in second_logs if log.professor_id == data["professors"]["A"].id
    )
    assert second_professor_a.level == LEVEL_NORMAL
    assert second_professor_a.matched_rules == []
    assert second_professor_a.primary_recommendation == "نیاز به اقدام خاصی نیست"
    # The low-sample decision is unchanged by rule edits.
    second_professor_b = next(
        log for log in second_logs if log.professor_id == data["professors"]["B"].id
    )
    assert second_professor_b.level == LEVEL_INSUFFICIENT_DATA


def test_only_review_fields_change_and_review_validates_note_length():
    data = _build_dataset()
    run = decisions.run_decisions(data["active"].id, data["admin"].id)
    log = (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == run.id)
        .first()
    )
    snapshot = (
        log.subject_type,
        log.professor_id,
        log.class_evaluation_id,
        log.level,
        dict(log.metrics_snapshot),
        [dict(entry) for entry in log.matched_rules],
        log.primary_recommendation,
        log.explanation,
        log.run_id,
    )
    reviewed = decisions.review_log(
        log,
        status=REVIEW_ACCEPTED,
        note="با استاد جلسه هماهنگ شد.",
        admin_id=data["admin"].id,
    )
    assert reviewed.review_status == REVIEW_ACCEPTED
    assert reviewed.review_note == "با استاد جلسه هماهنگ شد."
    assert reviewed.reviewed_by_admin_id == data["admin"].id
    assert reviewed.reviewed_at is not None
    db.session.refresh(reviewed)
    assert (
        reviewed.subject_type,
        reviewed.professor_id,
        reviewed.class_evaluation_id,
        reviewed.level,
        dict(reviewed.metrics_snapshot),
        [dict(entry) for entry in reviewed.matched_rules],
        reviewed.primary_recommendation,
        reviewed.explanation,
        reviewed.run_id,
    ) == snapshot

    before_status = reviewed.review_status
    with pytest.raises(ServiceError):
        decisions.review_log(
            reviewed,
            status=REVIEW_DISMISSED,
            note="x" * 501,
            admin_id=data["admin"].id,
        )
    db.session.rollback()
    db.session.refresh(reviewed)
    assert reviewed.review_status == before_status

    with pytest.raises(ServiceError):
        decisions.review_log(
            reviewed, status="UNKNOWN", note="", admin_id=data["admin"].id
        )

    # Back to pending clears the reviewer and time again.
    reviewed = decisions.review_log(
        reviewed, status=REVIEW_PENDING, note="", admin_id=data["admin"].id
    )
    assert reviewed.review_note is None
    assert reviewed.reviewed_by_admin_id is None
    assert reviewed.reviewed_at is None

    # The service accepts no snapshot keyword at all.
    with pytest.raises(TypeError):
        decisions.review_log(
            reviewed,
            status=REVIEW_DISMISSED,
            note="",
            admin_id=data["admin"].id,
            level=LEVEL_CRITICAL,
        )


def test_exactly_one_subject_is_enforced_by_the_database_check():
    data = _build_dataset()
    run = decisions.run_decisions(data["active"].id, data["admin"].id)
    base = {
        "run_id": run.id,
        "level": LEVEL_NORMAL,
        "metrics_snapshot": {},
        "matched_rules": [],
        "primary_recommendation": "آزمون",
        "explanation": "آزمون",
        "review_status": "PENDING",
    }
    invalid_rows = [
        {"subject_type": "PROFESSOR", "professor_id": None, "class_evaluation_id": None},
        {
            "subject_type": "PROFESSOR",
            "professor_id": data["professors"]["A"].id,
            "class_evaluation_id": ClassEvaluations.query.first().id,
        },
        {
            "subject_type": "CLASS",
            "professor_id": data["professors"]["A"].id,
            "class_evaluation_id": None,
        },
        {
            "subject_type": "CLASS",
            "professor_id": data["professors"]["A"].id,
            "class_evaluation_id": ClassEvaluations.query.first().id,
        },
    ]
    for invalid in invalid_rows:
        db.session.add(RecommendationLog(**base, **invalid))
        with pytest.raises(IntegrityError):
            db.session.flush()
        db.session.rollback()


def test_simulation_is_read_only_and_matches_a_real_run():
    data = _build_dataset()
    before_runs = db.session.query(DecisionRun).count()
    before_logs = db.session.query(RecommendationLog).count()
    draft = {
        "scope": "PROFESSOR",
        "metric": "weighted_average",
        "operator": "LT",
        "threshold_min": "2.5",
        "threshold_max": "",
    }
    result = decisions.simulate_rule(draft, data["active"].id)
    assert result["ok"] is True
    assert result["count"] == 1
    assert [match["name"] for match in result["matches"]] == ["زهرا نوری"]
    assert result["matches"][0]["value_text"] == "2"
    assert result["condition_text"] == "میانگین وزنی کمتر از 2.5"
    # B (1.00, nine responses) is low-sample: no rule is evaluated for B, so
    # the simulation excludes B exactly like a real run does.
    assert "مریم کریمی" not in [match["name"] for match in result["matches"]]
    assert db.session.query(DecisionRun).count() == before_runs
    assert db.session.query(RecommendationLog).count() == before_logs

    run = decisions.run_decisions(data["active"].id, data["admin"].id)
    logs = (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == run.id)
        .all()
    )
    matched_names = set()
    for log in logs:
        if log.subject_type == "PROFESSOR" and log.matched_rules:
            professor = db.session.get(Professors, log.professor_id)
            if any(
                entry["condition_text"] == "میانگین وزنی کمتر از 2.5"
                for entry in log.matched_rules
            ):
                matched_names.add(f"{professor.first_name} {professor.last_name}")
    assert matched_names == {"زهرا نوری"}

    # Class simulation: A's class (4.00) matches >= 3.25; C's class (2.00) does not.
    class_result = decisions.simulate_rule(
        {
            "scope": "CLASS",
            "metric": "average",
            "operator": "GTE",
            "threshold_min": "3.25",
            "threshold_max": "",
        },
        data["active"].id,
    )
    assert class_result["ok"] is True
    assert [match["name"] for match in class_result["matches"]] == [
        "مبانی · گروه 01 · علی رضایی"
    ]

    invalid = decisions.simulate_rule(
        {
            "scope": "PROFESSOR",
            "metric": "weighted_average",
            "operator": "BETWEEN",
            "threshold_min": "3",
            "threshold_max": "2",
        },
        data["active"].id,
    )
    assert invalid["ok"] is False
    assert invalid["count"] == 0
    assert "بزرگ‌تر" in invalid["error"]
    assert decisions.simulate_rule(draft, 9999)["ok"] is False
    assert db.session.query(RecommendationLog).count() == before_logs + 6


# ---------------------------------------------------------------------------
# Integration through the admin routes with controlled answers
# ---------------------------------------------------------------------------


def _login_admin(app):
    client = app.test_client()
    response = client.post("/login", data={"code": "admin", "password": "admin123"})
    assert response.status_code == 302
    return client


def _level_count(html, key):
    match = re.search(
        rf'data-level="{key}".*?<bdi[^>]*>(\d+)</bdi>', html, re.S
    )
    assert match, f"level {key} missing from the summary strip"
    return int(match.group(1))


def _rendered_titles(html):
    body = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    assert body, "the recommendation table is missing"
    return [
        re.sub(r"\s+", " ", title).strip()
        for title in re.findall(
            r'<a class="row-link"[^>]*>(.*?)</a>', body.group(1), re.S
        )
    ]


def _evaluation_by_course(course_name):
    from app.models import ClassEvaluations

    return (
        db.session.query(ClassEvaluations)
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .filter(Courses.name == normalize_label(course_name))
        .one()
    )


def test_routes_render_levels_texts_explanations_counts_and_order_from_controlled_data(app):
    data = _build_dataset()
    client = _login_admin(app)
    response = client.post(
        "/admin/decisions/run", data={"semester": str(data["active"].id)}
    )
    assert response.status_code == 302
    run = db.session.query(DecisionRun).one()
    location = response.headers["Location"]
    assert f"run={run.id}" in location

    html = client.get(location).get_data(as_text=True)
    assert "6 پیشنهاد پیدا شد." in html
    assert 'data-pending-count>6<' in html
    assert "2 مورد به دلیل نبود داده کافی بررسی نشد." in html
    assert _level_count(html, "CRITICAL") == 1
    assert _level_count(html, "ATTENTION") == 2
    assert _level_count(html, "INSUFFICIENT_DATA") == 1
    assert _level_count(html, "NORMAL") == 0
    assert _level_count(html, "EXCELLENT") == 2
    assert _rendered_titles(html) == [
        "الگوریتم · گروه 03 · مریم کریمی",
        "زهرا نوری",
        "شبکه · گروه 04 · زهرا نوری",
        "مریم کریمی",
        "علی رضایی",
        "مبانی · گروه 01 · علی رضایی",
    ]
    # Primary recommendation texts are the subtitle of each row.
    assert "پیشنهاد می‌شود جلسه بررسی فوری با استاد برگزار و برنامه بهبود برای این کلاس تدوین شود." in html
    assert "پیشنهاد می‌شود نتایج با استاد مرور و حمایت آموزشی در نظر گرفته شود." in html
    assert decisions.INSUFFICIENT_RECOMMENDATION in html
    assert "پیشنهاد می‌شود نتایج این کلاس با استاد مرور و حمایت آموزشی در نظر گرفته شود." in html
    assert "پیشنهاد می‌شود از تجربه این استاد برای بهبود سایر دروس استفاده و از او تقدیر شود." in html
    assert "پیشنهاد می‌شود از تجربه این کلاس برای بهبود سایر کلاس‌ها استفاده شود." in html

    # No student field or student identifier appears in any snapshot or page.
    log_columns = {column.name for column in RecommendationLog.__table__.columns}
    assert not any("student" in name.lower() for name in log_columns)
    for log in db.session.query(RecommendationLog).all():
        assert all("student" not in key.lower() for key in log.metrics_snapshot)
        for entry in log.matched_rules:
            assert set(entry) == {
                "rule_id",
                "name",
                "condition_text",
                "recommendation_text",
                "level",
            }
            assert "student" not in str(entry).lower()
        assert "7001" not in log.explanation and "دانشجوی" not in log.explanation
    assert "7001" not in html and "7002" not in html
    assert "شماره 1" not in html

    # Detail of the CRITICAL class: explanation, all matched rules in priority order.
    critical_log = next(
        log
        for log in db.session.query(RecommendationLog).all()
        if log.level == LEVEL_CRITICAL
    )
    detail = client.get(f"/admin/decisions/{critical_log.id}").get_data(as_text=True)
    assert "الگوریتم · گروه 03 · مریم کریمی" in detail
    assert "میانگین کلاس 1 کمتر از 1.75 است" in detail
    rule_names = re.findall(r'data-matched-rule="\d+">.*?<strong[^>]*>(.*?)</strong>', detail, re.S)
    assert rule_names == [
        "میانگین کلاس بسیار پایین",
        "میانگین کلاس پایین",
        "ضعف در یک پرسش",
    ]
    for condition in (
        "میانگین کلاس کمتر از 1.75",
        "میانگین کلاس کمتر از 2.5",
        "کمترین میانگین پرسش کمتر از 2",
    ):
        assert condition in detail
    assert f'href="/admin/reports/classes/{critical_log.class_evaluation_id}"' in detail
    assert 'data-metric-value="average">1<' in detail
    assert 'data-metric-value="response_count">9<' in detail
    assert 'data-metric-value="participation_rate">90<' in detail
    assert 'data-metric-value="lowest_question_average">1<' in detail

    # Detail of an ATTENTION professor (10 responses) with its delta metric.
    prof_c = data["professors"]["C"]
    attention_log = (
        db.session.query(RecommendationLog)
        .filter_by(professor_id=prof_c.id)
        .one()
    )
    assert attention_log.level == LEVEL_ATTENTION
    detail = client.get(f"/admin/decisions/{attention_log.id}").get_data(as_text=True)
    assert "زهرا نوری" in detail
    assert "میانگین وزنی 2 کمتر از 2.5 است" in detail
    assert "میانگین پایین‌تر از حد انتظار" in detail
    assert "پیشنهاد می‌شود نتایج با استاد مرور و حمایت آموزشی در نظر گرفته شود." in detail
    assert f'href="/admin/reports/professors/{prof_c.id}"' in detail
    assert 'data-metric-value="weighted_average">2<' in detail
    assert 'data-metric-value="participation_rate">100<' in detail
    assert 'data-metric-value="eligible_responses">10<' in detail
    assert 'data-metric-value="delta_vs_previous_semester">1<' in detail
    assert 'data-metric-value="lowest_question_average">2<' in detail

    # Nine responses: INSUFFICIENT_DATA with no rule evaluated and the reason.
    prof_b = data["professors"]["B"]
    low_log = (
        db.session.query(RecommendationLog)
        .filter_by(professor_id=prof_b.id)
        .one()
    )
    assert low_log.level == LEVEL_INSUFFICIENT_DATA
    assert low_log.matched_rules == []
    detail = client.get(f"/admin/decisions/{low_log.id}").get_data(as_text=True)
    assert "مریم کریمی" in detail
    assert "تعداد پاسخ‌های واجد شرایط (9) کمتر از 10 است" in detail
    assert "data-insufficient-note" in detail
    assert "data-matched-rule" not in detail
    assert 'data-metric-value="eligible_responses">9<' in detail

    # The open class of D is not decided and carries no recommendation numbers.
    open_evaluation = _evaluation_by_course("سیستم عامل")
    assert (
        db.session.query(RecommendationLog)
        .filter_by(class_evaluation_id=open_evaluation.id)
        .count()
        == 0
    )
    assert "سیستم عامل" not in html
    assert "حسین محمدی" not in html
    report = client.get(f"/admin/reports/classes/{open_evaluation.id}").get_data(as_text=True)
    assert "هنوز باز است" in report
    assert "میانگین" not in report or "پس از پایان مهلت" in report
    assert "1.00" not in report and ">1<" not in report


def test_route_rule_edit_and_new_run_keep_the_old_run_and_apply_new_rules(app):
    data = _build_dataset()
    client = _login_admin(app)
    first_response = client.post(
        "/admin/decisions/run", data={"semester": str(data["active"].id)}
    )
    first = db.session.query(DecisionRun).one()
    assert first.id in first_response.headers["Location"]
    prof_a = data["professors"]["A"]
    old_log = (
        db.session.query(RecommendationLog)
        .filter_by(run_id=first.id, professor_id=prof_a.id)
        .one()
    )
    old_detail = client.get(f"/admin/decisions/{old_log.id}").get_data(as_text=True)
    assert "عملکرد عالی" in old_detail
    assert "پیشنهاد می‌شود از تجربه این استاد برای بهبود سایر دروس استفاده و از او تقدیر شود." in old_detail

    rule = (
        db.session.query(DecisionRule)
        .filter_by(name="عملکرد عالی")
        .one()
    )
    toggle = client.post(f"/admin/decisions/rules/{rule.id}/toggle")
    assert toggle.status_code == 302
    db.session.refresh(rule)
    assert rule.is_active is False

    # The saved run and its detail page did not change after the rule was deactivated.
    old_list = client.get(
        f"/admin/decisions?semester={data['active'].id}&run={first.id}"
    ).get_data(as_text=True)
    assert _level_count(old_list, "EXCELLENT") == 2
    assert _rendered_titles(old_list)[-1] == "مبانی · گروه 01 · علی رضایی"
    old_detail_again = client.get(f"/admin/decisions/{old_log.id}").get_data(as_text=True)
    assert "عملکرد عالی" in old_detail_again
    assert "پیشنهاد می‌شود از تجربه این استاد برای بهبود سایر دروس استفاده و از او تقدیر شود." in old_detail_again
    assert 'data-matched-rule' in old_detail_again

    # A new run reflects the deactivated rule.
    second_response = client.post(
        "/admin/decisions/run", data={"semester": str(data["active"].id)}
    )
    assert second_response.status_code == 302
    second = (
        db.session.query(DecisionRun)
        .filter(DecisionRun.id != first.id)
        .one()
    )
    assert f"run={second.id}" in second_response.headers["Location"]
    new_list = client.get(second_response.headers["Location"]).get_data(as_text=True)
    assert _level_count(new_list, "NORMAL") == 1
    assert _level_count(new_list, "EXCELLENT") == 1
    new_log = (
        db.session.query(RecommendationLog)
        .filter_by(run_id=second.id, professor_id=prof_a.id)
        .one()
    )
    assert new_log.level == LEVEL_NORMAL
    assert new_log.primary_recommendation == "نیاز به اقدام خاصی نیست"
    assert new_log.matched_rules == []
    new_detail = client.get(f"/admin/decisions/{new_log.id}").get_data(as_text=True)
    assert "نیاز به اقدام خاصی نیست" in new_detail
    assert "عملکرد عالی" not in new_detail
    # The first run is still there and still shows its old snapshot.
    assert db.session.query(RecommendationLog).filter_by(run_id=first.id).count() == 6
    assert db.session.get(RecommendationLog, old_log.id).primary_recommendation == (
        "پیشنهاد می‌شود از تجربه این استاد برای بهبود سایر دروس استفاده و از او تقدیر شود."
    )


def test_run_and_review_posts_require_csrf_and_unknown_logs_404(tmp_path):
    csrf_app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "csrf-decisions",
            "WTF_CSRF_ENABLED": True,
            "TESTING": True,
        }
    )
    with csrf_app.app_context():
        db.create_all()
        admin = Users(
            username="admin",
            password_hash=generate_password_hash("admin123"),
            role="ADMIN",
            status="ACTIVE",
        )
        professor_user = _account("9101", "PROFESSOR")
        professor = Professors(
            user_id=professor_user.id,
            personnel_code="9101",
            first_name="علی",
            last_name="آزمون",
        )
        db.session.add_all([admin, professor])
        db.session.commit()
        semester = _semester(
            active=True, title="نیم‌سال آزمون", start_year=1405, start_month=7
        )
        run = DecisionRun(
            semester_id=semester.id,
            created_by_admin_id=admin.id,
            counts={"professors_decided": 1, "classes_decided": 0, "skipped_no_data": 0, "levels": {}},
        )
        db.session.add(run)
        db.session.flush()
        log = RecommendationLog(
            run_id=run.id,
            subject_type="PROFESSOR",
            professor_id=professor.id,
            level="NORMAL",
            metrics_snapshot={"weighted_average": 3.0},
            matched_rules=[],
            primary_recommendation="نیاز به اقدام خاصی نیست",
            explanation="هیچ قانون فعالی مطابقت ندارد",
            review_status="PENDING",
        )
        db.session.add(log)
        db.session.commit()
        log_id, admin_id = log.id, admin.id
        client = csrf_app.test_client()
        login_page = client.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', login_page).group(1)
        assert client.post(
            "/login",
            data={"code": "admin", "password": "admin123", "csrf_token": token},
        ).status_code == 302
        # No CSRF token → 400 on both decision POSTs.
        assert client.post("/admin/decisions/run", data={"semester": "1"}).status_code == 400
        assert (
            client.post(
                f"/admin/decisions/{log_id}/review",
                data={"review_status": "ACCEPTED", "review_note": ""},
            ).status_code
            == 400
        )
        # With the token: the run without eligible data redirects with a flash,
        # an unknown log is 404 and the review is saved. Login cleared the
        # session token, and the test shares one app context across requests,
        # so drop the cached token from g before rendering the fresh page.
        from flask import g

        g.pop("csrf_token", None)
        page = client.get("/admin/decisions").get_data(as_text=True)
        page_token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        run_response = client.post(
            "/admin/decisions/run",
            data={
                "semester": str(semester.id),
                "csrf_token": page_token,
                "next": "/admin/decisions?semester=1",
            },
        )
        assert run_response.status_code == 302
        ok_page = client.post(
            f"/admin/decisions/unknown-id/review",
            data={"review_status": "ACCEPTED", "csrf_token": page_token},
        )
        assert ok_page.status_code == 404
        detail = client.get(f"/admin/decisions/{log_id}").get_data(as_text=True)
        assert 'name="csrf_token"' in detail
        review = client.post(
            f"/admin/decisions/{log_id}/review",
            data={
                "review_status": "ACCEPTED",
                "review_note": "تایید شد",
                "csrf_token": page_token,
                "next": f"/admin/decisions/{log_id}",
            },
        )
        assert review.status_code == 302
        db.session.expire_all()
        saved = db.session.get(RecommendationLog, log_id)
        assert saved.review_status == "ACCEPTED"
        assert saved.review_note == "تایید شد"
        assert saved.reviewed_by_admin_id == admin_id
        assert saved.reviewed_at is not None
        db.session.remove()
        db.drop_all()
