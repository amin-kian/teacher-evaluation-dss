import re
from datetime import date
from pathlib import Path

import jdatetime
import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app
from app.extensions import db
from app.models import (
    ClassOfferings,
    Courses,
    Departments,
    Enrollments,
    Professors,
    Semesters,
    Students,
    Users,
)
from app.services.classes import active_student_count
from app.services.semesters import parse_jalali_date
from app.services.validation import validate_password
from app.utils.search import make_search_key, normalize_label, normalize_search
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


def login(client, code, password="Demo@1234", *, follow_redirects=False):
    return client.post(
        "/login",
        data={"code": code, "password": password},
        follow_redirects=follow_redirects,
    )


def login_admin(client):
    response = login(client, "admin", "admin123")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin")


def add_account(
    *,
    role="PROFESSOR",
    code="9001",
    first="علی",
    last="رضایی",
    status="ACTIVE",
    password="Demo@1234",
):
    user = Users(
        username=code,
        password_hash=generate_password_hash(password),
        role=role,
        status=status,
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
    return {
        "user_id": user.id,
        "profile_id": profile.id,
        "code": code,
        "profile": profile,
        "user": user,
    }


def add_department(name="کامپیوتر", code="COMP", *, active=True):
    department = Departments(
        name=normalize_label(name),
        code=code.upper(),
        is_active=active,
    )
    db.session.add(department)
    db.session.commit()
    return department


def add_course(department_id, name="ساختمان داده‌ها", code="COMP201", *, active=True):
    course = Courses(
        department_id=department_id,
        name=normalize_label(name),
        course_code=code.upper(),
        is_active=active,
    )
    db.session.add(course)
    db.session.commit()
    return course


def add_semester(
    title="نیم‌سال اول ۱۴۰۵-۱۴۰۶",
    *,
    start=(1405, 7, 1),
    end=(1405, 11, 10),
    active=False,
):
    semester = Semesters(
        title=normalize_label(title),
        start_date=parse_jalali_date(*start),
        end_date=parse_jalali_date(*end),
        is_active=active,
    )
    if active:
        db.session.query(Semesters).filter(Semesters.is_active.is_(True)).update(
            {Semesters.is_active: False}, synchronize_session="fetch"
        )
    db.session.add(semester)
    db.session.commit()
    return semester


def add_class(
    course_id,
    professor_id,
    semester_id,
    class_code="01",
    *,
    active=True,
):
    offering = ClassOfferings(
        course_id=course_id,
        professor_id=professor_id,
        semester_id=semester_id,
        class_code=class_code.upper(),
        is_active=active,
    )
    db.session.add(offering)
    db.session.commit()
    return offering


def add_enrollment(student_id, class_id, status="ACTIVE"):
    enrollment = Enrollments(
        student_id=student_id,
        class_offering_id=class_id,
        status=status,
    )
    db.session.add(enrollment)
    db.session.commit()
    return enrollment


def filter_form_html(html):
    match = re.search(r'<form class="filters[^"]*"[^>]*>(.*?)</form>', html, re.S)
    assert match, "filter form not found"
    return match.group(1)


def base_class_setup():
    department = add_department("کامپیوتر", "COMP")
    course = add_course(department.id, "ساختمان داده‌ها", "COMP201")
    professor = add_account(
        role="PROFESSOR", code="9001", first="مریم", last="کریمی"
    )
    semester = add_semester(active=True)
    return {
        "department": department,
        "course": course,
        "professor": professor,
        "semester": semester,
    }


ADMIN_PATHS = [
    "/admin/departments",
    "/admin/departments/new",
    "/admin/courses",
    "/admin/courses/new",
    "/admin/semesters",
    "/admin/semesters/new",
    "/admin/classes",
    "/admin/classes/new",
    "/admin/classes/1",
    "/admin/classes/1/edit",
    "/admin/api/professors?q=",
    "/admin/api/students?q=",
    "/admin/api/courses?q=",
]


@pytest.mark.parametrize("path", ADMIN_PATHS)
def test_admin_academic_paths_redirect_anonymous_and_return_403_for_wrong_roles(
    app, path
):
    add_account(role="STUDENT", code="40001", first="زهرا", last="احمدی")
    add_account(role="PROFESSOR", code="9001", first="علی", last="رضایی")

    anonymous = app.test_client()
    response = anonymous.get(path)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]

    for code in ("40001", "9001"):
        client = app.test_client()
        assert login(client, code).status_code == 302
        response = client.get(path)
        assert response.status_code == 403
        assert "دسترسی غیرمجاز" in response.get_data(as_text=True)


