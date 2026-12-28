from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    ClassOfferings,
    Courses,
    Departments,
    Enrollments,
    Professors,
    Semesters,
    Users,
)
from app.services.errors import ServiceError
from app.services.validation import validate_class_code
from app.utils.search import build_search_filters


DUPLICATE_CLASS = "این کلاس با این درس، نیم‌سال و کد گروه قبلاً ثبت شده است."


def _active_student_count_expression():
    return (
        select(func.count(Enrollments.id))
        .where(
            Enrollments.class_offering_id == ClassOfferings.id,
            Enrollments.status == "ACTIVE",
        )
        .correlate(ClassOfferings)
        .scalar_subquery()
    )


def active_student_count(class_offering_id):
    count = (
        db.session.query(func.count(Enrollments.id))
        .filter(
            Enrollments.class_offering_id == class_offering_id,
            Enrollments.status == "ACTIVE",
        )
        .scalar()
    )
    return count or 0


def _clean_code(code):
    try:
        return validate_class_code(code)
    except ValueError as error:
        raise ServiceError(str(error), field="class_code") from error


def _resolve_course(course_id, *, current_id=None):
    try:
        value = int(course_id)
    except (TypeError, ValueError) as error:
        raise ServiceError("درس انتخاب‌شده معتبر نیست.", field="course_id") from error
    course = db.session.get(Courses, value)
    if course is None:
        raise ServiceError("درس انتخاب‌شده معتبر نیست.", field="course_id")
    if not course.is_active and course.id != current_id:
        raise ServiceError(
            "درس انتخاب‌شده غیرفعال است و برای کلاس جدید قابل انتخاب نیست.",
            field="course_id",
        )
    return course


def _resolve_professor(professor_id, *, current_id=None):
    try:
        value = int(professor_id)
    except (TypeError, ValueError) as error:
        raise ServiceError("استاد انتخاب‌شده معتبر نیست.", field="professor_id") from error
    professor = db.session.get(Professors, value)
    if professor is None:
        raise ServiceError("استاد انتخاب‌شده معتبر نیست.", field="professor_id")
    user = db.session.get(Users, professor.user_id)
    if professor.id != current_id and (user is None or user.status != "ACTIVE"):
        raise ServiceError(
            "استاد انتخاب‌شده فعال نیست و برای کلاس جدید قابل انتخاب نیست.",
            field="professor_id",
        )
    return professor


def _resolve_semester(semester_id):
    try:
        value = int(semester_id)
    except (TypeError, ValueError) as error:
        raise ServiceError("نیم‌سال انتخاب‌شده معتبر نیست.", field="semester_id") from error
    semester = db.session.get(Semesters, value)
    if semester is None:
        raise ServiceError("نیم‌سال انتخاب‌شده معتبر نیست.", field="semester_id")
    return semester


def _check_duplicate(course_id, semester_id, class_code, *, exclude_id=None):
    query = db.session.query(ClassOfferings.id).filter(
        ClassOfferings.course_id == course_id,
        ClassOfferings.semester_id == semester_id,
        ClassOfferings.class_code == class_code,
    )
    if exclude_id is not None:
        query = query.filter(ClassOfferings.id != exclude_id)
    if query.first():
        raise ServiceError(DUPLICATE_CLASS, field="class_code")


def create_class(*, course_id, professor_id, semester_id, class_code):
    clean_code = _clean_code(class_code)
    course = _resolve_course(course_id)
    professor = _resolve_professor(professor_id)
    semester = _resolve_semester(semester_id)
    _check_duplicate(course.id, semester.id, clean_code)
    offering = ClassOfferings(
        course_id=course.id,
        professor_id=professor.id,
        semester_id=semester.id,
        class_code=clean_code,
        is_active=True,
    )
    try:
        db.session.add(offering)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate(course.id, semester.id, clean_code)
        raise ServiceError(DUPLICATE_CLASS, field="class_code") from error
    return offering


def update_class(offering, *, course_id=None, professor_id=None, semester_id=None, class_code=None):
    clean_code = _clean_code(offering.class_code if class_code is None else class_code)
    course = _resolve_course(
        offering.course_id if course_id in (None, "") else course_id,
        current_id=offering.course_id,
    )
    professor = _resolve_professor(
        offering.professor_id if professor_id in (None, "") else professor_id,
        current_id=offering.professor_id,
    )
    semester = _resolve_semester(
        offering.semester_id if semester_id in (None, "") else semester_id
    )
    _check_duplicate(course.id, semester.id, clean_code, exclude_id=offering.id)
    offering.course_id = course.id
    offering.professor_id = professor.id
    offering.semester_id = semester.id
    offering.class_code = clean_code
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate(course.id, semester.id, clean_code, exclude_id=offering.id)
        raise ServiceError(DUPLICATE_CLASS, field="class_code") from error
    return offering


def toggle_class(offering):
    offering.is_active = not offering.is_active
    db.session.commit()
    return offering


def _class_conditions(*, query="", semester_id=None, department_id=None, status=""):
    conditions = build_search_filters(
        query,
        Courses.search_key,
        Professors.search_key,
        func.lower(ClassOfferings.class_code),
    )
    if semester_id is not None:
        conditions.append(ClassOfferings.semester_id == semester_id)
    if department_id is not None:
        conditions.append(Courses.department_id == department_id)
    status = (status or "").upper()
    if status == "ACTIVE":
        conditions.append(ClassOfferings.is_active.is_(True))
    elif status == "INACTIVE":
        conditions.append(ClassOfferings.is_active.is_(False))
    return conditions


def list_classes(
    *,
    query="",
    semester_id=None,
    department_id=None,
    status="",
    page=1,
    per_page=15,
):
    conditions = _class_conditions(
        query=query,
        semester_id=semester_id,
        department_id=department_id,
        status=status,
    )
    total_query = (
        db.session.query(func.count(ClassOfferings.id))
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .filter(*conditions)
    )
    total = total_query.scalar() or 0
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        db.session.query(
            ClassOfferings,
            Courses,
            Departments,
            Professors,
            Semesters,
            Users.status.label("professor_status"),
            _active_student_count_expression().label("student_count"),
        )
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Departments, Courses.department_id == Departments.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .join(Users, Professors.user_id == Users.id)
        .filter(*conditions)
        .order_by(
            Semesters.start_date.desc(),
            Courses.name.asc(),
            ClassOfferings.class_code.asc(),
            ClassOfferings.id.asc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return rows, total


def get_class_summary(class_offering_id):
    return (
        db.session.query(
            ClassOfferings,
            Courses,
            Departments,
            Professors,
            Semesters,
            Users.status.label("professor_status"),
            _active_student_count_expression().label("student_count"),
        )
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Departments, Courses.department_id == Departments.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .join(Users, Professors.user_id == Users.id)
        .filter(ClassOfferings.id == class_offering_id)
        .first()
    )


def course_choices_for_class(*, include_id=None):
    from app.services.courses import course_choices

    return course_choices(include_id=include_id)


def professor_choices_for_class(*, include_id=None):
    query = db.session.query(Professors, Users).join(
        Users, Professors.user_id == Users.id
    )
    if include_id is None:
        query = query.filter(Users.status == "ACTIVE")
    else:
        query = query.filter(
            or_(Users.status == "ACTIVE", Professors.id == include_id)
        )
    return query.order_by(
        Professors.last_name.asc(),
        Professors.first_name.asc(),
        Professors.personnel_code.asc(),
    ).all()


def list_filter_semesters():
    from app.services.semesters import all_semesters

    return all_semesters()


def list_filter_departments():
    from app.services.departments import all_departments

    return all_departments()