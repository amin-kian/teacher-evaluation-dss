"""Student evaluation flow: own list, anonymous answer sheet, atomic submit."""

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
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
    Enrollments,
    EvaluationParticipation,
    EvaluationSubmissions,
    Professors,
    QuestionSets,
    Questions,
    Semesters,
    Students,
    Users,
)
from app.services import enrollments as enrollment_service
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services.errors import ServiceError
from app.services.semesters import parse_jalali_date
from app.utils.search import normalize_label
from app.utils.times import to_tehran, utc_now, utc_now_naive
from config import TestingConfig

ROOT = Path(__file__).resolve().parents[1]
# The same fixed naive-UTC "now" the other evaluation tests build windows around.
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


def login(client, code, password="Demo@1234"):
    return client.post("/login", data={"code": code, "password": password})


def add_student(code="40001", first="سارا", last="احمدی"):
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


def add_professor(code="9001", first="علی", last="رضایی"):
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


def add_offering(
    *,
    course_code="COMP101",
    class_code="01",
    code="9001",
    name="مبانی برنامه‌نویسی",
    semester=None,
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
            name=normalize_label(name),
            course_code=course_code,
            is_active=True,
        )
    )
    db.session.add(course)
    professor = (
        db.session.query(Professors).filter_by(personnel_code=code).first()
        or add_professor(code=code)
    )
    semester = (
        semester
        or db.session.query(Semesters).filter_by(is_active=True).first()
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
        is_active=True,
    )
    db.session.add(offering)
    db.session.commit()
    return offering


def add_set(*, title="پرسش‌نامه ارزشیابی", version="نسخه ۱", questions=2):
    question_set = question_set_service.create_question_set(
        title=title, version=version, description="توضیح"
    )
    for index in range(questions):
        question_set_service.add_question(
            question_set, text=f"سؤال شماره {index + 1} درباره تدریس"
        )
    question_set_service.publish_question_set(question_set)
    db.session.refresh(question_set)
    return question_set


def _evaluation(offering, question_set, opens_at, closes_at):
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


def add_evaluation(offering=None, question_set=None, *, state="open"):
    """Evaluation around the fixed ``NOW`` (service-level tests)."""
    offering = offering or add_offering()
    question_set = question_set or add_set()
    if state == "open":
        window = (NOW - timedelta(days=1), NOW + timedelta(days=5))
    elif state == "scheduled":
        window = (NOW + timedelta(days=2), NOW + timedelta(days=5))
    else:
        window = (NOW - timedelta(days=5), NOW - timedelta(days=1))
    return _evaluation(offering, question_set, *window), offering, question_set


def add_live_evaluation(offering=None, question_set=None, *, state="open"):
    """Evaluation whose window contains the real current time (route tests)."""
    offering = offering or add_offering()
    question_set = question_set or add_set()
    moment = utc_now_naive()
    if state == "open":
        window = (moment - timedelta(days=1), moment + timedelta(days=5))
    elif state == "scheduled":
        window = (moment + timedelta(days=2), moment + timedelta(days=5))
    else:
        window = (moment - timedelta(days=5), moment - timedelta(days=1))
    return _evaluation(offering, question_set, *window), offering, question_set


def enroll(student, offering):
    enrollment, _outcome = enrollment_service.add_student(
        class_offering_id=offering.id, student_id=student.id
    )
    return enrollment


def answer_map(question_set):
    detail = question_set_service.question_set_detail(question_set.id)
    mapping = {}
    for question, options in detail[1]:
        if question.is_active:
            option = next(item for item in options if item.score == 4)
            mapping[question.id] = option.id
    return mapping


def form_answers(question_set):
    """The ``question-<id>=<option id>`` fields the browser posts."""
    return {
        f"question-{question_id}": str(option_id)
        for question_id, option_id in answer_map(question_set).items()
    }


def counts():
    """``(participations, submissions, answers)`` currently stored."""
    return (
        db.session.query(EvaluationParticipation).count(),
        db.session.query(EvaluationSubmissions).count(),
        db.session.query(Answers).count(),
    )


# ---------------------------------------------------------------------------
# Anonymity invariants
# ---------------------------------------------------------------------------


