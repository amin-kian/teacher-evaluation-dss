"""Every administrator edit form answers with a redirect to a real page.

Regression for the doubled redirect in ``evaluation.question_set_edit``: the
handler wrapped ``_next_or()`` (already a ``Response``) in ``redirect()`` again,
so the browser was sent to the stringified response — ``Location:
'%3CResponse%20231%20bytes...'`` — and the title edit ended on a 404.
"""

import jdatetime
import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    ClassEvaluations,
    ClassOfferings,
    Courses,
    Departments,
    QuestionSets,
    Semesters,
    Students,
    Users,
)
from app.services import question_sets as question_set_service
from app.utils.times import tehran_parts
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


def login_admin(client):
    response = client.post("/login", data={"code": "admin", "password": "admin123"})
    assert response.status_code == 302
    assert client.get("/admin").status_code == 200


def seed(app):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output


def jalali_date_fields(prefix, value):
    """The ``year``/``month``/``day`` selects of a Jalali date input."""
    year, month, day = jdatetime.date.fromgregorian(date=value).timetuple()[:3]
    return {
        f"{prefix}_year": str(year),
        f"{prefix}_month": str(month),
        f"{prefix}_day": str(day),
    }


def window_fields(prefix, value):
    """Jalali date selects plus the Tehran hour/minute selects of one side."""
    year, month, day, hour, minute = tehran_parts(value)
    return {
        f"{prefix}_date_year": str(year),
        f"{prefix}_date_month": str(month),
        f"{prefix}_date_day": str(day),
        f"{prefix}_hour": str(hour),
        f"{prefix}_minute": str(minute),
    }


def edit_cases():
    """``(label, path, form data, destination)`` for every admin edit form."""
    department = db.session.query(Departments).first()
    course = db.session.query(Courses).first()
    semester = db.session.query(Semesters).first()
    offering = db.session.query(ClassOfferings).first()
    # The seeded set is PUBLISHED (read-only), so the edit needs a DRAFT set.
    question_set = question_set_service.create_question_set(
        title="مجموعه موقت", version="v0", description=""
    )
    evaluation = db.session.query(ClassEvaluations).first()
    student = db.session.query(Students).first()
    student_user = db.session.get(Users, student.user_id)
    return [
        (
            "user",
            f"/admin/users/{student_user.id}/edit",
            {
                "first_name": student.first_name,
                "last_name": student.last_name,
                "code": student_user.username,
                "status": student_user.status,
            },
            "/admin/users",
        ),
        (
            "department",
            f"/admin/departments/{department.id}/edit",
            {"name": department.name, "code": department.code},
            "/admin/departments",
        ),
        (
            "course",
            f"/admin/courses/{course.id}/edit",
            {
                "name": course.name,
                "course_code": course.course_code,
                "department_id": str(course.department_id),
            },
            "/admin/courses",
        ),
        (
            "semester",
            f"/admin/semesters/{semester.id}/edit",
            {
                "title": semester.title,
                **jalali_date_fields("start_date", semester.start_date),
                **jalali_date_fields("end_date", semester.end_date),
            },
            "/admin/semesters",
        ),
        (
            "class",
            f"/admin/classes/{offering.id}/edit",
            {
                "course_id": str(offering.course_id),
                "professor_id": str(offering.professor_id),
                "semester_id": str(offering.semester_id),
                "class_code": offering.class_code,
            },
            f"/admin/classes/{offering.id}",
        ),
        (
            "question set",
            f"/admin/question-sets/{question_set.id}/edit",
            {
                "title": question_set.title,
                "version": question_set.version,
                "description": question_set.description or "",
            },
            f"/admin/question-sets/{question_set.id}",
        ),
        (
            "evaluation",
            f"/admin/evaluations/{evaluation.id}/edit",
            {
                "class_offering_id": str(evaluation.class_offering_id),
                "question_set_id": str(evaluation.question_set_id),
                **window_fields("opens", evaluation.opens_at),
                **window_fields("closes", evaluation.closes_at),
            },
            f"/admin/evaluations/{evaluation.id}",
        ),
    ]


def assert_redirects_to(client, label, path, data, destination):
    response = client.post(path, data=data)
    assert response.status_code == 302, (label, response.status_code)
    location = response.headers["Location"]
    assert location == destination, (label, location)
    assert "Response" not in location, (label, location)
    followed = client.get(location)
    assert followed.status_code == 200, (label, location, followed.status_code)


def test_every_admin_edit_form_redirects_back_to_its_page(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)

    for label, path, data, destination in edit_cases():
        # The real forms carry the page they were opened from in ``next``.
        assert_redirects_to(
            client, label, path, {**data, "next": destination}, destination
        )


def test_every_admin_edit_form_redirects_to_its_default_page(app, admin):
    seed(app)
    client = app.test_client()
    login_admin(client)

    for label, path, data, destination in edit_cases():
        assert_redirects_to(client, label, path, data, destination)


def test_question_set_title_edit_returns_to_the_workspace(app, admin):
    """The reported bug: the edit form answered with a stringified Response."""
    seed(app)
    client = app.test_client()
    login_admin(client)
    # The seeded set is PUBLISHED (read-only), so the edit needs a DRAFT set.
    question_set = question_set_service.create_question_set(
        title="مجموعه موقت", version="v0", description=""
    )
    target = f"/admin/question-sets/{question_set.id}"

    response = client.post(
        f"/admin/question-sets/{question_set.id}/edit",
        data={
            "title": "پرسش‌نامه ویرایش‌شده",
            "version": question_set.version,
            "description": question_set.description or "",
            "next": target,
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"] == target
    db.session.refresh(question_set)
    assert question_set.title == "پرسش‌نامه ویرایش‌شده"
    page = client.get(target, follow_redirects=True).get_data(as_text=True)
    assert "پرسش‌نامه ویرایش‌شده" in page
    assert "مجموعه سؤالات به‌روزرسانی شد." in page
