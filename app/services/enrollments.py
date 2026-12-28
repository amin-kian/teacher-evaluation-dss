import re
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    ClassOfferings,
    Courses,
    Enrollments,
    Professors,
    Semesters,
    Students,
    Users,
)
from app.services.errors import ServiceError
from app.services.validation import validate_code
from app.utils.search import build_search_filters, normalize_text


ACTIVE = "ACTIVE"
DROPPED = "DROPPED"
DUPLICATE_ENROLLMENT = "این دانشجو قبلاً در این کلاس ثبت‌نام شده است"


def list_roster(class_offering_id, *, query="", status="", page=1, per_page=15):
    base = (
        db.session.query(Enrollments, Students)
        .join(Students, Enrollments.student_id == Students.id)
        .filter(Enrollments.class_offering_id == class_offering_id)
    )
    filters = build_search_filters(query, Students.search_key)
    if filters:
        base = base.filter(*filters)
    status = (status or "").upper()
    if status == ACTIVE:
        base = base.filter(Enrollments.status == ACTIVE)
    elif status == DROPPED:
        base = base.filter(Enrollments.status == DROPPED)
    total = base.count()
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        base.order_by(
            Students.last_name.asc(),
            Students.first_name.asc(),
            Students.student_number.asc(),
            Enrollments.id.asc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return rows, total


def _get_active_student(student_id):
    try:
        value = int(student_id)
    except (TypeError, ValueError) as error:
        raise ServiceError("دانشجو انتخاب‌شده معتبر نیست.", field="student_id") from error
    student = db.session.get(Students, value)
    if student is None:
        raise ServiceError("دانشجو انتخاب‌شده معتبر نیست.", field="student_id")
    user = db.session.get(Users, student.user_id)
    if user is None or user.status != ACTIVE:
        raise ServiceError(
            "این دانشجو فعال نیست و نمی‌تواند ثبت‌نام شود.", field="student_id"
        )
    return student


def add_student(*, class_offering_id, student_id):
    offering = db.session.get(ClassOfferings, class_offering_id)
    if offering is None:
        raise ServiceError("کلاس انتخاب‌شده معتبر نیست.")
    student = _get_active_student(student_id)
    enrollment = (
        db.session.query(Enrollments)
        .filter_by(student_id=student.id, class_offering_id=offering.id)
        .first()
    )
    outcome = "added"
    if enrollment is not None:
        if enrollment.status == ACTIVE:
            raise ServiceError(DUPLICATE_ENROLLMENT, field="student_id")
        enrollment.status = ACTIVE
        if enrollment.enrolled_at is None:
            enrollment.enrolled_at = datetime.utcnow()
        outcome = "reactivated"
    else:
        enrollment = Enrollments(
            student_id=student.id,
            class_offering_id=offering.id,
            status=ACTIVE,
            enrolled_at=datetime.utcnow(),
        )
        db.session.add(enrollment)
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        raise ServiceError(DUPLICATE_ENROLLMENT, field="student_id") from error
    except Exception:
        db.session.rollback()
        raise
    return enrollment, outcome


def parse_bulk_codes(raw_text):
    normalized = normalize_text(raw_text or "")
    return [token for token in re.split(r"[\s,;،]+", normalized) if token]


def bulk_add_students(*, class_offering_id, raw_text):
    offering = db.session.get(ClassOfferings, class_offering_id)
    if offering is None:
        raise ServiceError("کلاس انتخاب‌شده معتبر نیست.")
    tokens = parse_bulk_codes(raw_text)
    summary = {
        "added": 0,
        "already_enrolled": 0,
        "not_found": [],
        "inactive": [],
        "invalid": [],
    }
    valid_codes = []
    for token in tokens:
        try:
            valid_codes.append(validate_code(token))
        except ValueError:
            summary["invalid"].append(token)

    lookup = {}
    unique_codes = list(dict.fromkeys(valid_codes))
    if unique_codes:
        rows = (
            db.session.query(Students, Users)
            .join(Users, Students.user_id == Users.id)
            .filter(Students.student_number.in_(unique_codes))
            .all()
        )
        lookup = {student.student_number: (student, user) for student, user in rows}

    existing = {
        enrollment.student_id: enrollment
        for enrollment in db.session.query(Enrollments)
        .filter(Enrollments.class_offering_id == offering.id)
        .all()
    }
    try:
        for token in tokens:
            try:
                valid_code = validate_code(token)
            except ValueError:
                continue
            record = lookup.get(valid_code)
            if record is None:
                summary["not_found"].append(valid_code)
                continue
            student, user = record
            if user.status != ACTIVE:
                summary["inactive"].append(valid_code)
                continue
            enrollment = existing.get(student.id)
            if enrollment is not None:
                if enrollment.status == ACTIVE:
                    summary["already_enrolled"] += 1
                    continue
                enrollment.status = ACTIVE
                if enrollment.enrolled_at is None:
                    enrollment.enrolled_at = datetime.utcnow()
                summary["added"] += 1
                continue
            new_enrollment = Enrollments(
                student_id=student.id,
                class_offering_id=offering.id,
                status=ACTIVE,
                enrolled_at=datetime.utcnow(),
            )
            db.session.add(new_enrollment)
            existing[student.id] = new_enrollment
            summary["added"] += 1
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        raise ServiceError("خطا در ثبت‌نام گروهی؛ هیچ تغییری ذخیره نشد.") from error
    except Exception:
        db.session.rollback()
        raise
    return summary


def format_bulk_summary(summary):
    def codes(values):
        return "، ".join(values) if values else "ندارد"

    return (
        "نتیجهٔ افزودن گروهی — "
        f"افزوده شد: {summary['added']}، "
        f"قبلاً ثبت‌نام شده: {summary['already_enrolled']}، "
        f"یافت نشد: {codes(summary['not_found'])}، "
        f"دانشجوی غیرفعال: {codes(summary['inactive'])}، "
        f"قالب نامعتبر: {codes(summary['invalid'])}"
    )


def set_enrollment_status(enrollment, status):
    if status not in {ACTIVE, DROPPED}:
        raise ServiceError("وضعیت ثبت‌نام معتبر نیست.")
    enrollment.status = status
    db.session.commit()
    return enrollment


def drop_enrollment(enrollment):
    return set_enrollment_status(enrollment, DROPPED)


def restore_enrollment(enrollment):
    return set_enrollment_status(enrollment, ACTIVE)


def _group_by_semester(rows):
    groups = {}
    for row in rows:
        semester = row["semester"]
        groups.setdefault(semester.id, {"semester": semester, "classes": []})["classes"].append(row)
    return sorted(
        groups.values(),
        key=lambda group: (
            0 if group["semester"].is_active else 1,
            -group["semester"].start_date.toordinal(),
            group["semester"].id,
        ),
    )


def student_classes(student_id):
    rows = (
        db.session.query(ClassOfferings, Courses, Professors, Semesters)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .join(Enrollments, Enrollments.class_offering_id == ClassOfferings.id)
        .filter(
            Enrollments.student_id == student_id,
            Enrollments.status == ACTIVE,
        )
        .all()
    )
    grouped = [
        {
            "offering": offering,
            "course": course,
            "professor": professor,
            "semester": semester,
        }
        for offering, course, professor, semester in rows
    ]
    grouped.sort(
        key=lambda row: (
            row["course"].name,
            row["course"].course_code,
            row["offering"].class_code,
        )
    )
    return _group_by_semester(grouped)


def professor_classes(professor_id):
    rows = (
        db.session.query(ClassOfferings, Courses, Professors, Semesters)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .filter(ClassOfferings.professor_id == professor_id)
        .all()
    )
    ids = [offering.id for offering, *_ in rows]
    counts = {}
    if ids:
        counts = dict(
            db.session.query(Enrollments.class_offering_id, func.count(Enrollments.id))
            .filter(
                Enrollments.class_offering_id.in_(ids),
                Enrollments.status == ACTIVE,
            )
            .group_by(Enrollments.class_offering_id)
            .all()
        )
    grouped = [
        {
            "offering": offering,
            "course": course,
            "professor": professor,
            "semester": semester,
            "student_count": counts.get(offering.id, 0),
        }
        for offering, course, professor, semester in rows
    ]
    grouped.sort(
        key=lambda row: (
            row["course"].name,
            row["course"].course_code,
            row["offering"].class_code,
        )
    )
    return _group_by_semester(grouped)