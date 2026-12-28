from datetime import date, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash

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


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _user(session, username, role="STUDENT"):
    user = Users(username=username, password_hash="hashed", role=role, status="ACTIVE")
    session.add(user)
    session.flush()
    return user


def _student(session, number):
    user = _user(session, f"student-user-{number}")
    student = Students(
        user_id=user.id,
        student_number=number,
        first_name="Test",
        last_name="Student",
        search_key=f"Test Student {number}",
    )
    session.add(student)
    session.flush()
    return student


def _professor(session, code="P-1"):
    user = _user(session, f"professor-user-{code}", role="PROFESSOR")
    professor = Professors(
        user_id=user.id,
        personnel_code=code,
        first_name="Test",
        last_name="Professor",
        search_key=f"Test Professor {code}",
    )
    session.add(professor)
    session.flush()
    return professor


def _offering(session):
    department = Departments(name="Department", code="D-1")
    session.add(department)
    session.flush()
    course = Courses(
        department_id=department.id, name="Course", course_code="C-1"
    )
    professor = _professor(session)
    semester = Semesters(
        title="Semester",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 6, 1),
    )
    session.add_all([course, semester])
    session.flush()
    offering = ClassOfferings(
        course_id=course.id,
        professor_id=professor.id,
        semester_id=semester.id,
        class_code="A-1",
    )
    session.add(offering)
    session.flush()
    return offering


def _question_set(session):
    question_set = QuestionSets(title="Evaluation", version="1")
    session.add(question_set)
    session.flush()
    return question_set


def _evaluation(session):
    offering = _offering(session)
    question_set = _question_set(session)
    evaluation = ClassEvaluations(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=datetime(2026, 1, 1),
        closes_at=datetime(2026, 2, 1),
        status="OPEN",
    )
    session.add(evaluation)
    session.flush()
    return evaluation


UNIQUE_CASES = [
    "users.username",
    "students.user_id",
    "students.student_number",
    "professors.user_id",
    "professors.personnel_code",
    "departments.code",
    "departments.name",
    "courses.course_code",
    "semesters.title",
    "class_offerings.course_semester_class_code",
    "enrollments.student_and_offering",
    "question_sets.title_and_version",
    "class_evaluations.class_offering_id",
    "evaluation_participation.student_and_evaluation",
    "answers.submission_and_question",
]