def test_admin_academic_pages_load_for_admin(app, client, admin):
    setup = base_class_setup()
    offering = add_class(
        setup["course"].id,
        setup["professor"]["profile_id"],
        setup["semester"].id,
        "01",
    )
    login_admin(client)
    paths = [
        path.replace("/admin/classes/1", f"/admin/classes/{offering.id}")
        for path in ADMIN_PATHS
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------


def test_department_create_edit_toggle_normalization_and_duplicates(
    app, client, admin
):
    login_admin(client)
    response = client.post(
        "/admin/departments/new",
        data={"name": "  گروه  کامپيوتر ", "code": "comp-01"},
    )
    assert response.status_code == 302
    department = Departments.query.one()
    assert department.name == "گروه کامپیوتر"
    assert department.code == "COMP-01"
    assert department.is_active is True
    assert department.search_key == normalize_search("گروه کامپیوتر COMP-01")

    duplicate_name = client.post(
        "/admin/departments/new",
        data={"name": "گروه کامپیوتر", "code": "OTHER"},
    )
    assert duplicate_name.status_code == 200
    assert "این نام گروه قبلاً ثبت شده است." in duplicate_name.get_data(as_text=True)
    assert Departments.query.count() == 1

    duplicate_code = client.post(
        "/admin/departments/new",
        data={"name": "گروه دیگر", "code": "COMP-01"},
    )
    assert duplicate_code.status_code == 200
    assert "این کد گروه قبلاً ثبت شده است." in duplicate_code.get_data(as_text=True)
    assert Departments.query.count() == 1

    invalid_code = client.post(
        "/admin/departments/new",
        data={"name": "گروه آزمایشی", "code": "a"},
    )
    assert invalid_code.status_code == 200
    assert "2 تا 20 نویسه" in invalid_code.get_data(as_text=True)
    assert Departments.query.count() == 1

    add_course(department.id, "مبانی برنامه‌نویسی", "CS101")
    listing = client.get("/admin/departments").get_data(as_text=True)
    assert "گروه کامپیوتر" in listing
    assert "COMP-01" in listing
    assert "1" in listing

    second = add_department("گروه فیزیک", "PHYS")
    response = client.post(
        f"/admin/departments/{department.id}/edit",
        data={"name": "  گروه  رياضي ", "code": "math-02"},
    )
    assert response.status_code == 302
    db.session.expire_all()
    department = db.session.get(Departments, department.id)
    assert department.name == "گروه ریاضی"
    assert department.code == "MATH-02"

    duplicate_edit = client.post(
        f"/admin/departments/{second.id}/edit",
        data={"name": "گروه ریاضی", "code": "PHYS"},
    )
    assert duplicate_edit.status_code == 200
    assert "این نام گروه قبلاً ثبت شده است." in duplicate_edit.get_data(as_text=True)
    second = db.session.get(Departments, second.id)
    assert second.name == "گروه فیزیک"

    response = client.post(f"/admin/departments/{department.id}/toggle")
    assert response.status_code == 302
    department = db.session.get(Departments, department.id)
    assert department.is_active is False
    inactive_listing = client.get("/admin/departments?status=INACTIVE").get_data(
        as_text=True
    )
    assert "گروه ریاضی" in inactive_listing
    assert "غیرفعال" in inactive_listing

    client.post(f"/admin/departments/{department.id}/toggle")
    department = db.session.get(Departments, department.id)
    assert department.is_active is True


def test_department_list_search_partial_pagination_and_no_submit_button(
    app, client, admin
):
    for index in range(16):
        add_department(f"گروه آزمایشی {index}", f"D{index:03}")
    add_department("گروه ويژه", "SPEC-01")
    login_admin(client)

    html = client.get("/admin/departments?q=گروه ويژه&status=ACTIVE").get_data(
        as_text=True
    )
    assert "SPEC-01" in html
    assert "type=\"submit\"" not in filter_form_html(html)

    paged = client.get(
        "/admin/departments?q=گروه&status=ACTIVE&page=2"
    ).get_data(as_text=True)
    assert "page=2" in paged or "page=1" in paged
    assert "status=ACTIVE" in paged
    assert "q=%D8%AF%D8%B1%D8%AC" in paged or "q=%DA%AF%D8%B1%D9%88%D9%87" in paged

    page_one = client.get("/admin/departments?q=گروه&status=ACTIVE").get_data(
        as_text=True
    )
    assert "page=2" in page_one
    assert "status=ACTIVE" in page_one
    partial = client.get(
        "/admin/departments?q=گروه&status=ACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial
    assert "SPEC-01" not in partial


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------


def test_course_create_edit_toggle_normalization_duplicates_and_inactive_department(
    app, client, admin
):
    active_department = add_department("کامپیوتر", "COMP")
    inactive_department = add_department("ریاضی", "MATH", active=False)
    login_admin(client)

    response = client.post(
        "/admin/courses/new",
        data={
            "department_id": active_department.id,
            "name": "  مباني   برنامه‌نويسي ",
            "course_code": "comp101",
        },
    )
    assert response.status_code == 302
    course = Courses.query.one()
    assert course.name == "مبانی برنامه‌نویسی"
    assert course.course_code == "COMP101"
    assert course.search_key == normalize_search("مبانی برنامه‌نویسی COMP101")
    assert course.is_active is True

    duplicate_code = client.post(
        "/admin/courses/new",
        data={
            "department_id": active_department.id,
            "name": "درس دیگر",
            "course_code": "COMP101",
        },
    )
    assert duplicate_code.status_code == 200
    assert "این کد درس قبلاً ثبت شده است." in duplicate_code.get_data(as_text=True)
    assert Courses.query.count() == 1

    inactive_create = client.post(
        "/admin/courses/new",
        data={
            "department_id": inactive_department.id,
            "name": "درس غیرفعال",
            "course_code": "MATH999",
        },
    )
    assert inactive_create.status_code == 200
    assert "گروه انتخاب‌شده غیرفعال است" in inactive_create.get_data(as_text=True)
    assert Courses.query.count() == 1

    response = client.post(
        f"/admin/courses/{course.id}/edit",
        data={
            "department_id": inactive_department.id,
            "name": "مبانی برنامه‌نویسی",
            "course_code": "COMP101",
        },
    )
    assert response.status_code == 200
    assert "گروه انتخاب‌شده غیرفعال است" in response.get_data(as_text=True)

    # The current inactive department remains valid when it is not changed.
    course.department_id = inactive_department.id
    db.session.commit()
    response = client.post(
        f"/admin/courses/{course.id}/edit",
        data={
            "department_id": inactive_department.id,
            "name": "  مبانی   برنامه‌نویسی پیشرفته ",
            "course_code": "comp-102",
        },
    )
    assert response.status_code == 302
    course = db.session.get(Courses, course.id)
    assert course.name == "مبانی برنامه‌نویسی پیشرفته"
    assert course.course_code == "COMP-102"
    assert course.department_id == inactive_department.id

    list_html = client.get("/admin/courses?status=ACTIVE").get_data(as_text=True)
    assert "گروه غیرفعال" in list_html
    assert "COMP-102" in list_html
    assert "type=\"submit\"" not in filter_form_html(list_html)

    response = client.post(f"/admin/courses/{course.id}/toggle")
    assert response.status_code == 302
    course = db.session.get(Courses, course.id)
    assert course.is_active is False
    inactive_html = client.get("/admin/courses?status=INACTIVE").get_data(as_text=True)
    assert "COMP-102" in inactive_html
    assert "غیرفعال" in inactive_html


def test_course_list_search_by_department_name_partial_and_filters(app, client, admin):
    cs = add_department("کامپیوتر", "COMP")
    math = add_department("ریاضی", "MATH", active=False)
    add_course(cs.id, "ساختمان داده‌ها", "COMP201")
    add_course(math.id, "ریاضی عمومی ۱", "MATH101")
    login_admin(client)

    html = client.get("/admin/courses?q=کامپیوتر").get_data(as_text=True)
    assert "COMP201" in html
    assert "MATH101" not in html

    arabic = client.get("/admin/courses?q=رياضي").get_data(as_text=True)
    assert "MATH101" in arabic
    assert "COMP201" not in arabic

    filtered = client.get(
        f"/admin/courses?department={math.id}&status=ACTIVE"
    ).get_data(as_text=True)
    assert "MATH101" in filtered
    assert "COMP201" not in filtered
    assert f"department={math.id}" in filtered
    assert "status=ACTIVE" in filtered
    partial = client.get(
        f"/admin/courses?department={math.id}&status=ACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial

    form_html = client.get("/admin/courses/new").get_data(as_text=True)
    assert "ریاضی" not in form_html
    edit_html = client.get(f"/admin/courses/{Courses.query.filter_by(course_code='MATH101').one().id}/edit").get_data(as_text=True)
    assert "ریاضی" in edit_html


# ---------------------------------------------------------------------------
# Semesters
# ---------------------------------------------------------------------------


def test_semester_jalali_conversion_display_sorting_and_duplicate(
    app, client, admin
):
    login_admin(client)
    response = client.post(
        "/admin/semesters/new",
        data={
            "title": "  نيم‌سال   اول ۱۴۰۵-۱۴۰۶ ",
            "start_date_year": "1405",
            "start_date_month": "7",
            "start_date_day": "1",
            "end_date_year": "1405",
            "end_date_month": "11",
            "end_date_day": "10",
        },
    )
    assert response.status_code == 302
    semester = Semesters.query.one()
    assert semester.title == "نیم‌سال اول ۱۴۰۵-۱۴۰۶"
    assert semester.start_date == jdatetime.date(1405, 7, 1).togregorian()
    assert semester.start_date == date(2026, 9, 23)
    assert semester.end_date == date(2027, 1, 30)
    assert semester.is_active is False
    assert semester.search_key == normalize_search("نیم‌سال اول ۱۴۰۵-۱۴۰۶")

    listing = client.get("/admin/semesters").get_data(as_text=True)
    assert "1405/07/01" in listing
    assert "1405/11/10" in listing
    assert "run!" not in listing
    assert "dir=\"ltr\"" in listing
    assert "type=\"submit\"" not in filter_form_html(listing)

    duplicate = client.post(
        "/admin/semesters/new",
        data={
            "title": "نیم‌سال اول ۱۴۰۵-۱۴۰۶",
            "start_date_year": "1405",
            "start_date_month": "7",
            "start_date_day": "2",
            "end_date_year": "1405",
            "end_date_month": "11",
            "end_date_day": "10",
        },
    )
    assert duplicate.status_code == 200
    assert "این عنوان نیم‌سال قبلاً ثبت شده است." in duplicate.get_data(as_text=True)
    assert Semesters.query.count() == 1

    later = add_semester(
        "نیم‌سال دوم ۱۴۰۵-۱۴۰۶",
        start=(1405, 8, 1),
        end=(1405, 12, 1),
    )
    listing = client.get("/admin/semesters").get_data(as_text=True)
    assert listing.index(later.title) < listing.index(semester.title)

    client.post(f"/admin/semesters/{semester.id}/toggle")
    active_listing = client.get("/admin/semesters").get_data(as_text=True)
    assert "is-active-row" in active_listing
    assert "نیم‌سال فعال قبلی" in active_listing
    partial = client.get("/admin/semesters?partial=1").get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial


@pytest.mark.parametrize(
    ("date_values", "expected"),
    [
        ((1405, 6, 32), "تاریخ واردشده معتبر نیست."),
        ((1405, 13, 1), "تاریخ واردشده معتبر نیست."),
        ((1405, 0, 1), "تاریخ واردشده معتبر نیست."),
    ],
)
def test_semester_invalid_jalali_dates_rejected(
    app, client, admin, date_values, expected
):
    login_admin(client)
    year, month, day = date_values
    response = client.post(
        "/admin/semesters/new",
        data={
            "title": "نیم‌سال نامعتبر",
            "start_date_year": str(year),
            "start_date_month": str(month),
            "start_date_day": str(day),
            "end_date_year": "1405",
            "end_date_month": "11",
            "end_date_day": "10",
        },
    )
    assert response.status_code == 200
    assert expected in response.get_data(as_text=True)
    assert Semesters.query.count() == 0


def test_semester_end_date_must_be_after_start_and_activation_transaction(
    app, client, admin
):
    first = add_semester("نیم‌سال اول", start=(1405, 7, 1), end=(1405, 11, 10))
    second = add_semester("نیم‌سال دوم", start=(1405, 8, 1), end=(1405, 12, 1))
    login_admin(client)

    before = client.post(
        "/admin/semesters/new",
        data={
            "title": "نیم‌سال معکوس",
            "start_date_year": "1405",
            "start_date_month": "7",
            "start_date_day": "10",
            "end_date_year": "1405",
            "end_date_month": "7",
            "end_date_day": "10",
        },
    )
    assert before.status_code == 200
    assert "تاریخ پایان باید بعد از تاریخ شروع باشد." in before.get_data(as_text=True)
    assert Semesters.query.count() == 2

    response = client.post(f"/admin/semesters/{first.id}/toggle")
    assert response.status_code == 302
    db.session.expire_all()
    assert db.session.get(Semesters, first.id).is_active is True
    assert db.session.get(Semesters, second.id).is_active is False
    assert Semesters.query.filter_by(is_active=True).count() == 1

    client.post(f"/admin/semesters/{second.id}/toggle")
    assert db.session.get(Semesters, first.id).is_active is False
    assert db.session.get(Semesters, second.id).is_active is True
    assert Semesters.query.filter_by(is_active=True).count() == 1

    client.post(f"/admin/semesters/{second.id}/toggle")
    assert Semesters.query.filter_by(is_active=True).count() == 0

    # Activating during creation also leaves exactly one active semester.
    client.post(f"/admin/semesters/{first.id}/toggle")
    created_active = client.post(
        "/admin/semesters/new",
        data={
            "title": "نیم‌سال سوم",
            "start_date_year": "1405",
            "start_date_month": "9",
            "start_date_day": "1",
            "end_date_year": "1405",
            "end_date_month": "12",
            "end_date_day": "1",
            "is_active": "1",
        },
    )
    assert created_active.status_code == 302
    assert db.session.get(Semesters, first.id).is_active is False
    third = Semesters.query.filter_by(title="نیم‌سال سوم").one()
    assert third.is_active is True
    assert Semesters.query.filter_by(is_active=True).count() == 1


# ---------------------------------------------------------------------------
# Class offerings
# ---------------------------------------------------------------------------


def test_class_create_edit_toggle_duplicates_and_inactive_choices(
    app, client, admin
):
    setup = base_class_setup()
    department = setup["department"]
    course = setup["course"]
    professor = setup["professor"]
    semester = setup["semester"]
    second_professor = add_account(
        role="PROFESSOR", code="9002", first="علی", last="رضایی"
    )
    login_admin(client)

    response = client.post(
        "/admin/classes/new",
        data={
            "course_id": course.id,
            "professor_id": professor["profile_id"],
            "semester_id": semester.id,
            "class_code": "a1",
        },
    )
    assert response.status_code == 302
    offering = ClassOfferings.query.one()
    assert offering.class_code == "A1"
    assert offering.is_active is True

    duplicate = client.post(
        "/admin/classes/new",
        data={
            "course_id": course.id,
            "professor_id": second_professor["profile_id"],
            "semester_id": semester.id,
            "class_code": "A1",
        },
    )
    assert duplicate.status_code == 200
    assert "این کلاس با این درس، نیم‌سال و کد گروه قبلاً ثبت شده است." in duplicate.get_data(
        as_text=True
    )
    assert ClassOfferings.query.count() == 1

    course.is_active = False
    db.session.commit()
    inactive_course_class = client.post(
        "/admin/classes/new",
        data={
            "course_id": course.id,
            "professor_id": professor["profile_id"],
            "semester_id": semester.id,
            "class_code": "B1",
        },
    )
    assert inactive_course_class.status_code == 200
    assert "درس انتخاب‌شده غیرفعال است" in inactive_course_class.get_data(
        as_text=True
    )
    assert ClassOfferings.query.count() == 1
    course.is_active = True
    db.session.commit()

    disabled_professor = add_account(
        role="PROFESSOR", code="9003", first="حسین", last="محمدی", status="DISABLED"
    )
    inactive_professor_class = client.post(
        "/admin/classes/new",
        data={
            "course_id": course.id,
            "professor_id": disabled_professor["profile_id"],
            "semester_id": semester.id,
            "class_code": "B2",
        },
    )
    assert inactive_professor_class.status_code == 200
    assert "استاد انتخاب‌شده فعال نیست" in inactive_professor_class.get_data(
        as_text=True
    )
    assert ClassOfferings.query.count() == 1

    # Existing inactive course/professor values remain valid on edit.
    course.is_active = False
    db.session.get(Users, professor["user_id"]).status = "DISABLED"
    db.session.commit()
    validated_edit = client.post(
        f"/admin/classes/{offering.id}/edit",
        data={
            "course_id": course.id,
            "professor_id": professor["profile_id"],
            "semester_id": semester.id,
            "class_code": "b2",
        },
    )
    assert validated_edit.status_code == 302
    offering = db.session.get(ClassOfferings, offering.id)
    assert offering.class_code == "B2"
    assert offering.course_id == course.id
    assert offering.professor_id == professor["profile_id"]

    second_inactive_course = add_course(
        department.id, "درس غیرفعال دوم", "COMP999", active=False
    )
    rejected_edit = client.post(
        f"/admin/classes/{offering.id}/edit",
        data={
            "course_id": second_inactive_course.id,
            "professor_id": professor["profile_id"],
            "semester_id": semester.id,
            "class_code": "B2",
        },
    )
    assert rejected_edit.status_code == 200
    assert "درس انتخاب‌شده غیرفعال است" in rejected_edit.get_data(as_text=True)
    assert db.session.get(ClassOfferings, offering.id).course_id == course.id

    student = add_account(role="STUDENT", code="40001", first="زهرا", last="احمدی")
    enrollment = add_enrollment(student["profile_id"], offering.id)
    response = client.post(f"/admin/classes/{offering.id}/toggle")
    assert response.status_code == 302
    db.session.expire_all()
    offering = db.session.get(ClassOfferings, offering.id)
    assert offering.is_active is False
    assert db.session.get(Enrollments, enrollment.id).status == "ACTIVE"
    assert active_student_count(offering.id) == 1
    listing = client.get("/admin/classes?semester=all").get_data(as_text=True)
    assert "B2" in listing
    assert "استاد غیرفعال" in listing
    assert "غیرفعال" in listing


def test_classes_default_active_semester_search_filters_and_partial(
    app, client, admin
):
    cs = add_department("کامپیوتر", "COMP")
    math = add_department("ریاضی", "MATH")
    course_cs = add_course(cs.id, "ساختمان داده‌ها", "COMP201")
    course_math = add_course(math.id, "ریاضی عمومی ۱", "MATH101")
    p1 = add_account(role="PROFESSOR", code="9001", first="مریم", last="کریمی")
    p2 = add_account(role="PROFESSOR", code="9002", first="علی", last="رضایی")
    active_semester = add_semester("نیم‌سال فعال", active=True)
    inactive_semester = add_semester(
        "نیم‌سال غیرفعال",
        start=(1405, 8, 1),
        end=(1405, 12, 1),
        active=False,
    )
    offering_active = add_class(
        course_cs.id, p1["profile_id"], active_semester.id, "07", active=True
    )
    offering_inactive = add_class(
        course_math.id, p2["profile_id"], inactive_semester.id, "02", active=False
    )
    login_admin(client)

    new_form = client.get("/admin/classes/new").get_data(as_text=True)
    assert "نیم‌سال فعال" in new_form
    assert "نیم‌سال غیرفعال" not in new_form
    edit_inactive_form = client.get(
        f"/admin/classes/{offering_inactive.id}/edit"
    ).get_data(as_text=True)
    assert "نیم‌سال غیرفعال" in edit_inactive_form

    default_html = client.get("/admin/classes").get_data(as_text=True)
    assert "COMP201" in default_html
    assert "MATH101" not in default_html
    assert "type=\"submit\"" not in filter_form_html(default_html)

    all_html = client.get("/admin/classes?semester=all").get_data(as_text=True)
    assert "COMP201" in all_html and "MATH101" in all_html

    inactive_semester_html = client.get(
        f"/admin/classes?semester={inactive_semester.id}"
    ).get_data(as_text=True)
    assert "MATH101" in inactive_semester_html
    assert "COMP201" not in inactive_semester_html
    assert "غیرفعال" in inactive_semester_html

    for query in (
        "کریمی comp 07",
        "COMP2",
        "كريمي",
        "۰۷",
        "داده‌ها ساختمان",
    ):
        results = client.get(
            f"/admin/classes?semester=all&q={query}"
        ).get_data(as_text=True)
        assert "COMP201" in results, query

    second_results = client.get(
        "/admin/classes?semester=all&q=رضایی ریاضی 02"
    ).get_data(as_text=True)
    assert "MATH101" in second_results
    assert "COMP201" not in second_results

    filtered = client.get(
        f"/admin/classes?semester=all&department={cs.id}&status=ACTIVE"
    ).get_data(as_text=True)
    assert "COMP201" in filtered
    assert "MATH101" not in filtered
    assert f"department={cs.id}" in filtered
    assert "status=ACTIVE" in filtered
    assert "semester=all" in filtered

    partial = client.get(
        "/admin/classes?semester=all&q=COMP201&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial
    assert "MATH101" not in partial
    assert offering_active.id and offering_inactive.id


def test_classes_pagination_preserves_filters_and_partial(app, client, admin):
    setup = base_class_setup()
    for index in range(16):
        add_class(
            setup["course"].id,
            setup["professor"]["profile_id"],
            setup["semester"].id,
            f"C{index:02}",
        )
    login_admin(client)
    html = client.get(
        f"/admin/classes?q=ساختمان&semester={setup['semester'].id}"
        f"&department={setup['department'].id}&status=ACTIVE"
    ).get_data(as_text=True)
    assert "page=2" in html
    assert f"semester={setup['semester'].id}" in html
    assert f"department={setup['department'].id}" in html
    assert "status=ACTIVE" in html
    assert "q=%D8%B3%D8%A7%D8%AE%D8%AA%D9%85%D8%A7%D9%86" in html
    partial = client.get(
        f"/admin/classes?q=ساختمان&semester={setup['semester'].id}"
        f"&department={setup['department'].id}&status=ACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial


def test_courses_and_semesters_pagination_preserves_filters_and_partial(
    app, client, admin
):
    department = add_department("کامپیوتر", "COMP")
    for index in range(16):
        add_course(department.id, f"درس آزمایشی {index}", f"C{index:03}")
    for index in range(16):
        add_semester(
            f"نیم‌سال آزمایشی {index}",
            start=(1405, 1, 1),
            end=(1405, 6, 31),
        )
    login_admin(client)

    courses = client.get(
        f"/admin/courses?q=درس&department={department.id}&status=ACTIVE"
    ).get_data(as_text=True)
    assert "page=2" in courses
    assert f"department={department.id}" in courses
    assert "status=ACTIVE" in courses
    assert "q=%D8%AF%D8%B1%D8%B3" in courses
    courses_partial = client.get(
        f"/admin/courses?q=درس&department={department.id}&status=ACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in courses_partial
    assert "data-live-fragment" in courses_partial

    semesters = client.get("/admin/semesters?q=نیم‌سال&status=INACTIVE").get_data(
        as_text=True
    )
    assert "page=2" in semesters
    assert "status=INACTIVE" in semesters
    assert "q=%D9%86%DB%8C%D9%85" in semesters
    semesters_partial = client.get(
        "/admin/semesters?q=نیم‌سال&status=INACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in semesters_partial
    assert "data-live-fragment" in semesters_partial


# ---------------------------------------------------------------------------
# Search-select APIs
# ---------------------------------------------------------------------------


def test_search_select_apis_active_only_max_20_and_normalized(app, client, admin):
    for index in range(25):
        add_account(
            role="STUDENT",
            code=f"400{index + 1:02}",
            first="علی",
            last="رضایی",
        )
    add_account(
        role="STUDENT", code="49999", first="علی", last="رضایی", status="DISABLED"
    )
    for index in range(25):
        add_account(
            role="PROFESSOR",
            code=f"90{index + 1:02}",
            first="مریم",
            last="کریمی",
        )
    add_account(
        role="PROFESSOR", code="9999", first="مریم", last="کریمی", status="PENDING"
    )
    department = add_department("کامپیوتر", "COMP")
    for index in range(21):
        add_course(department.id, f"درس نمونه {index}", f"C{index:03}")
    add_course(department.id, "درس غیرفعال", "C999", active=False)
    login_admin(client)

    students = client.get("/admin/api/students?q=").get_json()
    assert len(students) == 20
    assert all(item["code"] != "49999" for item in students)
    assert {"id", "code", "name", "full_name"} <= set(students[0])
    assert client.get("/admin/api/students?q=49999").get_json() == []
    arabic_student = client.get("/admin/api/students?q=علي رضايي").get_json()
    assert len(arabic_student) == 20
    assert any(item["code"] == "40001" for item in arabic_student)
    persian_code = client.get("/admin/api/students?q=۴۰۰۰۱").get_json()
    assert [item["code"] for item in persian_code] == ["40001"]
    reverse_name = client.get("/admin/api/students?q=رضایی علی").get_json()
    assert any(item["code"] == "40001" for item in reverse_name)

    professors = client.get("/admin/api/professors?q=").get_json()
    assert len(professors) == 20
    assert all(item["code"] != "9999" for item in professors)
    assert client.get("/admin/api/professors?q=9999").get_json() == []
    normalized_prof = client.get("/admin/api/professors?q=كريمي").get_json()
    assert len(normalized_prof) == 20
    assert client.get("/admin/api/professors?q=۹۰۰۱").get_json()[0]["code"] == "9001"

    courses = client.get("/admin/api/courses?q=").get_json()
    assert len(courses) == 20
    assert all(item["code"] != "C999" for item in courses)
    assert client.get("/admin/api/courses?q=غیرفعال").get_json() == []
    assert any(
        item["code"] == "C000"
        for item in client.get("/admin/api/courses?q=نمونه").get_json()
    )


# ---------------------------------------------------------------------------
# Enrollments
# ---------------------------------------------------------------------------


def test_class_detail_single_add_duplicate_drop_restore_and_non_active(
    app, client, admin
):
    setup = base_class_setup()
    offering = add_class(
        setup["course"].id,
        setup["professor"]["profile_id"],
        setup["semester"].id,
        "01",
    )
    student = add_account(role="STUDENT", code="40001", first="زهرا", last="احمدی")
    disabled = add_account(
        role="STUDENT",
        code="40002",
        first="محمد",
        last="حسینی",
        status="DISABLED",
    )
    login_admin(client)

    detail = client.get(f"/admin/classes/{offering.id}")
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert setup["course"].name in html
    assert setup["professor"]["profile"].first_name in html
    assert setup["semester"].title in html
    assert "01" in html
    assert "aria-label=\"مسیر صفحه\"" in html
    assert "data-search-select" in html
    assert "/admin/api/students" in html
    assert f"/admin/classes/{offering.id}/enrollments" in html
    assert f"/admin/classes/{offering.id}/enrollments/bulk" in html
    assert "تعداد دانشجویان فعال" in html

    response = client.post(
        f"/admin/classes/{offering.id}/enrollments",
        data={"student_id": student["profile_id"]},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "دانشجو با موفقیت به کلاس افزوده شد." in response.get_data(as_text=True)
    enrollment = Enrollments.query.filter_by(
        class_offering_id=offering.id, student_id=student["profile_id"]
    ).one()
    assert enrollment.status == "ACTIVE"
    assert enrollment.enrolled_at is not None
    assert active_student_count(offering.id) == 1
    roster_html = client.get(f"/admin/classes/{offering.id}").get_data(as_text=True)
    assert "40001" in roster_html
    assert "زهرا احمدی" in roster_html

    duplicate = client.post(
        f"/admin/classes/{offering.id}/enrollments",
        data={"student_id": student["profile_id"]},
        follow_redirects=True,
    )
    assert "این دانشجو قبلاً در این کلاس ثبت‌نام شده است" in duplicate.get_data(
        as_text=True
    )
    assert Enrollments.query.count() == 1

    inactive_student = client.post(
        f"/admin/classes/{offering.id}/enrollments",
        data={"student_id": disabled["profile_id"]},
        follow_redirects=True,
    )
    assert "این دانشجو فعال نیست" in inactive_student.get_data(as_text=True)
    assert Enrollments.query.count() == 1

    dropped = client.post(
        f"/admin/classes/{offering.id}/enrollments/{enrollment.id}/drop",
        follow_redirects=True,
    )
    assert dropped.status_code == 200
    assert "حذف شد" in dropped.get_data(as_text=True)
    db.session.expire_all()
    enrollment = db.session.get(Enrollments, enrollment.id)
    assert enrollment.status == "DROPPED"
    assert Enrollments.query.count() == 1
    assert active_student_count(offering.id) == 0
    dropped_roster = client.get(
        f"/admin/classes/{offering.id}?status=DROPPED"
    ).get_data(as_text=True)
    assert "40001" in dropped_roster
    assert "حذف‌شده" in dropped_roster
    active_roster = client.get(
        f"/admin/classes/{offering.id}?status=ACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "40001" not in active_roster

    restored = client.post(
        f"/admin/classes/{offering.id}/enrollments/{enrollment.id}/restore",
        follow_redirects=True,
    )
    assert restored.status_code == 200
    assert "بازگردانده شد" in restored.get_data(as_text=True)
    assert db.session.get(Enrollments, enrollment.id).status == "ACTIVE"
    assert active_student_count(offering.id) == 1


def test_roster_live_search_filter_partial_and_pagination(app, client, admin):
    setup = base_class_setup()
    offering = add_class(
        setup["course"].id,
        setup["professor"]["profile_id"],
        setup["semester"].id,
        "01",
    )
    for index in range(16):
        student = add_account(
            role="STUDENT",
            code=f"500{index + 1:02}",
            first="دانشجوی",
            last=f"آزمایشی {index}",
        )
        add_enrollment(student["profile_id"], offering.id, "ACTIVE")
    dropped_student = add_account(
        role="STUDENT", code="50099", first="علی", last="رضایی"
    )
    add_enrollment(dropped_student["profile_id"], offering.id, "DROPPED")
    login_admin(client)

    page = client.get(
        f"/admin/classes/{offering.id}?q=دانشجوی&status=ACTIVE"
    ).get_data(as_text=True)
    assert "page=2" in page
    assert f"/admin/classes/{offering.id}?page=2" in page
    assert "status=ACTIVE" in page
    assert "q=%D8%AF%D8%A7%D9%86%D8%B4%D8%AC%D9%88%DB%8C" in page
    assert "50099" not in page
    assert "type=\"submit\"" not in filter_form_html(page)

    partial = client.get(
        f"/admin/classes/{offering.id}?q=علي&status=ACTIVE&partial=1"
    ).get_data(as_text=True)
    assert "<html" not in partial
    assert "data-live-fragment" in partial
    assert "50099" not in partial

    dropped_partial = client.get(
        f"/admin/classes/{offering.id}?q=علي&status=DROPPED&partial=1"
    ).get_data(as_text=True)
    assert "50099" in dropped_partial
    assert "حذف‌شده" in dropped_partial

    arabic_search = client.get(
        f"/admin/classes/{offering.id}?q=علي&status=DROPPED&partial=1"
    ).get_data(as_text=True)
    assert "علی رضایی" in arabic_search


def test_bulk_enrollment_summary_transaction_and_persian_digits(
    app, client, admin
):
    setup = base_class_setup()
    offering = add_class(
        setup["course"].id,
        setup["professor"]["profile_id"],
        setup["semester"].id,
        "01",
    )
    first = add_account(role="STUDENT", code="40001", first="زهرا", last="احمدی")
    second = add_account(role="STUDENT", code="40002", first="محمد", last="حسینی")
    third = add_account(role="STUDENT", code="40003", first="فاطمه", last="محمدی")
    inactive = add_account(
        role="STUDENT",
        code="40004",
        first="امیر",
        last="کاظمی",
        status="DISABLED",
    )
    fifth = add_account(role="STUDENT", code="40005", first="سارا", last="موسوی")
    existing = add_enrollment(second["profile_id"], offering.id, "ACTIVE")
    dropped = add_enrollment(third["profile_id"], offering.id, "DROPPED")
    login_admin(client)

    response = client.post(
        f"/admin/classes/{offering.id}/enrollments/bulk",
        data={"codes": "۴۰۰۰۱، 40005\n40002 40003, 40004\n40099 abc 12"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    summary = response.get_data(as_text=True)
    assert "افزوده شد: 3" in summary
    assert "قبلاً ثبت‌نام شده: 1" in summary
    assert "یافت نشد: 40099" in summary
    assert "دانشجوی غیرفعال: 40004" in summary
    assert "قالب نامعتبر: abc، 12" in summary

    active_codes = {
        student.student_number
        for student in Students.query.join(
            Enrollments, Enrollments.student_id == Students.id
        ).filter(
            Enrollments.class_offering_id == offering.id,
            Enrollments.status == "ACTIVE",
        )
    }
    assert active_codes == {"40001", "40002", "40003", "40005"}
    assert Enrollments.query.filter_by(class_offering_id=offering.id).count() == 4
    assert db.session.get(Enrollments, dropped.id).status == "ACTIVE"
    assert db.session.get(Enrollments, existing.id).status == "ACTIVE"
    assert active_student_count(offering.id) == 4
    assert first and fifth and inactive

    # The same code twice in one paste is not inserted twice.
    second_class = add_class(
        setup["course"].id,
        setup["professor"]["profile_id"],
        setup["semester"].id,
        "02",
    )
    duplicate_tokens = client.post(
        f"/admin/classes/{second_class.id}/enrollments/bulk",
        data={"codes": "40001\n40001"},
        follow_redirects=True,
    )
    assert "افزوده شد: 1" in duplicate_tokens.get_data(as_text=True)
    assert "قبلاً ثبت‌نام شده: 1" in duplicate_tokens.get_data(as_text=True)
    assert (
        Enrollments.query.filter_by(class_offering_id=second_class.id).count() == 1
    )

    empty = client.post(
        f"/admin/classes/{offering.id}/enrollments/bulk",
        data={"codes": "   "},
        follow_redirects=True,
    )
    assert "هیچ شماره دانشجویی وارد نشده است." in empty.get_data(as_text=True)


# ---------------------------------------------------------------------------
# My classes pages and dashboards
# ---------------------------------------------------------------------------


def test_student_and_professor_my_classes_grouping_and_empty_states(
    app, client, admin
):
    active_semester = add_semester("نیم‌سال فعال", active=True)
    inactive_semester = add_semester(
        "نیم‌سال قدیمی",
        start=(1404, 7, 1),
        end=(1404, 11, 10),
        active=False,
    )
    department = add_department("کامپیوتر", "COMP")
    course_a = add_course(department.id, "درس الف", "AAA101")
    course_b = add_course(department.id, "درس ب", "BBB101")
    course_c = add_course(department.id, "درس ج", "CCC101")
    course_d = add_course(department.id, "درس د", "DDD101")
    student1 = add_account(role="STUDENT", code="40001", first="زهرا", last="احمدی")
    student2 = add_account(role="STUDENT", code="40002", first="محمد", last="حسینی")
    student3 = add_account(role="STUDENT", code="40003", first="سارا", last="موسوی")
    professor1 = add_account(role="PROFESSOR", code="9001", first="مریم", last="کریمی")
    professor2 = add_account(role="PROFESSOR", code="9002", first="علی", last="رضایی")
    professor3 = add_account(role="PROFESSOR", code="9003", first="حسین", last="محمدی")
    class_a = add_class(
        course_a.id, professor1["profile_id"], active_semester.id, "01"
    )
    class_b = add_class(
        course_b.id, professor1["profile_id"], active_semester.id, "01"
    )
    class_c = add_class(
        course_c.id, professor1["profile_id"], inactive_semester.id, "01", active=False
    )
    class_d = add_class(
        course_d.id, professor2["profile_id"], active_semester.id, "01"
    )
    add_enrollment(student1["profile_id"], class_a.id, "ACTIVE")
    add_enrollment(student1["profile_id"], class_b.id, "DROPPED")
    add_enrollment(student1["profile_id"], class_c.id, "ACTIVE")
    add_enrollment(student2["profile_id"], class_d.id, "ACTIVE")
    assert student3 and professor3

    student_client = app.test_client()
    assert login(student_client, "40001").status_code == 302
    student_page = student_client.get("/student/classes")
    assert student_page.status_code == 200
    student_html = student_page.get_data(as_text=True)
    assert "AAA101" in student_html
    assert "CCC101" in student_html
    assert "BBB101" not in student_html
    assert "DDD101" not in student_html
    assert student_html.index("نیم‌سال فعال") < student_html.index("نیم‌سال قدیمی")
    assert "کلاس غیرفعال" in student_html
    assert "کلاس‌های من" in student_html
    dashboard_html = student_client.get("/student").get_data(as_text=True)
    assert 'href="/student/classes"' in dashboard_html

    empty_student = app.test_client()
    assert login(empty_student, "40003").status_code == 302
    empty_html = empty_student.get("/student/classes").get_data(as_text=True)
    assert "کلاسی برای نمایش نیست" in empty_html

    professor_client = app.test_client()
    assert login(professor_client, "9001").status_code == 302
    professor_html = professor_client.get("/professor/classes").get_data(as_text=True)
    assert "AAA101" in professor_html
    assert "BBB101" in professor_html
    assert "CCC101" in professor_html
    assert "DDD101" not in professor_html
    assert "کلاس غیرفعال" in professor_html
    professor_dashboard = professor_client.get("/professor").get_data(as_text=True)
    assert 'href="/professor/classes"' in professor_dashboard

    empty_professor = app.test_client()
    assert login(empty_professor, "9003").status_code == 302
    assert (
        "کلاسی برای نمایش نیست"
        in empty_professor.get("/professor/classes").get_data(as_text=True)
    )

    # Cross-role and admin access is forbidden.
    other_student = app.test_client()
    assert login(other_student, "40002").status_code == 302
    assert other_student.get("/professor/classes").status_code == 403
    assert professor_client.get("/student/classes").status_code == 403
    admin_client = app.test_client()
    login_admin(admin_client)
    assert admin_client.get("/student/classes").status_code == 403
    assert admin_client.get("/professor/classes").status_code == 403


# ---------------------------------------------------------------------------
# Seed command, shared list contract
# ---------------------------------------------------------------------------


def test_seed_demo_is_idempotent_creates_expected_data_and_logins(app, admin):
    runner = app.test_cli_runner()
    first = runner.invoke(args=["seed-demo"])
    assert first.exit_code == 0, first.output
    assert "9001" in first.output
    assert "40001" in first.output
    assert "Demo@1234" in first.output

    assert Professors.query.count() == 4
    assert Students.query.count() == 12
    assert Departments.query.count() == 3
    assert Courses.query.count() == 5
    assert Semesters.query.count() == 1
    assert ClassOfferings.query.count() == 6
    assert {department.name for department in Departments.query.all()} == {
        "کامپیوتر",
        "ریاضی",
        "فیزیک",
    }
    assert {
        professor.personnel_code for professor in Professors.query.all()
    } == {"9001", "9002", "9003", "9004"}
    assert {
        student.student_number for student in Students.query.all()
    } == {f"400{index:02}" for index in range(1, 13)}
    # Every account status has a demo row, so every badge has something to show.
    assert {
        user.status for user in Users.query.filter(Users.role != "ADMIN")
    } == {"ACTIVE", "PENDING", "REJECTED", "DISABLED"}
    assert (
        Users.query.filter_by(username="40011").one().status == "PENDING"
    )
    assert validate_password("Demo@1234") == "Demo@1234"
    sample_professor_user = Users.query.filter_by(username="9001").one()
    sample_student_user = Users.query.filter_by(username="40001").one()
    assert check_password_hash(sample_professor_user.password_hash, "Demo@1234")
    assert check_password_hash(sample_student_user.password_hash, "Demo@1234")

    semester = Semesters.query.one()
    assert semester.title == "نیم‌سال اول ۱۴۰۵-۱۴۰۶"
    assert semester.is_active is True
    assert semester.start_date == date(2026, 9, 23)
    assert semester.end_date == date(2027, 1, 30)

    for offering in ClassOfferings.query.all():
        count = active_student_count(offering.id)
        if offering.is_active:
            assert 5 <= count <= 10, (offering.id, count)
        else:
            # The inactive demo class exists for the «غیرفعال» badge, not a roster.
            assert count == 0, (offering.id, count)

    professor_departments = {}
    for offering, course in (
        db.session.query(ClassOfferings, Courses)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .all()
    ):
        professor_departments.setdefault(offering.professor_id, set()).add(
            course.department_id
        )
    assert any(len(departments) >= 2 for departments in professor_departments.values())

    counts = (
        Professors.query.count(),
        Students.query.count(),
        Departments.query.count(),
        Courses.query.count(),
        Semesters.query.count(),
        ClassOfferings.query.count(),
        Enrollments.query.count(),
    )
    second = runner.invoke(args=["seed-demo"])
    assert second.exit_code == 0, second.output
    assert counts == (
        Professors.query.count(),
        Students.query.count(),
        Departments.query.count(),
        Courses.query.count(),
        Semesters.query.count(),
        ClassOfferings.query.count(),
        Enrollments.query.count(),
    )

    student_client = app.test_client()
    assert login(student_client, "40001", "Demo@1234").status_code == 302
    professor_client = app.test_client()
    assert login(professor_client, "9001", "Demo@1234").status_code == 302


def test_new_list_templates_have_no_submit_buttons_and_share_fragment_contract(
    app, client, admin
):
    template_root = Path(app.root_path) / "templates"
    for name in (
        "admin/departments.html",
        "admin/courses.html",
        "admin/semesters.html",
        "admin/classes.html",
    ):
        source = (template_root / name).read_text()
        assert 'type="submit"' not in source, name
    assert "<button" not in (template_root / "components/live_list.html").read_text()

    setup = base_class_setup()
    offering = add_class(
        setup["course"].id,
        setup["professor"]["profile_id"],
        setup["semester"].id,
        "01",
    )
    login_admin(client)
    for path in (
        "/admin/departments",
        "/admin/courses",
        "/admin/semesters",
        "/admin/classes",
        f"/admin/classes/{offering.id}",
    ):
        html = client.get(path).get_data(as_text=True)
        assert "data-live-form" in html, path
        assert "data-live-results" in html, path
        assert "type=\"submit\"" not in filter_form_html(html), path
        partial = client.get(f"{path}?partial=1").get_data(as_text=True)
        assert "<html" not in partial, path
        assert "data-live-fragment" in partial, path