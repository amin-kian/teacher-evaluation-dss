from datetime import UTC, datetime

from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models import Professors, Students, Users
from app.utils.search import build_search_filters, normalize_search, search_tokens
from app.services.validation import validate_code, validate_name, validate_password


class UserServiceError(ValueError):
    """Expected validation or user-management error."""

    def __init__(self, message, *, field=None):
        super().__init__(message)
        self.field = field


class DuplicateUserCode(UserServiceError):
    """A credential code is already associated with an account."""


def _profile_query(role):
    return Students if role == "STUDENT" else Professors


def _make_search_key(first_name, last_name, code):
    return normalize_search(f"{first_name} {last_name} {code}")


def _validate_profile_name(value, field):
    try:
        return validate_name(value)
    except ValueError as error:
        raise UserServiceError(str(error), field=field) from error


def create_user(*, role, code, password, first_name, last_name, status="ACTIVE"):
    if role not in {"STUDENT", "PROFESSOR"}:
        raise UserServiceError("نقش انتخاب‌شده معتبر نیست.")
    try:
        code = validate_code(code)
        password = validate_password(password)
    except ValueError as error:
        raise UserServiceError(str(error)) from error
    first_name = _validate_profile_name(first_name, "first_name")
    last_name = _validate_profile_name(last_name, "last_name")
    if status not in {"ACTIVE", "PENDING"}:
        raise UserServiceError("وضعیت کاربر معتبر نیست.")

    profile_model = _profile_query(role)
    identity_field = "student_number" if role == "STUDENT" else "personnel_code"
    try:
        if db.session.query(Users.id).filter(func.lower(Users.username) == code.lower()).first():
            raise DuplicateUserCode("duplicate")

        user = Users(
            username=code,
            password_hash=generate_password_hash(password),
            role=role,
            status=status,
            registered_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db.session.add(user)
        db.session.flush()
        profile = profile_model(
            user_id=user.id,
            **{identity_field: code},
            first_name=first_name,
            last_name=last_name,
            search_key=_make_search_key(first_name, last_name, code),
        )
        db.session.add(profile)
        db.session.flush()
        db.session.commit()
        return user
    except DuplicateUserCode:
        db.session.rollback()
        raise
    except IntegrityError as error:
        db.session.rollback()
        raise DuplicateUserCode("duplicate") from error
    except Exception:
        db.session.rollback()
        raise


def update_user(user, *, first_name=None, last_name=None, code=None, status=None):
    if user.role == "ADMIN":
        raise UserServiceError("امکان ویرایش حساب مدیر وجود ندارد.")
    profile_model = _profile_query(user.role)
    identity_field = "student_number" if user.role == "STUDENT" else "personnel_code"
    profile = db.session.query(profile_model).filter_by(user_id=user.id).one()
    new_first = _validate_profile_name(first_name, "first_name") if first_name is not None else profile.first_name
    new_last = _validate_profile_name(last_name, "last_name") if last_name is not None else profile.last_name
    new_code = validate_code(code) if code is not None else getattr(profile, identity_field)
    if status is not None and status not in {"PENDING", "ACTIVE", "REJECTED", "DISABLED"}:
        raise UserServiceError("وضعیت کاربر معتبر نیست.")
    if code is not None:
        duplicate = db.session.query(Users.id).filter(
            func.lower(Users.username) == new_code.lower(), Users.id != user.id
        ).first()
        if duplicate:
            raise DuplicateUserCode("duplicate")
    try:
        profile.first_name = new_first
        profile.last_name = new_last
        setattr(profile, identity_field, new_code)
        user.username = new_code
        profile.search_key = _make_search_key(new_first, new_last, new_code)
        if status is not None:
            user.status = status
        db.session.flush()
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        raise DuplicateUserCode("duplicate") from error
    return user


def reset_password(user, password):
    try:
        user.password_hash = generate_password_hash(validate_password(password))
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        raise UserServiceError(str(error)) from error
    return user


def set_status(user, status, *, acting_user_id):
    if user.id == acting_user_id and status != user.status:
        raise UserServiceError("نمی‌توانید وضعیت حساب خودتان را تغییر دهید.")
    return update_user(user, status=status)


def approve_user(user, approved=True):
    if user.role not in {"STUDENT", "PROFESSOR"}:
        raise UserServiceError("حساب مدیر قابل تغییر نیست.")
    user.status = "ACTIVE" if approved else "REJECTED"
    db.session.commit()
    return user


def list_users(*, query="", role=None, status=None, page=1, per_page=15):
    token_list = search_tokens(query)
    rows = []
    base_query = db.session.query(Users)
    if role in {"ADMIN", "PROFESSOR", "STUDENT"}:
        base_query = base_query.filter(Users.role == role)
    if status in {"PENDING", "ACTIVE", "REJECTED", "DISABLED"}:
        base_query = base_query.filter(Users.status == status)

    profiles = {
        "STUDENT": Students,
        "PROFESSOR": Professors,
    }
    if token_list:
        conditions = []
        for token in token_list:
            role_matches = []
            for profile_model in profiles.values():
                role_matches.append(
                    exists(
                        select(profile_model.id).where(
                            profile_model.user_id == Users.id,
                            profile_model.search_key.contains(token, autoescape=True),
                        )
                    )
                )
            role_matches.append(
                (Users.role == "ADMIN") & func.lower(Users.username).contains(token, autoescape=True)
            )
            conditions.append(or_(*role_matches))
        base_query = base_query.filter(*conditions)

    total = base_query.count()
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    selected = (
        base_query.order_by(Users.registered_at.desc(), Users.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    for user in selected:
        profile = None
        if user.role in profiles:
            profile = db.session.query(profiles[user.role]).filter_by(user_id=user.id).first()
        rows.append((user, profile))
    return rows, total


def pending_count():
    return db.session.query(Users.id).filter_by(status="PENDING").count()


def search_active_professors(query="", *, limit=20):
    base = (
        db.session.query(Professors, Users)
        .join(Users, Professors.user_id == Users.id)
        .filter(Users.role == "PROFESSOR", Users.status == "ACTIVE")
    )
    filters = build_search_filters(query, Professors.search_key)
    if filters:
        base = base.filter(*filters)
    return (
        base.order_by(
            Professors.last_name.asc(),
            Professors.first_name.asc(),
            Professors.personnel_code.asc(),
        )
        .limit(limit)
        .all()
    )


def search_active_students(query="", *, limit=20):
    base = (
        db.session.query(Students, Users)
        .join(Users, Students.user_id == Users.id)
        .filter(Users.role == "STUDENT", Users.status == "ACTIVE")
    )
    filters = build_search_filters(query, Students.search_key)
    if filters:
        base = base.filter(*filters)
    return (
        base.order_by(
            Students.last_name.asc(),
            Students.first_name.asc(),
            Students.student_number.asc(),
        )
        .limit(limit)
        .all()
    )