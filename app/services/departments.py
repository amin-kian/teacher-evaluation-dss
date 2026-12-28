from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Courses, Departments
from app.services.errors import ServiceError
from app.services.validation import validate_academic_code, validate_label
from app.utils.search import build_search_filters, make_search_key


NAME_REQUIRED = "نام گروه نمی‌تواند خالی باشد."
DUPLICATE_NAME = "این نام گروه قبلاً ثبت شده است."
DUPLICATE_CODE = "این کد گروه قبلاً ثبت شده است."


def _clean_name(name):
    try:
        return validate_label(name, max_length=150, error=NAME_REQUIRED)
    except ValueError as error:
        raise ServiceError(str(error), field="name") from error


def _clean_code(code):
    try:
        return validate_academic_code(code)
    except ValueError as error:
        raise ServiceError(str(error), field="code") from error


def _check_duplicates(name, code, *, exclude_id=None):
    name_query = db.session.query(Departments.id).filter(
        func.lower(Departments.name) == name.lower()
    )
    code_query = db.session.query(Departments.id).filter(Departments.code == code)
    if exclude_id is not None:
        name_query = name_query.filter(Departments.id != exclude_id)
        code_query = code_query.filter(Departments.id != exclude_id)
    if name_query.first():
        raise ServiceError(DUPLICATE_NAME, field="name")
    if code_query.first():
        raise ServiceError(DUPLICATE_CODE, field="code")


def _duplicate_from_integrity(name, code, *, exclude_id=None):
    try:
        _check_duplicates(name, code, exclude_id=exclude_id)
    except ServiceError:
        raise
    raise ServiceError(DUPLICATE_NAME, field="name")


def create_department(*, name, code):
    clean_name = _clean_name(name)
    clean_code = _clean_code(code)
    _check_duplicates(clean_name, clean_code)
    department = Departments(
        name=clean_name,
        code=clean_code,
        is_active=True,
        search_key=make_search_key(clean_name, clean_code),
    )
    try:
        db.session.add(department)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _duplicate_from_integrity(clean_name, clean_code)
        raise error
    return department


def update_department(department, *, name=None, code=None):
    clean_name = _clean_name(department.name if name is None else name)
    clean_code = _clean_code(department.code if code is None else code)
    _check_duplicates(clean_name, clean_code, exclude_id=department.id)
    department.name = clean_name
    department.code = clean_code
    department.search_key = make_search_key(clean_name, clean_code)
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _duplicate_from_integrity(clean_name, clean_code, exclude_id=department.id)
        raise error
    return department


def toggle_department(department):
    department.is_active = not department.is_active
    db.session.commit()
    return department


def list_departments(*, query="", status="", page=1, per_page=15):
    base = db.session.query(Departments)
    filters = build_search_filters(query, Departments.search_key)
    if filters:
        base = base.filter(*filters)
    status = (status or "").upper()
    if status == "ACTIVE":
        base = base.filter(Departments.is_active.is_(True))
    elif status == "INACTIVE":
        base = base.filter(Departments.is_active.is_(False))
    total = base.count()
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    departments = (
        base.order_by(Departments.name.asc(), Departments.id.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    ids = [department.id for department in departments]
    counts = {}
    if ids:
        counts = dict(
            db.session.query(Courses.department_id, func.count(Courses.id))
            .filter(Courses.department_id.in_(ids))
            .group_by(Courses.department_id)
            .all()
        )
    return [(department, counts.get(department.id, 0)) for department in departments], total


def department_choices(*, include_id=None):
    query = db.session.query(Departments)
    if include_id is None:
        query = query.filter(Departments.is_active.is_(True))
    else:
        query = query.filter(
            or_(Departments.is_active.is_(True), Departments.id == include_id)
        )
    return query.order_by(Departments.name.asc(), Departments.id.asc()).all()


def all_departments():
    return (
        db.session.query(Departments)
        .order_by(Departments.name.asc(), Departments.id.asc())
        .all()
    )