def _columns(table):
    inspector = db.inspect(db.engine)
    return {column["name"] for column in inspector.get_columns(table)}


def test_answer_sheet_shares_no_column_with_participation(app):
    submission_columns = _columns("evaluation_submissions")
    answer_columns = _columns("answers")
    participation_columns = _columns("evaluation_participation")
    assert submission_columns == {"id", "class_evaluation_id", "submitted_on"}
    assert answer_columns == {"id", "submission_id", "question_id", "answer_option_id"}
    assert participation_columns == {"id", "student_id", "class_evaluation_id"}
    # Nothing ties a stored sheet to a student or a student to a sheet.
    assert "student_id" not in submission_columns | answer_columns
    assert "submission_id" not in participation_columns
    # No timestamp of any kind: only the calendar date of the sheet.
    for table in ("evaluation_submissions", "answers", "evaluation_participation"):
        assert not any(
            name.endswith(("_at", "_time")) or name == "submitted_at"
            for name in _columns(table)
        ), table


def test_answer_tables_use_random_uuid_keys_and_no_rowid(app):
    statements = {
        name: statement
        for name, statement in db.session.execute(
            text("SELECT name, sql FROM sqlite_master WHERE type = 'table'")
        )
    }
    assert "WITHOUT ROWID" in statements["evaluation_submissions"]
    assert "WITHOUT ROWID" in statements["answers"]
    assert "WITHOUT ROWID" not in statements["evaluation_participation"]

    evaluation, _offering, question_set = add_evaluation()
    first = evaluation_service.record_submission(
        evaluation, answer_map(question_set), now=NOW
    )
    second = evaluation_service.record_submission(
        evaluation, answer_map(question_set), now=NOW
    )
    assert re.fullmatch(r"[0-9a-f]{32}", first.id)
    assert re.fullmatch(r"[0-9a-f]{32}", second.id)
    assert first.id != second.id
    # A sequential key would let anyone count and order the stored sheets.
    assert int(first.id, 16) > 1_000_000
    for answer in db.session.query(Answers).all():
        assert re.fullmatch(r"[0-9a-f]{32}", answer.id)
    assert first.submitted_on == second.submitted_on == to_tehran(NOW).date()


def test_submitted_date_is_the_tehran_calendar_date(app):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)
    late_evening_utc = datetime(2026, 4, 20, 22, 30, tzinfo=UTC)
    submission = evaluation_service.submit_evaluation(
        evaluation, student.id, answer_map(question_set), now=late_evening_utc
    )
    # 22:30 UTC is already the next day in Asia/Tehran.
    assert submission.submitted_on == date(2026, 4, 21)
    stored = db.session.query(EvaluationSubmissions).one()
    assert stored.submitted_on == date(2026, 4, 21)


# ---------------------------------------------------------------------------
# Atomic submission (service level)
# ---------------------------------------------------------------------------


def test_submit_evaluation_stores_participation_and_anonymous_sheet_together(app):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)
    submission = evaluation_service.submit_evaluation(
        evaluation, student.id, answer_map(question_set), now=NOW
    )
    assert counts() == (1, 1, 2)
    assert evaluation_service.has_participated(evaluation.id, student.id) is True
    assert submission.class_evaluation_id == evaluation.id
    participation = db.session.query(EvaluationParticipation).one()
    assert participation.student_id == student.id
    stored_answers = db.session.query(Answers).all()
    assert {answer.question_id for answer in stored_answers} == set(
        answer_map(question_set)
    )
    assert all(answer.submission_id == submission.id for answer in stored_answers)


def test_submit_evaluation_rejects_an_incomplete_sheet_without_writing(app):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)
    answers = answer_map(question_set)
    answers.pop(next(iter(answers)))
    with pytest.raises(ServiceError) as error:
        evaluation_service.submit_evaluation(evaluation, student.id, answers, now=NOW)
    assert str(error.value) == evaluation_service.ANSWER_REQUIRED
    assert counts() == (0, 0, 0)
    assert evaluation_service.has_participated(evaluation.id, student.id) is False


