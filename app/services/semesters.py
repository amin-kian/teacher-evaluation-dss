import datetime as dt
from datetime import date

import jdatetime
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Semesters
from app.services.errors import ServiceError
from app.services.validation import validate_label
from app.utils.search import build_search_filters, make_search_key, normalize_text


JALALI_MONTHS = [
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
]
JALALI_YEARS = list(range(1395, 1421))
JALALI_DAYS = list(range(1, 32))
INVALID_DATE = "تاریخ واردشده معتبر نیست."
END_BEFORE_START = "تاریخ پایان باید بعد از تاریخ شروع باشد."
TITLE_REQUIRED = "عنوان نیم‌سال نمی‌تواند خالی باشد."
DUPLICATE_TITLE = "این عنوان نیم‌سال قبلاً ثبت شده است."


def _clean_title(title):
    try:
        return validate_label(title, max_length=100, error=TITLE_REQUIRED)
    except ValueError as error:
        raise ServiceError(str(error), field="title") from error


def parse_jalali_date(year, month, day):
    """Convert a Jalali year/month/day (month can be a Persian name) to Gregorian."""
    year_text = normalize_text(year)
    month_text = normalize_text(month)
    day_text = normalize_text(day)
    month_names = {name: index + 1 for index, name in enumerate(JALALI_MONTHS)}
    if month_text in month_names:
        month_number = month_names[month_text]
    elif month_text.isdigit():
        month_number = int(month_text)
    else:
        raise ValueError(INVALID_DATE)
    if not year_text.isdigit() or not day_text.isdigit():
        raise ValueError(INVALID_DATE)
    try:
        converted = jdatetime.date(int(year_text), month_number, int(day_text))
    except (TypeError, ValueError) as error:
        raise ValueError(INVALID_DATE) from error
    return converted.togregorian()


def split_jalali_date(value):
    """Accept a single YYYY/MM/DD or YYYY-MM-DD value as a fallback."""
    text = normalize_text(value)
    parts = [part for part in text.replace("-", "/").split("/") if part]
    if len(parts) != 3:
        raise ValueError(INVALID_DATE)
    return tuple(parts)


def to_jalali_parts(value):
    if value is None:
        return ("", "", "")
    converted = jdatetime.date.fromgregorian(date=value)
    return (converted.year, converted.month, converted.day)


def _check_duplicate_title(title, *, exclude_id=None):
    query = db.session.query(Semesters.id).filter(
        func.lower(Semesters.title) == title.lower()
    )
    if exclude_id is not None:
        query = query.filter(Semesters.id != exclude_id)
    if query.first():
        raise ServiceError(DUPLICATE_TITLE, field="title")


def _validate_dates(start_date, end_date):
    if not isinstance(start_date, dt.date) or not isinstance(end_date, dt.date):
        raise ServiceError(INVALID_DATE, field="start_date")
    if end_date <= start_date:
        raise ServiceError(END_BEFORE_START, field="end_date")


def _deactivate_other_semesters(exclude_id=None):
    query = db.session.query(Semesters).filter(Semesters.is_active.is_(True))
    if exclude_id is not None:
        query = query.filter(Semesters.id != exclude_id)
    query.update({Semesters.is_active: False}, synchronize_session="fetch")


def create_semester(*, title, start_date, end_date, is_active=False):
    clean_title = _clean_title(title)
    _validate_dates(start_date, end_date)
    _check_duplicate_title(clean_title)
    if is_active:
        _deactivate_other_semesters()
    semester = Semesters(
        title=clean_title,
        start_date=start_date,
        end_date=end_date,
        is_active=bool(is_active),
        search_key=make_search_key(clean_title),
    )
    try:
        db.session.add(semester)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate_title(clean_title)
        raise ServiceError(DUPLICATE_TITLE, field="title") from error
    return semester


def create_semester_from_jalali(
    *,
    title,
    start_year,
    start_month,
    start_day,
    end_year,
    end_month,
    end_day,
    is_active=False,
):
    try:
        start_date = parse_jalali_date(start_year, start_month, start_day)
    except ValueError as error:
        raise ServiceError(str(error), field="start_date") from error
    try:
        end_date = parse_jalali_date(end_year, end_month, end_day)
    except ValueError as error:
        raise ServiceError(str(error), field="end_date") from error
    return create_semester(
        title=title, start_date=start_date, end_date=end_date, is_active=is_active
    )


def update_semester(semester, *, title=None, start_date=None, end_date=None, is_active=None):
    clean_title = _clean_title(semester.title if title is None else title)
    new_start = semester.start_date if start_date is None else start_date
    new_end = semester.end_date if end_date is None else end_date
    _validate_dates(new_start, new_end)
    _check_duplicate_title(clean_title, exclude_id=semester.id)
    if is_active is True:
        _deactivate_other_semesters(exclude_id=semester.id)
        semester.is_active = True
    elif is_active is False:
        semester.is_active = False
    semester.title = clean_title
    semester.start_date = new_start
    semester.end_date = new_end
    semester.search_key = make_search_key(clean_title)
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate_title(clean_title, exclude_id=semester.id)
        raise ServiceError(DUPLICATE_TITLE, field="title") from error
    return semester


def update_semester_from_jalali(
    semester,
    *,
    title=None,
    start_year,
    start_month,
    start_day,
    end_year,
    end_month,
    end_day,
    is_active=None,
):
    try:
        start_date = parse_jalali_date(start_year, start_month, start_day)
    except ValueError as error:
        raise ServiceError(str(error), field="start_date") from error
    try:
        end_date = parse_jalali_date(end_year, end_month, end_day)
    except ValueError as error:
        raise ServiceError(str(error), field="end_date") from error
    return update_semester(
        semester,
        title=title,
        start_date=start_date,
        end_date=end_date,
        is_active=is_active,
    )


def set_semester_active(semester, active):
    if active:
        _deactivate_other_semesters(exclude_id=semester.id)
    semester.is_active = bool(active)
    db.session.commit()
    return semester


def toggle_semester(semester):
    return set_semester_active(semester, not semester.is_active)


def list_semesters(*, query="", status="", page=1, per_page=15):
    base = db.session.query(Semesters)
    filters = build_search_filters(query, Semesters.search_key)
    if filters:
        base = base.filter(*filters)
    status = (status or "").upper()
    if status == "ACTIVE":
        base = base.filter(Semesters.is_active.is_(True))
    elif status == "INACTIVE":
        base = base.filter(Semesters.is_active.is_(False))
    total = base.count()
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        base.order_by(Semesters.start_date.desc(), Semesters.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return rows, total


def active_semester():
    return (
        db.session.query(Semesters)
        .filter(Semesters.is_active.is_(True))
        .order_by(Semesters.start_date.desc(), Semesters.id.desc())
        .first()
    )


def all_semesters():
    return (
        db.session.query(Semesters)
        .order_by(Semesters.start_date.desc(), Semesters.id.desc())
        .all()
    )


def semester_choices_for_class(*, include_id=None):
    query = db.session.query(Semesters)
    if include_id is not None:
        query = query.filter(or_(Semesters.is_active.is_(True), Semesters.id == include_id))
    else:
        query = query.filter(Semesters.is_active.is_(True))
    rows = query.order_by(Semesters.start_date.desc(), Semesters.id.desc()).all()
    if include_id is None and not rows:
        rows = all_semesters()
    return rows