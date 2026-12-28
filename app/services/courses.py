from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Courses, Departments
from app.services.errors import ServiceError
from app.services.validation import validate_academic_code, validate_label
from app.utils.search import build_search_filters, make_search_key


NAME_REQUIRED = "نام درس نمی‌تواند خالی باشد."
DUPLICATE_CODE = "این کد درس قبلاً ثبت شده است."


def _clean_name(name):
    try:
        return validate_label(name, max_length=200, error=NAME_REQUIRED)
    except ValueError as error:
        raise ServiceError(str(error), field="name") from error


def _clean_code(code):
    try:
        return validate_academic_code(code)
    except ValueError as error:
        raise ServiceError(str(error), field="course_code") from error


def _resolve_department(department_id, *, current_id=None):
    try:
        value = int(department_id)
    except (TypeError, ValueError) as error:
        raise ServiceError("گروه انتخاب‌شده معتبر نیست.", field="department_id") from error
    department = db.session.get(Departments, value)
    if department is None:
        raise ServiceError("گروه انتخاب‌شده معتبر نیست.", field="department_id")
    if not department.is_active and department.id != current_id:
        raise ServiceError(
            "گروه انتخاب‌شده غیرفعال است و برای درس جدید قابل انتخاب نیست.",
            field="department_id",
        )
    return department


def _check_duplicate_code(code, *, exclude_id=None):
    query = db.session.query(Courses.id).filter(Courses.course_code == code)
    if exclude_id is not None:
        query = query.filter(Courses.id != exclude_id)
    if query.first():
        raise ServiceError(DUPLICATE_CODE, field="course_code")


def create_course(*, department_id, name, course_code):
    clean_name = _clean_name(name)
    clean_code = _clean_code(course_code)
    department = _resolve_department(department_id)
    _check_duplicate_code(clean_code)
    course = Courses(
        department_id=department.id,
        name=clean_name,
        course_code=clean_code,
        is_active=True,
        search_key=make_search_key(clean_name, clean_code),
    )
    try:
        db.session.add(course)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate_code(clean_code)
        raise ServiceError(DUPLICATE_CODE, field="course_code") from error
    return course


def update_course(course, *, department_id=None, name=None, course_code=None):
    clean_name = _clean_name(course.name if name is None else name)
    clean_code = _clean_code(course.course_code if course_code is None else course_code)
    if department_id in (None, ""):
        department = db.session.get(Departments, course.department_id)
    else:
        department = _resolve_department(department_id, current_id=course.department_id)
    _check_duplicate_code(clean_code, exclude_id=course.id)
    course.department_id = department.id
    course.name = clean_name
    course.course_code = clean_code
    course.search_key = make_search_key(clean_name, clean_code)
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate_code(clean_code, exclude_id=course.id)
        raise ServiceError(DUPLICATE_CODE, field="course_code") from error
    return course


def toggle_course(course):
    course.is_active = not course.is_active
    db.session.commit()
    return course


def list_courses(*, query="", department_id=None, status="", page=1, per_page=15):
    base = db.session.query(Courses, Departments).join(
        Departments, Courses.department_id == Departments.id
    )
    filters = build_search_filters(query, Courses.search_key, Departments.search_key)
    if filters:
        base = base.filter(*filters)
    if department_id not in (None, ""):
        try:
            base = base.filter(Courses.department_id == int(department_id))
        except (TypeError, ValueError):
            pass
    status = (status or "").upper()
    if status == "ACTIVE":
        base = base.filter(Courses.is_active.is_(True))
    elif status == "INACTIVE":
        base = base.filter(Courses.is_active.is_(False))
    total = base.count()
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        base.order_by(Courses.name.asc(), Courses.id.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return rows, total


def course_choices(*, include_id=None):
    query = db.session.query(Courses)
    if include_id is None:
        query = query.filter(Courses.is_active.is_(True))
    else:
        query = query.filter(or_(Courses.is_active.is_(True), Courses.id == include_id))
    return query.order_by(Courses.name.asc(), Courses.id.asc()).all()


def search_active_courses(query="", *, limit=20):
    base = db.session.query(Courses).filter(Courses.is_active.is_(True))
    filters = build_search_filters(query, Courses.search_key)
    if filters:
        base = base.filter(*filters)
    return base.order_by(Courses.name.asc(), Courses.id.asc()).limit(limit).all()