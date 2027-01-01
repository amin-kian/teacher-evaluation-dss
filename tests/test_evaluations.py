"""Question sets, class evaluations and their administrator pages."""

import re
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    AnswerOptions,
    Answers,
    ClassEvaluations,
    ClassOfferings,
    Courses,
    Departments,
    EvaluationParticipation,
    EvaluationSubmissions,
    Professors,
    QuestionSets,
    Questions,
    Semesters,
    Students,
    Users,
)
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services import scoring
from app.services.errors import ServiceError
from app.services.semesters import parse_jalali_date
from app.utils.search import normalize_label
from app.utils.times import tehran_to_storage, utc_now_naive
from config import TestingConfig


# A fixed naive-UTC "now" inside the demo window used by the helpers below.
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
    return client.post(
        "/login", data={"code": code, "password": password}
    )


def login_admin(client):
    response = client.post("/login", data={"code": "admin", "password": "admin123"})
    assert response.status_code == 302
    response = client.get("/admin")
    assert response.status_code == 200


def add_staff(role="PROFESSOR", code="9001", first="علی", last="رضایی"):
    user = Users(
        username=code,
        password_hash=generate_password_hash("Demo@1234"),
        role=role,
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.flush()
    model = Students if role == "STUDENT" else Professors
    identity = "student_number" if role == "STUDENT" else "personnel_code"
    profile = model(
        user_id=user.id,
        **{identity: code},
        first_name=first,
        last_name=last,
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def add_offering(
    *, course_code="COMP101", class_code="01", code="9001", active=True, semester=None
):
    department = (
        db.session.query(Departments).filter_by(code="COMP").first()
        or Departments(name=normalize_label("کامپیوتر"), code="COMP", is_active=True)
    )
    db.session.add(department)
    db.session.flush()
    course = (
        db.session.query(Courses).filter_by(course_code=course_code).first()
        or Courses(
            department_id=department.id,
            name=normalize_label("مبانی برنامه‌نویسی"),
            course_code=course_code,
            is_active=True,
        )
    )
    db.session.add(course)
    professor = (
        db.session.query(Professors).filter_by(personnel_code=code).first()
        or add_staff(role="PROFESSOR", code=code, first="علی", last="رضایی")
    )
    if semester is None:
        semester = (
            db.session.query(Semesters).filter_by(is_active=True).first()
            or Semesters(
                title=normalize_label("نیم‌سال اول ۱۴۰۵-۱۴۰۶"),
                start_date=parse_jalali_date(1405, 7, 1),
                end_date=parse_jalali_date(1405, 11, 10),
                is_active=True,
            )
        )
        db.session.add(semester)
    db.session.flush()
    offering = ClassOfferings(
        course_id=course.id,
        professor_id=professor.id,
        semester_id=semester.id,
        class_code=class_code,
        is_active=active,
    )
    db.session.add(offering)
    db.session.commit()
    return offering


def add_set(*, title="پرسش‌نامه ارزشیابی", version="نسخه ۱", questions=2, publish=True):
    question_set = question_set_service.create_question_set(
        title=title, version=version, description="توضیح"
    )
    for index in range(questions):
        question_set_service.add_question(
            question_set, text=f"سؤال شماره {index + 1} درباره تدریس"
        )
    if publish:
        question_set_service.publish_question_set(question_set)
    db.session.refresh(question_set)
    return question_set


def add_evaluation(offering=None, question_set=None, *, status="OPEN", state="open"):
    offering = offering or add_offering()
    question_set = question_set or add_set()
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
        status=status,
    )
    db.session.add(evaluation)
    db.session.commit()
    return evaluation, offering, question_set


def add_live_evaluation(offering=None, question_set=None, *, status="OPEN"):
    """Evaluation whose window contains the real current time (route tests)."""
    offering = offering or add_offering()
    question_set = question_set or add_set()
    moment = utc_now_naive()
    evaluation = ClassEvaluations(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=moment - timedelta(days=1),
        closes_at=moment + timedelta(days=5),
        status=status,
    )
    db.session.add(evaluation)
    db.session.commit()
    return evaluation, offering, question_set


def answer_map(question_set_id, score=4):
    detail = question_set_service.question_set_detail(question_set_id)
    mapping = {}
    for question, options in detail[1]:
        if question.is_active:
            option = next(item for item in options if item.score == score)
            mapping[question.id] = option.id
    return mapping


def submit(evaluation, question_set, *, score=4, now=NOW):
    submission = EvaluationSubmissions(
        class_evaluation_id=evaluation.id,
        submitted_on=now.date(),
    )
    db.session.add(submission)
    db.session.flush()
    for question_id, option_id in answer_map(question_set.id, score).items():
        db.session.add(
            Answers(
                submission_id=submission.id,
                question_id=question_id,
                answer_option_id=option_id,
            )
        )
    db.session.commit()
    return submission


# ---------------------------------------------------------------------------
# State derivation and lifecycle
# ---------------------------------------------------------------------------


def test_effective_state_derives_from_status_and_window():
    evaluation, _, _ = add_evaluation()
    assert evaluation.status == "OPEN"
    assert evaluation_service.effective_state(evaluation, NOW) == "OPEN"
    assert evaluation_service.is_open(evaluation, NOW) is True
    assert evaluation_service.can_open(evaluation, now=NOW) is False
    assert evaluation_service.can_close(evaluation) is True

    before = NOW - timedelta(days=3)
    after = NOW + timedelta(days=9)
    assert evaluation_service.effective_state(evaluation, before) == "SCHEDULED"
    assert evaluation_service.is_open(evaluation, before) is False
    assert evaluation_service.effective_state(evaluation, after) == "CLOSED"

    # The window bounds belong to the open interval: the first and the last
    # second of the window still accept answers.
    assert evaluation_service.effective_state(evaluation, evaluation.opens_at) == "OPEN"
    assert evaluation_service.effective_state(evaluation, evaluation.closes_at) == "OPEN"
    assert (
        evaluation_service.effective_state(
            evaluation, evaluation.closes_at + timedelta(seconds=1)
        )
        == "CLOSED"
    )

    evaluation.status = "CLOSED"
    assert evaluation_service.effective_state(evaluation, NOW) == "CLOSED"
    assert evaluation_service.can_open(evaluation, now=NOW) is True
    assert evaluation_service.can_close(evaluation) is False

    # Reopening needs a window that has not ended yet.
    ended, _, _ = add_evaluation(
        add_offering(class_code="02"),
        add_set(title="بسته‌شده", version="نسخه ۲"),
        state="ended",
        status="CLOSED",
    )
    assert evaluation_service.can_open(ended, now=NOW) is False
    evaluation.closes_at = NOW - timedelta(days=1)
    assert evaluation_service.can_open(evaluation, now=NOW) is False


def test_state_labels_and_badges_describe_every_visible_state():
    assert evaluation_service.STATUSES == ("OPEN", "CLOSED")
    assert evaluation_service.STATES == ("SCHEDULED", "OPEN", "CLOSED")
    assert evaluation_service.STATE_LABELS["SCHEDULED"] == "زمان‌بندی‌شده"
    assert evaluation_service.STATE_LABELS["OPEN"] == "باز"
    assert evaluation_service.STATE_LABELS["CLOSED"] == "بسته‌شده"
    for state in evaluation_service.STATES:
        assert evaluation_service.state_label(state)
        assert evaluation_service.state_badge(state) in (
            "PENDING",
            "ACTIVE",
            "INACTIVE",
        )
    assert [state for state, _ in evaluation_service.state_choices()] == list(
        evaluation_service.STATES
    )
    assert "ARCHIVED" not in evaluation_service.STATE_LABELS
    assert "ARCHIVED" not in evaluation_service.STATUSES
    assert "DRAFT" not in evaluation_service.STATE_LABELS
    assert "DRAFT" not in evaluation_service.STATUSES


def test_create_evaluation_validates_class_set_and_window():
    offering = add_offering()
    question_set = add_set()

    created = evaluation_service.create_evaluation(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=NOW,
        closes_at=NOW + timedelta(days=3),
    )
    assert created.status == "OPEN"
    assert created.opens_at == NOW
    assert created.closes_at == NOW + timedelta(days=3)
    assert evaluation_service.effective_state(created, NOW) == "OPEN"

    with pytest.raises(ServiceError) as duplicate:
        evaluation_service.create_evaluation(
            class_offering_id=offering.id,
            question_set_id=question_set.id,
            opens_at=NOW,
            closes_at=NOW + timedelta(days=3),
        )
    assert duplicate.value.field == "class_offering_id"
    assert "قبلاً" in str(duplicate.value)

    other = add_offering(class_code="02")
    inactive = add_offering(class_code="03", code="9002", active=False)
    draft_set = add_set(title="پیش‌نویس", version="نسخه ۲", publish=False)

    with pytest.raises(ServiceError) as inactive_error:
        evaluation_service.create_evaluation(
            class_offering_id=inactive.id,
            question_set_id=question_set.id,
            opens_at=NOW,
            closes_at=NOW + timedelta(days=3),
        )
    assert inactive_error.value.field == "class_offering_id"

    with pytest.raises(ServiceError) as unpublished:
        evaluation_service.create_evaluation(
            class_offering_id=other.id,
            question_set_id=draft_set.id,
            opens_at=NOW,
            closes_at=NOW + timedelta(days=3),
        )
    assert unpublished.value.field == "question_set_id"
    assert "منتشر" in str(unpublished.value)

    with pytest.raises(ServiceError) as reversed_window:
        evaluation_service.create_evaluation(
            class_offering_id=other.id,
            question_set_id=question_set.id,
            opens_at=NOW + timedelta(days=3),
            closes_at=NOW,
        )
    assert reversed_window.value.field == "closes_at"


def test_open_and_close_rules_including_window_end():
    evaluation, _, _ = add_evaluation(state="open")
    with pytest.raises(ServiceError) as already_open:
        evaluation_service.open_evaluation(evaluation, now=NOW)
    assert already_open.value.field == "status"
    assert evaluation_service.NOT_OPENABLE in str(already_open.value)

    evaluation_service.close_evaluation(evaluation)
    assert evaluation.status == "CLOSED"
    with pytest.raises(ServiceError) as already_closed:
        evaluation_service.close_evaluation(evaluation)
    assert already_closed.value.field == "status"

    # A closed evaluation may be reopened as long as its window is still ahead.
    evaluation_service.open_evaluation(evaluation, now=NOW)
    assert evaluation.status == "OPEN"
    assert evaluation_service.effective_state(evaluation, NOW) == "OPEN"

    ended, _, _ = add_evaluation(
        add_offering(class_code="04"),
        add_set(title="دوم", version="نسخه ۳"),
        status="CLOSED",
        state="ended",
    )
    with pytest.raises(ServiceError) as window_ended:
        evaluation_service.open_evaluation(ended, now=NOW)
    assert window_ended.value.field == "closes_at"
    assert "بازه زمانی" in str(window_ended.value)


def test_open_requires_a_published_set_with_an_active_question():
    evaluation, _, question_set = add_evaluation(status="CLOSED", state="open")
    db.session.query(Questions).filter(
        Questions.question_set_id == question_set.id
    ).update({Questions.is_active: False}, synchronize_session="fetch")
    db.session.commit()
    with pytest.raises(ServiceError) as no_questions:
        evaluation_service.open_evaluation(evaluation, now=NOW)
    assert "حداقل یک سؤال فعال" in str(no_questions.value)

    db.session.query(QuestionSets).filter(QuestionSets.id == question_set.id).update(
        {QuestionSets.status: "ARCHIVED"}, synchronize_session="fetch"
    )
    db.session.commit()
    db.session.refresh(evaluation)
    with pytest.raises(ServiceError) as archived_set:
        evaluation_service.open_evaluation(evaluation, now=NOW)
    assert "منتشر" in str(archived_set.value)


def test_submissions_lock_class_and_set_but_never_the_window():
    evaluation, offering, question_set = add_evaluation(status="OPEN", state="open")
    other = add_offering(class_code="05")
    other_set = add_set(title="دیگر", version="نسخه ۴")

    evaluation_service.update_evaluation(
        evaluation,
        class_offering_id=other.id,
        question_set_id=other_set.id,
        opens_at=NOW - timedelta(days=1),
        closes_at=NOW + timedelta(days=6),
    )
    assert evaluation.class_offering_id == other.id
    assert evaluation.question_set_id == other_set.id

    submit(evaluation, other_set)
    assert evaluation_service.can_change_question_set(evaluation) is False

    with pytest.raises(ServiceError) as locked_class:
        evaluation_service.update_evaluation(
            evaluation,
            class_offering_id=offering.id,
            opens_at=NOW - timedelta(days=1),
            closes_at=NOW + timedelta(days=8),
        )
    assert locked_class.value.field == "class_offering_id"

    with pytest.raises(ServiceError) as locked_set:
        evaluation_service.update_evaluation(
            evaluation,
            question_set_id=question_set.id,
            opens_at=NOW - timedelta(days=1),
            closes_at=NOW + timedelta(days=8),
        )
    assert locked_set.value.field == "question_set_id"

    db.session.refresh(evaluation)
    future_closes = utc_now_naive() + timedelta(days=9)
    evaluation_service.update_evaluation(
        evaluation,
        opens_at=utc_now_naive() - timedelta(days=2),
        closes_at=future_closes,
    )
    assert evaluation.closes_at == future_closes
    assert evaluation.opens_at < evaluation.closes_at


# ---------------------------------------------------------------------------
# Bulk creation
# ---------------------------------------------------------------------------


def test_bulk_creation_only_covers_active_classes_of_the_active_semester():
    question_set = add_set()
    first = add_offering(class_code="01")
    add_offering(class_code="02")
    inactive = add_offering(class_code="03", active=False)
    other_semester = Semesters(
        title=normalize_label("نیم‌سال دوم ۱۴۰۵-۱۴۰۶"),
        start_date=parse_jalali_date(1406, 1, 10),
        end_date=parse_jalali_date(1406, 5, 20),
        is_active=False,
    )
    db.session.add(other_semester)
    db.session.commit()
    outside = add_offering(class_code="04", code="9003", semester=other_semester)

    first_existing, _, _ = add_evaluation(first, question_set, state="open")

    summary = evaluation_service.bulk_create_evaluations(
        question_set_id=question_set.id,
        opens_at=NOW,
        closes_at=NOW + timedelta(days=10),
        now=NOW,
    )
    assert summary["created"] == 1
    assert summary["skipped"] == 1
    assert "ارزشیابی ایجاد شد" in evaluation_service.format_bulk_summary(summary)

    created = db.session.get(ClassEvaluations, summary["ids"][0])
    assert created.class_offering_id != first.id
    assert created.question_set_id == question_set.id
    assert created.status == "OPEN"
    assert created.opens_at == NOW

    for offering in (inactive, outside):
        assert (
            db.session.query(ClassEvaluations)
            .filter(ClassEvaluations.class_offering_id == offering.id)
            .first()
            is None
        )
    assert db.session.get(ClassEvaluations, first_existing.id) is not None


def test_bulk_creation_only_covers_the_ticked_classes():
    question_set = add_set()
    ticked = add_offering(class_code="01")
    add_offering(class_code="02")
    add_offering(class_code="03")

    with pytest.raises(ServiceError) as no_selection:
        evaluation_service.bulk_create_evaluations(
            question_set_id=question_set.id,
            class_ids=[],
            now=NOW,
        )
    assert no_selection.value.field == "class_ids"
    assert evaluation_service.NO_CLASS_SELECTED in str(no_selection.value)

    with pytest.raises(ServiceError) as bad_value:
        evaluation_service.bulk_create_evaluations(
            question_set_id=question_set.id,
            class_ids=["abc"],
            now=NOW,
        )
    assert bad_value.value.field == "class_ids"

    summary = evaluation_service.bulk_create_evaluations(
        question_set_id=question_set.id,
        class_ids=[str(ticked.id)],
        now=NOW,
    )
    assert summary["created"] == 1
    assert summary["skipped"] == 0
    created = db.session.get(ClassEvaluations, summary["ids"][0])
    assert created.class_offering_id == ticked.id
    # Ticking a class that already has an evaluation counts as skipped.
    summary = evaluation_service.bulk_create_evaluations(
        question_set_id=question_set.id,
        class_ids=[str(ticked.id)],
        now=NOW,
    )
    assert (summary["created"], summary["skipped"]) == (0, 1)


def test_bulk_creation_defaults_window_and_requires_active_semester():
    question_set = add_set()
    add_offering()
    summary = evaluation_service.bulk_create_evaluations(
        question_set_id=question_set.id, now=NOW
    )
    assert summary["created"] == 1
    created = db.session.get(ClassEvaluations, summary["ids"][0])
    assert created.opens_at == NOW
    assert created.closes_at == NOW + timedelta(days=14)

    db.session.query(Semesters).update(
        {Semesters.is_active: False}, synchronize_session="fetch"
    )
    db.session.commit()
    with pytest.raises(ServiceError) as no_semester:
        evaluation_service.bulk_create_evaluations(
            question_set_id=question_set.id, now=NOW
        )
    assert no_semester.value.field == "semester_id"


# ---------------------------------------------------------------------------
# Anonymous submissions
# ---------------------------------------------------------------------------


def test_record_submission_validates_answers_and_stores_no_student_link():
    evaluation, _, question_set = add_evaluation(status="OPEN", state="open")
    answers = answer_map(question_set.id, score=4)
    detail = question_set_service.question_set_detail(question_set.id)

    with pytest.raises(ServiceError) as missing:
        evaluation_service.record_submission(evaluation, {}, now=NOW)
    assert missing.value.field == "answers"

    # An option that belongs to another question is refused.
    first_question, first_options = detail[1][0]
    other_option = next(
        option
        for option in detail[1][1][1]
        if option.id not in answers.values()
    )
    broken = dict(answers)
    broken[first_question.id] = other_option.id
    with pytest.raises(ServiceError) as invalid:
        evaluation_service.record_submission(evaluation, broken, now=NOW)
    assert invalid.value.field == "answers"

    submission = evaluation_service.record_submission(evaluation, answers, now=NOW)
    assert submission.submitted_on.isoformat() == "2026-04-20"
    columns = {column.name for column in EvaluationSubmissions.__table__.columns}
    assert "student_id" not in columns
    assert "submitted_at" not in columns
    assert "submitted_on" in columns
    assert {column.name for column in Answers.__table__.columns} == {
        "id",
        "submission_id",
        "question_id",
        "answer_option_id",
    }
    rows = (
        db.session.query(Answers)
        .filter(Answers.submission_id == submission.id)
        .all()
    )
    assert len(rows) == len(answers)

    scheduled, _, scheduled_set = add_evaluation(
        add_offering(class_code="06"),
        add_set(title="سوم", version="نسخه ۵"),
        state="scheduled",
    )
    with pytest.raises(ServiceError) as not_open:
        evaluation_service.record_submission(
            scheduled, answer_map(scheduled_set.id), now=NOW
        )
    assert not_open.value.field == "answers"
    assert evaluation_service.NOT_OPEN in str(not_open.value)


def test_participation_is_unique_per_student_and_stores_no_submission():
    evaluation, _, _ = add_evaluation(status="OPEN", state="open")
    student = add_staff(role="STUDENT", code="40001", first="سارا", last="احمدی")

    assert evaluation_service.has_participated(evaluation.id, student.id) is False
    evaluation_service.record_participation(evaluation, student.id)
    assert evaluation_service.has_participated(evaluation.id, student.id) is True
    with pytest.raises(ServiceError) as duplicate:
        evaluation_service.record_participation(evaluation, student.id)
    assert duplicate.value.field == "student_id"

    columns = {column.name for column in EvaluationParticipation.__table__.columns}
    assert columns == {"id", "class_evaluation_id", "student_id"}
    summary = scoring.class_result(evaluation, now=NOW)
    assert (summary["submissions"], summary["participants"]) == (0, 1)


# ---------------------------------------------------------------------------
# Results aggregation: the rule the whole application follows
# ---------------------------------------------------------------------------


def test_results_stay_hidden_until_three_anonymous_submissions():
    evaluation, _, question_set = add_evaluation(status="CLOSED", state="open")

    submit(evaluation, question_set, score=4)
    submit(evaluation, question_set, score=4)
    hidden = scoring.class_result(evaluation, now=NOW)
    assert hidden["submissions"] == 2
    assert hidden["visible"] is False
    assert hidden["minimum"] == 3

    submit(evaluation, question_set, score=1)
    shown = scoring.class_result(evaluation, now=NOW)
    assert shown["visible"] is True
    assert shown["state"] == "CLOSED"
    assert shown["participants"] == 0
    assert len(shown["questions"]) == 2
    for question in shown["questions"]:
        assert question["count"] == 3
        assert question["average"] == Decimal("3.00")
    assert shown["average"] == Decimal("3.00")


def test_open_evaluation_hides_its_numbers_even_with_three_answers():
    evaluation, _, question_set = add_evaluation(status="OPEN", state="open")
    for score in (4, 4, 4):
        submit(evaluation, question_set, score=score)

    hidden = scoring.class_result(evaluation, now=NOW)
    assert hidden["state"] == "OPEN"
    assert hidden["submissions"] == 3
    assert hidden["visible"] is False
    assert hidden["hidden_reason"] == scoring.HIDDEN_OPEN
    assert hidden["average"] is None
    assert all(question["average"] is None for question in hidden["questions"])
    assert all(row["count"] == 0 for row in hidden["distribution"])


def test_scoring_averages_only_the_answers_each_question_received():
    evaluation, _, question_set = add_evaluation(status="CLOSED", state="open")
    detail = question_set_service.question_set_detail(question_set.id)
    first_question, first_options = detail[1][0]
    second_question, _ = detail[1][1]
    option = next(item for item in first_options if item.score == 2)
    for _ in range(3):
        submission = EvaluationSubmissions(
            class_evaluation_id=evaluation.id, submitted_on=NOW.date()
        )
        db.session.add(submission)
        db.session.flush()
        db.session.add(
            Answers(
                submission_id=submission.id,
                question_id=first_question.id,
                answer_option_id=option.id,
            )
        )
    db.session.commit()

    summary = scoring.class_result(evaluation, now=NOW)
    # Every active question is listed, in order; the unanswered one has no
    # average and no count instead of inheriting the answered one's numbers.
    assert [question["id"] for question in summary["questions"]] == [
        first_question.id,
        second_question.id,
    ]
    assert summary["questions"][0]["average"] == Decimal("2.00")
    assert summary["questions"][0]["count"] == 3
    assert summary["questions"][1]["average"] is None
    assert summary["questions"][1]["count"] == 0
    assert summary["average"] == Decimal("2.00")
    assert summary["submissions"] == 3


# ---------------------------------------------------------------------------
# Question-set administrator routes
# ---------------------------------------------------------------------------


def test_question_set_routes_create_add_publish_and_lock_editing(client, admin):
    login_admin(client)
    response = client.post(
        "/admin/question-sets/new",
        data={"title": "پرسش‌نامه آزمایشی", "version": "نسخه ۱", "description": "توضیح"},
    )
    assert response.status_code == 302
    question_set = db.session.query(QuestionSets).one()
    assert question_set.status == "DRAFT"
    assert response.headers["Location"].endswith(f"/admin/question-sets/{question_set.id}")

    detail_page = client.get(f"/admin/question-sets/{question_set.id}")
    assert detail_page.status_code == 200
    html = detail_page.get_data(as_text=True)
    assert "پیش‌نویس" in html
    assert 'name="csrf_token"' in html

    added = client.post(
        f"/admin/question-sets/{question_set.id}/questions",
        data={"text": "کیفیت تدریس استاد چگونه است؟"},
        follow_redirects=True,
    )
    assert added.status_code == 200
    assert "سؤال به مجموعه اضافه شد" in added.get_data(as_text=True)
    question = db.session.query(Questions).one()
    assert question.display_order == 1
    assert question.is_active is True
    options = (
        db.session.query(AnswerOptions)
        .filter(AnswerOptions.question_id == question.id)
        .order_by(AnswerOptions.display_order.asc())
        .all()
    )
    assert [(option.text, option.score) for option in options] == [
        ("ضعیف", 1),
        ("متوسط", 2),
        ("خوب", 3),
        ("عالی", 4),
    ]

    published = client.post(
        f"/admin/question-sets/{question_set.id}/publish", follow_redirects=True
    )
    assert "مجموعه سؤالات منتشر شد" in published.get_data(as_text=True)
    db.session.refresh(question_set)
    assert question_set.status == "PUBLISHED"
    assert question_set.published_at is not None

    locked = client.post(
        f"/admin/question-sets/{question_set.id}/questions",
        data={"text": "سؤال تازه"},
        follow_redirects=True,
    )
    assert "قابل ویرایش نیست" in locked.get_data(as_text=True)
    assert db.session.query(Questions).count() == 1

    archived = client.post(
        f"/admin/question-sets/{question_set.id}/archive", follow_redirects=True
    )
    assert "بایگانی شد" in archived.get_data(as_text=True)
    db.session.refresh(question_set)
    assert question_set.status == "ARCHIVED"
    again = client.post(
        f"/admin/question-sets/{question_set.id}/archive", follow_redirects=True
    )
    assert "قبلاً بایگانی شده است" in again.get_data(as_text=True)


def test_question_set_options_are_fixed_and_draft_sets_delete(client, admin):
    login_admin(client)
    question_set = add_set(title="پیش‌نویس", version="نسخه ۲", publish=False)
    option = (
        db.session.query(AnswerOptions)
        .join(Questions, AnswerOptions.question_id == Questions.id)
        .filter(Questions.question_set_id == question_set.id)
        .first()
    )
    refused = client.post(
        f"/admin/options/{option.id}/edit",
        data={"text": "گزینه تازه", "score": "3"},
        follow_redirects=True,
    )
    assert "ثابت" in refused.get_data(as_text=True)
    db.session.refresh(option)
    assert option.text in {"ضعیف", "متوسط", "خوب", "عالی"}

    deleted = client.post(
        f"/admin/question-sets/{question_set.id}/delete", follow_redirects=True
    )
    assert "حذف شد" in deleted.get_data(as_text=True)
    assert db.session.get(QuestionSets, question_set.id) is None
    assert db.session.query(Questions).count() == 0
    assert db.session.query(AnswerOptions).count() == 0

    used = add_set(title="در حال استفاده", version="نسخه ۳", publish=False)
    add_evaluation(question_set=used)
    in_use = client.post(
        f"/admin/question-sets/{used.id}/delete", follow_redirects=True
    )
    assert "قابل حذف نیست" in in_use.get_data(as_text=True)
    assert db.session.get(QuestionSets, used.id) is not None


def test_question_set_question_reorder_toggle_and_delete(client, admin):
    login_admin(client)
    question_set = add_set(publish=False)
    questions = (
        db.session.query(Questions)
        .filter(Questions.question_set_id == question_set.id)
        .order_by(Questions.display_order.asc())
        .all()
    )
    first, second = questions

    client.post(f"/admin/questions/{second.id}/move", data={"direction": "up"})
    db.session.refresh(first)
    db.session.refresh(second)
    assert (first.display_order, second.display_order) == (2, 1)

    client.post(f"/admin/questions/{first.id}/toggle")
    db.session.refresh(first)
    assert first.is_active is False

    edited = client.post(
        f"/admin/questions/{first.id}/edit",
        data={"text": "متن ویرایش‌شده سؤال"},
        follow_redirects=True,
    )
    assert "متن سؤال به‌روزرسانی شد" in edited.get_data(as_text=True)
    db.session.refresh(first)
    assert first.text == "متن ویرایش‌شده سؤال"

    client.post(f"/admin/questions/{second.id}/delete")
    assert db.session.get(Questions, second.id) is None
    db.session.refresh(first)
    assert first.display_order == 1


# ---------------------------------------------------------------------------
# Evaluation administrator routes
# ---------------------------------------------------------------------------


def window_form(opens=(1405, 2, 10, 8, 0), closes=(1405, 2, 20, 23, 55)):
    data = {}
    for prefix, (year, month, day, hour, minute) in (
        ("opens", opens),
        ("closes", closes),
    ):
        data[f"{prefix}_date_year"] = str(year)
        data[f"{prefix}_date_month"] = str(month)
        data[f"{prefix}_date_day"] = str(day)
        data[f"{prefix}_hour"] = str(hour)
        data[f"{prefix}_minute"] = str(minute)
    return data


def test_evaluation_route_creates_evaluation_with_tehran_window(client, admin):
    offering = add_offering()
    question_set = add_set()
    login_admin(client)
    data = {
        "class_offering_id": str(offering.id),
        "question_set_id": str(question_set.id),
        "start_mode": "scheduled",
        **window_form(),
    }
    response = client.post("/admin/evaluations/new", data=data)
    assert response.status_code == 302
    evaluation = db.session.query(ClassEvaluations).one()
    assert response.headers["Location"].endswith(
        f"/admin/evaluations/{evaluation.id}"
    )
    assert evaluation.status == "OPEN"
    assert evaluation.opens_at == tehran_to_storage(parse_jalali_date(1405, 2, 10), 8, 0)
    assert evaluation.closes_at == tehran_to_storage(
        parse_jalali_date(1405, 2, 20), 23, 55
    )
    assert evaluation.opens_at < evaluation.closes_at

    detail = client.get(f"/admin/evaluations/{evaluation.id}")
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert "پیش‌نویس" not in html
    assert evaluation_service.STATE_LABELS[
        evaluation_service.effective_state(evaluation)
    ] in html
    assert "data-submission-count" in html


def test_evaluation_route_start_now_opens_immediately(client, admin):
    offering = add_offering()
    question_set = add_set()
    login_admin(client)

    form_html = client.get("/admin/evaluations/new").get_data(as_text=True)
    assert "data-start-mode-form" in form_html
    assert 'value="now"' in form_html
    assert 'value="scheduled"' in form_html
    assert "data-opens-window" in form_html

    response = client.post(
        "/admin/evaluations/new",
        data={
            "class_offering_id": str(offering.id),
            "question_set_id": str(question_set.id),
            "start_mode": "now",
            **window_form(closes=(1406, 1, 20, 23, 55)),
        },
        follow_redirects=True,
    )
    html = response.get_data(as_text=True)
    assert "همین الان برای پاسخ‌دهی" in html
    evaluation = db.session.query(ClassEvaluations).one()
    assert evaluation.status == "OPEN"
    # The opens side is ignored: the window starts at «now», so the evaluation
    # is open for students straight away.
    assert evaluation.opens_at != tehran_to_storage(
        parse_jalali_date(1405, 2, 10), 8, 0
    )
    assert evaluation_service.effective_state(evaluation) == "OPEN"
    assert evaluation_service.is_open(evaluation) is True


def test_start_now_ignores_broken_opens_selects(client, admin):
    offering = add_offering()
    question_set = add_set()
    login_admin(client)
    before = utc_now_naive() - timedelta(seconds=1)

    response = client.post(
        "/admin/evaluations/new",
        data={
            "class_offering_id": str(offering.id),
            "question_set_id": str(question_set.id),
            "start_mode": "now",
            **window_form(closes=(1406, 1, 20, 23, 55)),
            # The opens window is disabled in the browser; a stale or tampered
            # value must never reach the service.
            "opens_date_year": "",
            "opens_date_month": "13",
            "opens_date_day": "",
            "opens_hour": "99",
            "opens_minute": "x",
        },
    )
    assert response.status_code == 302
    evaluation = db.session.query(ClassEvaluations).one()
    assert evaluation.opens_at >= before
    assert evaluation.opens_at < evaluation.closes_at
    assert evaluation_service.effective_state(evaluation) == "OPEN"
    assert evaluation_service.is_open(evaluation) is True


def test_scheduled_start_requires_a_complete_opens_window(client, admin):
    offering = add_offering()
    question_set = add_set()
    login_admin(client)

    data = {
        "class_offering_id": str(offering.id),
        "question_set_id": str(question_set.id),
        "start_mode": "scheduled",
        **window_form(closes=(1405, 2, 20, 23, 55)),
    }
    data["opens_date_day"] = ""
    response = client.post("/admin/evaluations/new", data=data)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "data-start-mode-form" in html
    assert 'value="scheduled" checked' in html
    assert 'value="now" checked' not in html
    # «زمان مشخص» keeps the opens window on screen so the gap can be fixed.
    assert "data-opens-window hidden" not in html
    assert 'aria-invalid="true"' in html
    assert 'role="alert"' in html
    assert db.session.query(ClassEvaluations).count() == 0

    # The default GET form offers «همین الان», which hides the opens window.
    fresh = client.get("/admin/evaluations/new").get_data(as_text=True)
    assert 'value="now" checked' in fresh
    assert 'value="scheduled" checked' not in fresh
    assert "data-opens-window hidden" in fresh


def test_evaluation_form_shows_errors_and_keeps_submitted_values(client, admin):
    offering = add_offering()
    question_set = add_set()
    login_admin(client)
    data = {
        "class_offering_id": str(offering.id),
        "question_set_id": str(question_set.id),
        **window_form(opens=(1405, 2, 10, 8, 0), closes=(1405, 2, 9, 8, 0)),
    }
    response = client.post("/admin/evaluations/new", data=data)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "بعد از" in html
    assert f'value="{offering.id}" selected' in html
    assert 'value="8" selected' in html
    assert db.session.query(ClassEvaluations).count() == 0


def test_evaluation_edit_form_prefills_jalali_and_tehran_parts(client, admin):
    evaluation, offering, question_set = add_evaluation(
        question_set=add_set(title="برای ویرایش", version="نسخه ۲")
    )
    evaluation.opens_at = tehran_to_storage(parse_jalali_date(1405, 2, 10), 9, 15)
    evaluation.closes_at = tehran_to_storage(parse_jalali_date(1405, 2, 25), 17, 45)
    db.session.commit()

    login_admin(client)
    html = client.get(f"/admin/evaluations/{evaluation.id}/edit").get_data(as_text=True)
    assert f'value="{offering.id}" selected' in html
    assert f'value="{question_set.id}" selected' in html
    for expected in ("9", "15", "17", "45"):
        assert f'value="{expected}" selected' in html, expected


def test_evaluation_form_locks_class_and_set_after_submissions(client, admin):
    evaluation, offering, question_set = add_evaluation(status="OPEN", state="open")
    other_set = add_set(title="دیگر", version="نسخه ۴")
    submit(evaluation, question_set)
    login_admin(client)

    html = client.get(f"/admin/evaluations/{evaluation.id}/edit").get_data(as_text=True)
    assert evaluation_service.SUBMISSIONS_LOCK_SET in html
    assert 'disabled aria-disabled="true"' not in html
    assert '<select id="class_offering_id"' not in html
    assert '<select id="question_set_id"' not in html
    assert html.count("data-locked-field") == 2
    assert f'<input type="hidden" name="class_offering_id" value="{offering.id}">' in html
    assert (
        f'<input type="hidden" name="question_set_id" value="{question_set.id}">' in html
    )
    assert "پس از ثبت اولین پاسخ" in html

    refused = client.post(
        f"/admin/evaluations/{evaluation.id}/edit",
        data={
            "class_offering_id": str(offering.id),
            "question_set_id": str(other_set.id),
            **window_form(),
        },
    )
    assert refused.status_code == 200
    assert evaluation_service.SUBMISSIONS_LOCK_SET in refused.get_data(as_text=True)
    db.session.refresh(evaluation)
    assert evaluation.question_set_id == question_set.id


def test_locked_evaluation_window_is_still_editable(client, admin):
    """Editing only the window must not look like an attempt to swap the set."""
    evaluation, offering, question_set = add_live_evaluation()
    submit(evaluation, question_set)
    login_admin(client)

    response = client.post(
        f"/admin/evaluations/{evaluation.id}/edit",
        data={
            "class_offering_id": str(offering.id),
            "question_set_id": str(question_set.id),
            **window_form(opens=(1410, 1, 10, 8, 0), closes=(1410, 1, 20, 23, 55)),
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/admin/evaluations/{evaluation.id}")
    db.session.refresh(evaluation)
    assert evaluation.class_offering_id == offering.id
    assert evaluation.question_set_id == question_set.id
    assert evaluation.closes_at == tehran_to_storage(
        parse_jalali_date(1410, 1, 20), 23, 55
    )


def test_locked_evaluation_rejects_a_window_end_in_the_past(client, admin):
    evaluation, offering, question_set = add_live_evaluation()
    submit(evaluation, question_set)
    original_closes = evaluation.closes_at
    login_admin(client)

    response = client.post(
        f"/admin/evaluations/{evaluation.id}/edit",
        data={
            "class_offering_id": str(offering.id),
            "question_set_id": str(question_set.id),
            **window_form(opens=(1403, 1, 10, 8, 0), closes=(1403, 1, 20, 23, 55)),
        },
    )
    assert response.status_code == 200
    assert evaluation_service.SUBMISSIONS_END_IN_PAST in response.get_data(as_text=True)
    db.session.refresh(evaluation)
    assert evaluation.closes_at == original_closes


def test_evaluation_list_state_filter_and_live_fragment(client, admin):
    scheduled, _, _ = add_live_evaluation(
        add_offering(class_code="02"), add_set(title="زمان‌بندی", version="نسخه ۲")
    )
    scheduled.opens_at = utc_now_naive() + timedelta(days=2)
    scheduled.closes_at = utc_now_naive() + timedelta(days=5)
    open_evaluation, _, _ = add_live_evaluation(
        add_offering(class_code="03"), add_set(title="باز", version="نسخه ۳")
    )
    ended, _, _ = add_live_evaluation(
        add_offering(class_code="04"), add_set(title="بسته‌شده", version="نسخه ۴")
    )
    ended.opens_at = utc_now_naive() - timedelta(days=6)
    ended.closes_at = utc_now_naive() - timedelta(days=1)
    db.session.commit()
    login_admin(client)

    html = client.get("/admin/evaluations").get_data(as_text=True)
    assert "data-live-form" in html
    assert "data-live-results" in html
    partial = client.get("/admin/evaluations?partial=1").get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial
    assert partial.count('data-label="وضعیت"') == 3

    scheduled_html = client.get("/admin/evaluations?state=SCHEDULED").get_data(
        as_text=True
    )
    assert scheduled_html.count('data-label="وضعیت"') == 1
    assert evaluation_service.STATE_LABELS["SCHEDULED"] in scheduled_html

    opened = client.get("/admin/evaluations?state=OPEN").get_data(as_text=True)
    assert opened.count('data-label="وضعیت"') == 1
    assert evaluation_service.STATE_LABELS["OPEN"] in opened
    assert open_evaluation.id != scheduled.id != ended.id

    closed = client.get("/admin/evaluations?state=CLOSED").get_data(as_text=True)
    assert closed.count('data-label="وضعیت"') == 1
    assert evaluation_service.STATE_LABELS["CLOSED"] in closed

    # An unknown state (including the removed DRAFT) falls back to the full list.
    unknown = client.get("/admin/evaluations?state=DRAFT").get_data(as_text=True)
    assert unknown.count('data-label="وضعیت"') == 3


def test_bulk_evaluation_route_creates_evaluations_for_ticked_classes(client, admin):
    first = add_offering(class_code="01")
    second = add_offering(class_code="02")
    add_offering(class_code="03")
    question_set = add_set()
    login_admin(client)

    form_html = client.get("/admin/evaluations/bulk").get_data(as_text=True)
    assert 'name="class_ids"' in form_html
    assert "data-selection-count" in form_html
    assert "پیش‌نویس" not in form_html

    missing = client.post(
        "/admin/evaluations/bulk",
        data={"question_set_id": str(question_set.id), **window_form()},
        follow_redirects=True,
    )
    assert evaluation_service.NO_CLASS_SELECTED in missing.get_data(as_text=True)
    assert db.session.query(ClassEvaluations).count() == 0

    response = client.post(
        "/admin/evaluations/bulk",
        data={
            "question_set_id": str(question_set.id),
            "class_ids": [str(first.id), str(second.id)],
            **window_form(),
        },
        follow_redirects=True,
    )
    assert "ارزشیابی ایجاد شد" in response.get_data(as_text=True)
    created = db.session.query(ClassEvaluations).all()
    assert {row.class_offering_id for row in created} == {first.id, second.id}
    assert {row.status for row in created} == {"OPEN"}

    again = client.post(
        "/admin/evaluations/bulk",
        data={
            "question_set_id": str(question_set.id),
            "class_ids": [str(first.id), str(second.id)],
            **window_form(),
        },
        follow_redirects=True,
    )
    assert "نادیده گرفته شد" in again.get_data(as_text=True)
    assert db.session.query(ClassEvaluations).count() == 2


def test_open_close_routes_flash_and_refresh_detail_state(client, admin):
    evaluation, _, _ = add_live_evaluation()
    login_admin(client)

    closed = client.post(
        f"/admin/evaluations/{evaluation.id}/close", follow_redirects=True
    )
    closed_html = closed.get_data(as_text=True)
    assert "ارزشیابی بسته شد" in closed_html
    assert evaluation_service.STATE_LABELS["CLOSED"] in closed_html
    db.session.refresh(evaluation)
    assert evaluation.status == "CLOSED"

    opened = client.post(
        f"/admin/evaluations/{evaluation.id}/open", follow_redirects=True
    )
    opened_html = opened.get_data(as_text=True)
    assert "ارزشیابی باز شد" in opened_html
    assert evaluation_service.STATE_LABELS["OPEN"] in opened_html
    db.session.refresh(evaluation)
    assert evaluation.status == "OPEN"

    # An open evaluation cannot be opened again.
    twice = client.post(
        f"/admin/evaluations/{evaluation.id}/open", follow_redirects=True
    )
    assert evaluation_service.NOT_OPENABLE in twice.get_data(as_text=True)

    ended, _, _ = add_live_evaluation(
        add_offering(class_code="02"),
        add_set(title="بسته‌شده", version="نسخه ۶"),
        status="CLOSED",
    )
    ended.opens_at = utc_now_naive() - timedelta(days=6)
    ended.closes_at = utc_now_naive() - timedelta(days=1)
    db.session.commit()
    refused = client.post(
        f"/admin/evaluations/{ended.id}/open", follow_redirects=True
    )
    assert "بازه زمانی" in refused.get_data(as_text=True)
    db.session.refresh(ended)
    assert ended.status == "CLOSED"


def test_detail_hides_averages_below_three_submissions(client, admin):
    evaluation, _, question_set = add_evaluation(
        question_set=add_set(title="نتیجه", version="نسخه ۲"), status="CLOSED"
    )
    login_admin(client)
    for score in (4, 4):
        submit(evaluation, question_set, score=score)
    hidden = client.get(f"/admin/evaluations/{evaluation.id}").get_data(as_text=True)
    assert "data-results-hidden" in hidden
    assert "data-overall-average" not in hidden

    submit(evaluation, question_set, score=2)
    shown = client.get(f"/admin/evaluations/{evaluation.id}").get_data(as_text=True)
    assert "data-overall-average" in shown
    assert "data-results-hidden" not in shown
    assert "data-question-average" in shown
    # The band travels with the score, and the panel repeats the anonymity note.
    assert "خوب" in shown
    assert "پاسخ‌ها بی‌نام ثبت می‌شوند" in shown


def test_detail_hides_every_number_while_the_evaluation_is_still_open(client, admin):
    evaluation, _, question_set = add_live_evaluation(status="OPEN")
    login_admin(client)
    for score in (4, 3, 2):
        submit(evaluation, question_set, score=score, now=utc_now_naive())

    page = client.get(f"/admin/evaluations/{evaluation.id}").get_data(as_text=True)
    assert "data-results-hidden" in page
    assert scoring.HIDDEN_OPEN in page
    assert "data-overall-average" not in page
    assert "data-question-average" not in page
    assert "درصد مشارکت" not in page
    # The count of answers is not a result, so it may still be shown.
    assert "پاسخ‌های ثبت‌شده تا این لحظه" in page


def test_evaluation_routes_require_admin(app, client, admin):
    add_staff(role="STUDENT", code="40001", first="سارا", last="احمدی")
    paths = (
        "/admin/question-sets",
        "/admin/question-sets/new",
        "/admin/evaluations",
        "/admin/evaluations/new",
        "/admin/evaluations/bulk",
    )
    for path in paths:
        anonymous = app.test_client().get(path)
        assert anonymous.status_code == 302, path
        assert "/login" in anonymous.headers["Location"], path

    student_client = app.test_client()
    assert login(student_client, "40001").status_code == 302
    for path in paths:
        response = student_client.get(path)
        assert response.status_code == 403, path
        assert "دسترسی غیرمجاز" in response.get_data(as_text=True)

    login_admin(client)
    for path in paths:
        assert client.get(path).status_code == 200, path