def test_submit_evaluation_rejects_an_option_of_another_question(app):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)
    first, second = list(answer_map(question_set).items())
    answers = {first[0]: second[1], second[0]: first[1]}
    with pytest.raises(ServiceError) as error:
        evaluation_service.submit_evaluation(evaluation, student.id, answers, now=NOW)
    assert str(error.value) == evaluation_service.INVALID_ANSWER
    assert counts() == (0, 0, 0)


def test_submit_evaluation_rejects_closed_window_and_unenrolled_student(app):
    ended, offering, question_set = add_evaluation(state="ended")
    student = add_student()
    enroll(student, offering)
    with pytest.raises(ServiceError) as closed:
        evaluation_service.submit_evaluation(
            ended, student.id, answer_map(question_set), now=NOW
        )
    assert str(closed.value) == evaluation_service.NOT_OPEN

    open_evaluation, _other_offering, other_set = add_evaluation(
        add_offering(course_code="COMP102", class_code="02", name="ساختمان داده"),
        add_set(title="پرسش‌نامه دوم", version="نسخه ۲"),
    )
    with pytest.raises(ServiceError) as enrollment_error:
        evaluation_service.submit_evaluation(
            open_evaluation, student.id, answer_map(other_set), now=NOW
        )
    assert str(enrollment_error.value) == evaluation_service.ENROLLMENT_REQUIRED
    assert counts() == (0, 0, 0)


def test_submit_evaluation_rejects_a_second_sheet(app):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)
    evaluation_service.submit_evaluation(
        evaluation, student.id, answer_map(question_set), now=NOW
    )
    with pytest.raises(ServiceError) as error:
        evaluation_service.submit_evaluation(
            evaluation, student.id, answer_map(question_set), now=NOW
        )
    assert str(error.value) == evaluation_service.ALREADY_SUBMITTED
    assert counts() == (1, 1, 2)


def test_submit_evaluation_rolls_back_when_the_insert_race_is_lost(app, monkeypatch):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)
    # A parallel request inserted the participation row between the pre-check
    # and the insert, so the pre-check below is made to miss it.
    db.session.add(
        EvaluationParticipation(student_id=student.id, class_evaluation_id=evaluation.id)
    )
    db.session.commit()
    monkeypatch.setattr(
        evaluation_service, "has_participated", lambda *args, **kwargs: False
    )
    with pytest.raises(ServiceError) as error:
        evaluation_service.submit_evaluation(
            evaluation, student.id, answer_map(question_set), now=NOW
        )
    assert str(error.value) == evaluation_service.ALREADY_SUBMITTED
    # The sheet of the losing request is rolled back with its answers.
    assert counts() == (1, 0, 0)


def test_submit_evaluation_discards_participation_when_storing_answers_fails(
    app, monkeypatch
):
    evaluation, offering, question_set = add_evaluation()
    student = add_student()
    enroll(student, offering)

    def explode(submission, rows):
        raise IntegrityError("insert", {}, RuntimeError("answer insert failed"))

    monkeypatch.setattr(evaluation_service, "_store_answers", explode)
    with pytest.raises(ServiceError) as error:
        evaluation_service.submit_evaluation(
            evaluation, student.id, answer_map(question_set), now=NOW
        )
    assert str(error.value) == evaluation_service.ALREADY_SUBMITTED
    # Neither half of the transaction survives: no participation, no sheet.
    assert counts() == (0, 0, 0)



# ---------------------------------------------------------------------------
# Student list
# ---------------------------------------------------------------------------


def student_client(app, code="40001"):
    client = app.test_client()
    assert login(client, code).status_code == 302
    return client


def active_nav_keys(html):
    """Keys of the navigation entries rendered as the current page."""
    return set(re.findall(r'data-nav-item="([^"]+)"[^>]*aria-current="page"', html))