@pytest.mark.parametrize("case", UNIQUE_CASES)
def test_unique_constraints_reject_duplicates(app, case):
    session = db.session

    if case == "users.username":
        first = Users(username="same", password_hash="x", role="STUDENT", status="ACTIVE")
        second = Users(username="same", password_hash="y", role="ADMIN", status="ACTIVE")
    elif case == "students.user_id":
        user = _user(session, "same-student-user")
        first = Students(user_id=user.id, student_number="S-1", first_name="A", last_name="B", search_key="A B S-1")
        second = Students(user_id=user.id, student_number="S-2", first_name="C", last_name="D", search_key="C D S-2")
    elif case == "students.student_number":
        first_user = _user(session, "student-user-one")
        second_user = _user(session, "student-user-two")
        first = Students(user_id=first_user.id, student_number="S-SAME", first_name="A", last_name="B", search_key="A B S-SAME")
        second = Students(user_id=second_user.id, student_number="S-SAME", first_name="C", last_name="D", search_key="C D S-SAME")
    elif case == "professors.user_id":
        user = _user(session, "same-professor-user", role="PROFESSOR")
        first = Professors(user_id=user.id, personnel_code="P-1", first_name="A", last_name="B", search_key="A B P-1")
        second = Professors(user_id=user.id, personnel_code="P-2", first_name="C", last_name="D", search_key="C D P-2")
    elif case == "professors.personnel_code":
        first_user = _user(session, "professor-user-one", role="PROFESSOR")
        second_user = _user(session, "professor-user-two", role="PROFESSOR")
        first = Professors(user_id=first_user.id, personnel_code="P-SAME", first_name="A", last_name="B", search_key="A B P-SAME")
        second = Professors(user_id=second_user.id, personnel_code="P-SAME", first_name="C", last_name="D", search_key="C D P-SAME")
    elif case == "departments.code":
        first = Departments(name="One", code="D-SAME")
        second = Departments(name="Two", code="D-SAME")
    elif case == "departments.name":
        first = Departments(name="Same", code="D-NAME-1")
        second = Departments(name="Same", code="D-NAME-2")
    elif case == "courses.course_code":
        first_department = Departments(name="One", code="D-1")
        second_department = Departments(name="Two", code="D-2")
        session.add_all([first_department, second_department])
        session.flush()
        first = Courses(department_id=first_department.id, name="One", course_code="C-SAME")
        second = Courses(department_id=second_department.id, name="Two", course_code="C-SAME")
    elif case == "semesters.title":
        first = Semesters(title="Same", start_date=date(2026, 1, 1), end_date=date(2026, 2, 1))
        second = Semesters(title="Same", start_date=date(2026, 3, 1), end_date=date(2026, 4, 1))
    elif case == "class_offerings.course_semester_class_code":
        base = _offering(session)
        first = ClassOfferings(
            course_id=base.course_id,
            professor_id=base.professor_id,
            semester_id=base.semester_id,
            class_code="B-2",
        )
        second = ClassOfferings(
            course_id=base.course_id,
            professor_id=base.professor_id,
            semester_id=base.semester_id,
            class_code="B-2",
        )
    elif case == "enrollments.student_and_offering":
        student = _student(session, "S-1")
        offering = _offering(session)
        first = Enrollments(student_id=student.id, class_offering_id=offering.id, status="ENROLLED")
        second = Enrollments(student_id=student.id, class_offering_id=offering.id, status="ENROLLED")
    elif case == "question_sets.title_and_version":
        first = QuestionSets(title="Same", version="1")
        second = QuestionSets(title="Same", version="1")
    elif case == "class_evaluations.class_offering_id":
        offering = _offering(session)
        question_set = _question_set(session)
        values = dict(
            class_offering_id=offering.id,
            question_set_id=question_set.id,
            opens_at=datetime(2026, 1, 1),
            closes_at=datetime(2026, 2, 1),
            status="OPEN",
        )
        first = ClassEvaluations(**values)
        second = ClassEvaluations(**values)
    elif case == "evaluation_participation.student_and_evaluation":
        student = _student(session, "S-1")
        evaluation = _evaluation(session)
        first = EvaluationParticipation(student_id=student.id, class_evaluation_id=evaluation.id)
        second = EvaluationParticipation(student_id=student.id, class_evaluation_id=evaluation.id)
    elif case == "answers.submission_and_question":
        evaluation = _evaluation(session)
        question = Questions(question_set_id=evaluation.question_set_id, text="Question", display_order=1)
        session.add(question)
        session.flush()
        option = AnswerOptions(question_id=question.id, text="Good", score=3, display_order=3)
        submission = EvaluationSubmissions(
            class_evaluation_id=evaluation.id, submitted_on=date(2026, 1, 15)
        )
        session.add_all([option, submission])
        session.flush()
        first = Answers(submission_id=submission.id, question_id=question.id, answer_option_id=option.id)
        second = Answers(submission_id=submission.id, question_id=question.id, answer_option_id=option.id)
    else:  # pragma: no cover - catches missing parametrized cases
        raise AssertionError(f"Unknown unique constraint case: {case}")

    session.add(first)
    session.flush()
    session.add(second)
    with pytest.raises(IntegrityError):
        session.flush()


def test_anonymous_evaluation_tables_have_no_cross_link_columns():
    assert "student_id" not in EvaluationSubmissions.__table__.columns
    assert "submission_id" not in EvaluationParticipation.__table__.columns


def test_init_db_cli_creates_hashed_default_admin(app):
    result = app.test_cli_runner().invoke(args=["init-db"])

    assert result.exit_code == 0, result.output
    admin = db.session.query(Users).filter_by(username="admin").one()
    assert admin.role == "ADMIN"
    assert check_password_hash(admin.password_hash, "admin123")