def test_student_list_shows_only_evaluations_of_attended_classes(app):
    student = add_student()
    own, offering, _set = add_live_evaluation()
    enroll(student, offering)
    foreign, _foreign_offering, _foreign_set = add_live_evaluation(
        add_offering(course_code="COMP102", class_code="02", name="ساختمان داده‌ها"),
        add_set(title="پرسش‌نامه دوم", version="نسخه ۲"),
    )
    client = student_client(app)
    response = client.get("/student/evaluations")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "ارزشیابی‌های من" in html
    assert f'href="/student/evaluations/{own.id}"' in html
    assert f"/student/evaluations/{foreign.id}" not in html
    assert "ساختمان داده‌ها" not in html
    assert "1 ارزشیابی پیدا شد." in html
    assert active_nav_keys(html) == {"student-evaluations"}


def test_student_list_of_a_bare_account_is_empty(app):
    user = Users(
        username="40099",
        password_hash=generate_password_hash("Demo@1234"),
        role="STUDENT",
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.commit()
    client = student_client(app, "40099")
    html = client.get("/student/evaluations").get_data(as_text=True)
    assert "ارزشیابی‌ای پیدا نشد" in html
    assert "0 ارزشیابی پیدا شد." in html


def test_student_list_filters_by_answer_state_and_search(app):
    student = add_student()
    answered, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    pending, _other_offering, _other_set = add_live_evaluation(
        add_offering(course_code="COMP102", class_code="02", name="ساختمان داده‌ها"),
        add_set(title="پرسش‌نامه دوم", version="نسخه ۲"),
    )
    _enrollment = enroll(student, _other_offering)
    client = student_client(app)
    submitted = client.post(
        f"/student/evaluations/{answered.id}/submit", data=form_answers(question_set)
    )
    assert submitted.status_code == 302

    pending_html = client.get("/student/evaluations?answered=no").get_data(as_text=True)
    assert f'href="/student/evaluations/{pending.id}"' in pending_html
    assert f'href="/student/evaluations/{answered.id}"' not in pending_html
    assert "پاسخ نداده‌اید" in pending_html

    answered_html = client.get("/student/evaluations?answered=yes").get_data(
        as_text=True
    )
    assert f'href="/student/evaluations/{answered.id}/done"' in answered_html
    assert f'href="/student/evaluations/{pending.id}"' not in answered_html
    assert "پاسخ داده‌اید" in answered_html

    search_html = client.get("/student/evaluations", query_string={"q": "ساختمان"}).get_data(
        as_text=True
    )
    assert f'href="/student/evaluations/{pending.id}"' in search_html
    assert f'href="/student/evaluations/{answered.id}"' not in search_html
    assert "1 ارزشیابی پیدا شد." in search_html



def test_student_list_fragment_is_returned_for_live_search(app):
    student = add_student()
    evaluation, offering, _set = add_live_evaluation()
    enroll(student, offering)
    client = student_client(app)
    response = client.get("/student/evaluations?partial=1&answered=no")
    assert response.status_code == 200
    fragment = response.get_data(as_text=True)
    assert "<html" not in fragment
    assert "data-live-fragment" in fragment
    assert 'data-page="1"' in fragment
    assert f'href="/student/evaluations/{evaluation.id}"' in fragment


def test_student_list_paginates_and_clamps_the_page_number(app):
    student = add_student()
    question_set = add_set()
    for index in range(16):
        _evaluation_row, offering, _set = add_live_evaluation(
            add_offering(
                course_code=f"COMP{200 + index}",
                class_code=f"{index + 1:02}",
                name=f"درس آزمایشی {index + 1}",
            ),
            question_set,
        )
        enroll(student, offering)
    client = student_client(app)
    first = client.get("/student/evaluations").get_data(as_text=True)
    assert "16 ارزشیابی پیدا شد." in first
    assert 'data-page="1"' in first
    second = client.get("/student/evaluations?page=2").get_data(as_text=True)
    assert 'data-page="2"' in second
    assert "16 ارزشیابی پیدا شد." in second
    clamped = client.get("/student/evaluations?page=99").get_data(as_text=True)
    assert 'data-page="2"' in clamped


def test_student_list_defaults_to_the_active_semester_and_widens_with_all(app):
    student = add_student()
    active_evaluation, offering, _set = add_live_evaluation()
    enroll(student, offering)
    past_semester = Semesters(
        title=normalize_label("نیم‌سال اول ۱۴۰۴-۱۴۰۵"),
        start_date=parse_jalali_date(1404, 7, 1),
        end_date=parse_jalali_date(1404, 11, 10),
        is_active=False,
    )
    db.session.add(past_semester)
    db.session.commit()
    past_offering = add_offering(
        course_code="COMP105",
        class_code="05",
        name="مبانی ریاضی",
        semester=past_semester,
    )
    past_evaluation, _past_offering, _past_set = add_live_evaluation(
        past_offering, add_set(title="پرسش‌نامه گذشته", version="نسخه ۱")
    )
    enroll(student, past_offering)
    client = student_client(app)
    default_html = client.get("/student/evaluations").get_data(as_text=True)
    assert f'href="/student/evaluations/{active_evaluation.id}"' in default_html
    assert f'href="/student/evaluations/{past_evaluation.id}"' not in default_html
    history_html = client.get("/student/evaluations?semester=all").get_data(as_text=True)
    assert f'href="/student/evaluations/{active_evaluation.id}"' in history_html
    assert f'href="/student/evaluations/{past_evaluation.id}"' in history_html
    assert "2 ارزشیابی پیدا شد." in history_html



# ---------------------------------------------------------------------------
# Anonymous answer form and submit route
# ---------------------------------------------------------------------------


def test_answer_form_renders_every_active_question_with_its_options(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    client = student_client(app)
    response = client.get(f"/student/evaluations/{evaluation.id}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    pairs = question_set_service.question_set_detail(question_set.id)[1]
    assert pairs
    for question, options in pairs:
        if not question.is_active:
            continue
        assert f'name="question-{question.id}"' in html
        for option in options:
            assert f'value="{option.id}"' in html
        assert html.count(f'name="question-{question.id}"') == len(options)
    assert "data-evaluation-form" in html
    assert "data-submit-guard" in html
    assert f'data-storage-key="student-evaluation:{evaluation.id}"' in html
    assert f'action="/student/evaluations/{evaluation.id}/submit"' in html
    assert 'name="csrf_token"' in html
    assert "بی‌نام ثبت می‌شود" in html
    assert "0 از 2 سؤال پاسخ داده شد." in html
    assert active_nav_keys(html) == {"student-evaluations"}


def test_submit_stores_the_anonymous_sheet_and_redirects_to_the_thank_you_page(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    client = student_client(app)
    response = client.post(
        f"/student/evaluations/{evaluation.id}/submit", data=form_answers(question_set)
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith(
        f"/student/evaluations/{evaluation.id}/done"
    )
    assert counts() == (1, 1, 2)
    submission = db.session.query(EvaluationSubmissions).one()
    answer = db.session.query(Answers).first()
    incoming = client.get(f"/student/evaluations/{evaluation.id}/done")
    assert incoming.status_code == 200
    html = incoming.get_data(as_text=True)
    assert "پاسخ شما ثبت شد" in html
    assert "بی‌نام" in html
    # The browser history never learns the key of the stored answer sheet.
    assert submission.id not in html
    assert answer.id not in html
    assert submission.id not in incoming.request.path
    assert "پاسخ‌های شما بی‌نام ثبت شد." in html  # flash message


def test_submit_requires_an_answer_for_every_question(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    answers = form_answers(question_set)
    first_field = next(iter(answers))
    partial_answers = {first_field: answers[first_field]}
    client = student_client(app)
    response = client.post(
        f"/student/evaluations/{evaluation.id}/submit", data=partial_answers
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert evaluation_service.ANSWER_REQUIRED in html
    assert "data-form-error" in html
    assert counts() == (0, 0, 0)
    # The one answer the student picked is kept so nothing is lost.
    assert "1 از 2 سؤال پاسخ داده شد." in html
    assert "checked" in html


def test_submit_accepts_only_options_belonging_to_the_question(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    first, second = list(form_answers(question_set).items())
    swapped = {first[0]: second[1], second[0]: first[1]}
    client = student_client(app)
    response = client.post(f"/student/evaluations/{evaluation.id}/submit", data=swapped)
    assert response.status_code == 200
    assert evaluation_service.INVALID_ANSWER in response.get_data(as_text=True)
    assert counts() == (0, 0, 0)


def test_double_submit_keeps_one_sheet_and_lands_on_the_thank_you_page(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    client = student_client(app)
    data = form_answers(question_set)
    first = client.post(f"/student/evaluations/{evaluation.id}/submit", data=data)
    assert first.status_code == 302
    # A second tab or replayed form posts the same answers again.
    second = client.post(f"/student/evaluations/{evaluation.id}/submit", data=data)
    assert second.status_code == 302
    assert second.headers["Location"].endswith(
        f"/student/evaluations/{evaluation.id}/done"
    )
    assert counts() == (1, 1, 2)
    followed = client.get(second.headers["Location"])
    assert evaluation_service.ALREADY_SUBMITTED in followed.get_data(as_text=True)



def test_answer_form_of_a_participated_evaluation_redirects_to_done(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation()
    enroll(student, offering)
    client = student_client(app)
    client.post(
        f"/student/evaluations/{evaluation.id}/submit", data=form_answers(question_set)
    )
    response = client.get(f"/student/evaluations/{evaluation.id}")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(
        f"/student/evaluations/{evaluation.id}/done"
    )


def test_thank_you_page_redirects_until_the_student_has_answered(app):
    student = add_student()
    evaluation, offering, _set = add_live_evaluation()
    enroll(student, offering)
    client = student_client(app)
    response = client.get(f"/student/evaluations/{evaluation.id}/done")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/student/evaluations/{evaluation.id}")


def test_form_submit_and_done_of_a_foreign_evaluation_answer_404(app):
    student = add_student()
    _own, offering, _own_set = add_live_evaluation()
    enroll(student, offering)
    foreign, _foreign_offering, foreign_set = add_live_evaluation(
        add_offering(course_code="COMP102", class_code="02", name="ساختمان داده‌ها"),
        add_set(title="پرسش‌نامه دوم", version="نسخه ۲"),
    )
    client = student_client(app)
    assert client.get(f"/student/evaluations/{foreign.id}").status_code == 404
    late = client.post(
        f"/student/evaluations/{foreign.id}/submit", data=form_answers(foreign_set)
    )
    assert late.status_code == 404
    assert client.get(f"/student/evaluations/{foreign.id}/done").status_code == 404
    assert client.get("/student/evaluations/999999").status_code == 404
    assert counts() == (0, 0, 0)


def test_closed_evaluation_shows_no_answer_form_and_rejects_a_late_post(app):
    student = add_student()
    evaluation, offering, question_set = add_live_evaluation(state="ended")
    enroll(student, offering)
    client = student_client(app)
    page = client.get(f"/student/evaluations/{evaluation.id}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "data-evaluation-form" not in html
    assert "مهلت پاسخ‌دهی" in html
    late = client.post(
        f"/student/evaluations/{evaluation.id}/submit", data=form_answers(question_set)
    )
    assert late.status_code == 200
    assert evaluation_service.NOT_OPEN in late.get_data(as_text=True)
    assert counts() == (0, 0, 0)


def test_scheduled_evaluation_is_announced_but_not_answerable(app):
    student = add_student()
    evaluation, offering, _set = add_live_evaluation(state="scheduled")
    enroll(student, offering)
    client = student_client(app)
    html = client.get(f"/student/evaluations/{evaluation.id}").get_data(as_text=True)
    assert "برای پاسخ‌دهی باز می‌شود" in html
    assert "data-evaluation-form" not in html


def test_student_evaluation_routes_are_for_students_only(app):
    anonymous = app.test_client()
    redirect = anonymous.get("/student/evaluations")
    assert redirect.status_code == 302
    assert redirect.headers["Location"].endswith("/login")

    professor = add_professor()
    evaluation, offering, _set = add_live_evaluation()
    enroll(add_student(), offering)
    client = app.test_client()
    assert login(client, professor.personnel_code).status_code == 302
    assert client.get("/student/evaluations").status_code == 403
    assert client.get(f"/student/evaluations/{evaluation.id}").status_code == 403
    submit = client.post(f"/student/evaluations/{evaluation.id}/submit", data={})
    assert submit.status_code == 403
    assert client.get(f"/student/evaluations/{evaluation.id}/done").status_code == 403

