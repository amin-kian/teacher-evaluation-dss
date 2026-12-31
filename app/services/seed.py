from datetime import datetime, timedelta

from sqlalchemy import func

from app.extensions import db
from app.models import (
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
from app.services.courses import create_course
from app.services.departments import create_department
from app.services.classes import create_class
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services.errors import ServiceError
from app.services.semesters import create_semester_from_jalali, set_semester_active
from app.services.users import DuplicateUserCode, create_user
from app.utils.search import normalize_label
from app.utils.times import to_tehran, utc_now
from app.utils.times import utc_now_naive


DEMO_PASSWORD = "Demo@1234"
DEMO_SEMESTER_TITLE = "نیم‌سال اول ۱۴۰۵-۱۴۰۶"

DEMO_PROFESSORS = [
    ("9001", "علی", "رضایی"),
    ("9002", "مریم", "کریمی"),
    ("9003", "حسین", "محمدی"),
]

# Accounts in the non-active statuses, so every user badge («در انتظار تایید»,
# «ردشده», «غیرفعال») and the approvals list have a row to render.
DEMO_INACTIVE_USERS = [
    ("40011", "STUDENT", "سعید", "نوری", "PENDING"),
    ("40012", "STUDENT", "مریم", "قاسمی", "REJECTED"),
    ("9004", "PROFESSOR", "کاوه", "سلطانی", "DISABLED"),
]

DEMO_STUDENTS = [
    ("40001", "زهرا", "احمدی"),
    ("40002", "محمد", "حسینی"),
    ("40003", "فاطمه", "محمدی"),
    ("40004", "امیر", "کاظمی"),
    ("40005", "سارا", "موسوی"),
    ("40006", "رضا", "جعفری"),
    ("40007", "نرگس", "صادقی"),
    ("40008", "مهدی", "رحیمی"),
    ("40009", "الهام", "شریفی"),
    ("40010", "پویا", "اکبری"),
]

DEMO_DEPARTMENTS = [
    ("کامپیوتر", "COMP"),
    ("ریاضی", "MATH"),
]

# One inactive department, course and class: the «غیرفعال» badge is part of the
# list vocabulary, so the demo data shows it next to the active rows.
DEMO_INACTIVE_DEPARTMENT = ("فیزیک", "PHYS")
DEMO_INACTIVE_COURSE = ("فیزیک عمومی ۱", "PHYS101")
DEMO_INACTIVE_CLASS = ("PHYS101", "9003", "01")

DEMO_COURSES = [
    ("مبانی برنامه‌نویسی", "COMP101", "COMP"),
    ("ساختمان داده‌ها", "COMP201", "COMP"),
    ("ریاضی عمومی ۱", "MATH101", "MATH"),
    ("آمار و احتمال", "MATH201", "MATH"),
]

DEMO_CLASSES = [
    ("COMP101", "9001", "01"),
    ("COMP201", "9002", "01"),
    ("MATH101", "9001", "01"),
    ("MATH201", "9003", "01"),
    ("COMP101", "9003", "02"),
]

DEMO_ENROLLMENT_INDEXES = [
    range(0, 8),
    range(0, 7),
    range(1, 8),
    range(0, 5),
    range(2, 10),
]

DEMO_QUESTION_SET_TITLE = "پرسش‌نامه ارزشیابی استاد"
DEMO_QUESTION_SET_VERSION = "نسخه ۱"
DEMO_QUESTION_SET_DESCRIPTION = "پرسش‌نامه استاندارد ارزشیابی اساتید با مقیاس چهارگزینه‌ای"

DEMO_QUESTIONS = (
    "تسلط استاد بر محتوای درس چگونه است؟",
    "شیوه تدریس و انتقال مطالب درس چگونه است؟",
    "برخورد و رفتار استاد با دانشجویان چگونه است؟",
    "تناسب سؤال‌ها و بارم ارزشیابی با محتوای درس چگونه است؟",
    "نظم و پایبندی استاد به زمان‌بندی کلاس چگونه است؟",
)

# One score pattern per anonymous submission; scores pick the matching option.
DEMO_SUBMISSION_SCORES = (
    (4, 3, 4, 3, 4),
    (3, 4, 3, 4, 3),
    (4, 4, 3, 3, 4),
    (3, 3, 3, 4, 4),
)


def _ensure_user(*, role, code, first_name, last_name):
    existing = db.session.query(Users).filter_by(username=code).first()
    if existing is not None:
        if existing.status != "ACTIVE":
            existing.status = "ACTIVE"
            db.session.commit()
        return existing
    try:
        return create_user(
            role=role,
            code=code,
            password=DEMO_PASSWORD,
            first_name=first_name,
            last_name=last_name,
            status="ACTIVE",
        )
    except DuplicateUserCode:
        return db.session.query(Users).filter_by(username=code).one()


def _ensure_department(name, code):
    existing = db.session.query(Departments).filter_by(code=code).first()
    if existing is not None:
        return existing
    normalized = normalize_label(name)
    existing = (
        db.session.query(Departments)
        .filter(func.lower(Departments.name) == normalized.lower())
        .first()
    )
    if existing is not None:
        return existing
    return create_department(name=name, code=code)


def _ensure_course(name, code, department):
    existing = db.session.query(Courses).filter_by(course_code=code).first()
    if existing is not None:
        return existing
    return create_course(department_id=department.id, name=name, course_code=code)


def _ensure_semester():
    normalized = normalize_label(DEMO_SEMESTER_TITLE)
    existing = (
        db.session.query(Semesters)
        .filter(func.lower(Semesters.title) == normalized.lower())
        .first()
    )
    if existing is not None:
        if not existing.is_active:
            set_semester_active(existing, True)
        return existing
    return create_semester_from_jalali(
        title=DEMO_SEMESTER_TITLE,
        start_year=1405,
        start_month=7,
        start_day=1,
        end_year=1405,
        end_month=11,
        end_day=10,
        is_active=True,
    )


def _ensure_class(course, professor, semester, class_code):
    existing = (
        db.session.query(ClassOfferings)
        .filter_by(
            course_id=course.id,
            semester_id=semester.id,
            class_code=class_code,
        )
        .first()
    )
    if existing is not None:
        return existing
    try:
        return create_class(
            course_id=course.id,
            professor_id=professor.id,
            semester_id=semester.id,
            class_code=class_code,
        )
    except ServiceError as error:
        if "قبلاً ثبت شده" in str(error):
            return db.session.query(ClassOfferings).filter_by(
                course_id=course.id,
                semester_id=semester.id,
                class_code=class_code,
            ).one()
        raise


def _ensure_question_set():
    """Published demo question set with the fixed four-option questions."""
    question_set = (
        db.session.query(QuestionSets)
        .filter_by(
            title=DEMO_QUESTION_SET_TITLE, version=DEMO_QUESTION_SET_VERSION
        )
        .first()
    )
    if question_set is None:
        question_set = question_set_service.create_question_set(
            title=DEMO_QUESTION_SET_TITLE,
            version=DEMO_QUESTION_SET_VERSION,
            description=DEMO_QUESTION_SET_DESCRIPTION,
        )
    existing_questions = (
        db.session.query(Questions.id)
        .filter(Questions.question_set_id == question_set.id)
        .count()
    )
    if (
        existing_questions == 0
        and question_set.status == question_set_service.DRAFT
    ):
        for text in DEMO_QUESTIONS:
            question_set_service.add_question(question_set, text=text)
    if question_set.status == question_set_service.DRAFT:
        question_set_service.publish_question_set(question_set)
    return question_set


def _ensure_demo_submissions(evaluation, question_set):
    """Anonymous demo sheets, plus participation rows for the demo students.

    Participation rows exist so the demo students see both «پاسخ داده‌اید» and
    «پاسخ نداده‌اید» in their list, while the answer sheets are generated in a
    separate loop and store no student at all: no column ties one of these demo
    sheets to the student whose participation row marks the evaluation answered.
    """
    target = len(DEMO_SUBMISSION_SCORES)
    submitted = (
        db.session.query(func.count(EvaluationSubmissions.id))
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation.id)
        .scalar()
        or 0
    )
    if submitted >= target:
        return 0
    detail = question_set_service.question_set_detail(question_set.id)
    questions = [
        (question, options)
        for question, options in (detail[1] if detail else [])
        if question.is_active and options
    ]
    if not questions:
        return 0
    students = (
        db.session.query(Students)
        .join(Enrollments, Enrollments.student_id == Students.id)
        .filter(
            Enrollments.class_offering_id == evaluation.class_offering_id,
            Enrollments.status == "ACTIVE",
        )
        .order_by(Enrollments.id.asc())
        .limit(target)
        .all()
    )
    participating = {
        student_id
        for (student_id,) in db.session.query(EvaluationParticipation.student_id)
        .filter(EvaluationParticipation.class_evaluation_id == evaluation.id)
        .all()
    }
    for student in students:
        if len(participating) >= target:
            break
        if student.id in participating:
            continue
        db.session.add(
            EvaluationParticipation(
                student_id=student.id, class_evaluation_id=evaluation.id
            )
        )
        participating.add(student.id)
    added = 0
    for pattern in DEMO_SUBMISSION_SCORES[submitted:]:
        submission = EvaluationSubmissions(
            class_evaluation_id=evaluation.id,
            submitted_on=to_tehran(utc_now()).date(),
        )
        db.session.add(submission)
        db.session.flush()
        for index, (question, options) in enumerate(questions):
            score = pattern[index % len(pattern)]
            option = next(
                (item for item in options if item.score == score), options[0]
            )
            db.session.add(
                Answers(
                    submission_id=submission.id,
                    question_id=question.id,
                    answer_option_id=option.id,
                )
            )
        added += 1
    if added:
        db.session.commit()
    return added


def _ensure_demo_evaluation(offering, question_set):
    """One open evaluation with enough answers to show the results panel."""
    evaluation = (
        db.session.query(ClassEvaluations)
        .filter_by(class_offering_id=offering.id)
        .first()
    )
    moment = utc_now_naive()
    if evaluation is None:
        evaluation = evaluation_service.create_evaluation(
            class_offering_id=offering.id,
            question_set_id=question_set.id,
            opens_at=moment - timedelta(days=1),
            closes_at=moment + timedelta(days=7),
        )
    elif evaluation.closes_at <= moment:
        evaluation.closes_at = moment + timedelta(days=7)
        db.session.commit()
    if evaluation.status == evaluation_service.CLOSED:
        evaluation.status = evaluation_service.OPEN
        db.session.commit()
    _ensure_demo_submissions(evaluation, question_set)
    return evaluation


def _ensure_state_evaluation(offering, question_set, *, opens_in_days, closes_in_days, closed):
    """An evaluation whose derived state is `SCHEDULED` (window still ahead) or
    `CLOSED` (window over, status closed), so every state badge has a row.

    The stored status is only OPEN/CLOSED; `SCHEDULED` is derived from `opens_at`
    when read, which is why the scheduled row is stored as OPEN.
    """
    evaluation = (
        db.session.query(ClassEvaluations)
        .filter_by(class_offering_id=offering.id)
        .first()
    )
    moment = utc_now_naive()
    opens_at = moment + timedelta(days=opens_in_days)
    closes_at = moment + timedelta(days=closes_in_days)
    if evaluation is None:
        evaluation = evaluation_service.create_evaluation(
            class_offering_id=offering.id,
            question_set_id=question_set.id,
            opens_at=opens_at,
            closes_at=closes_at,
        )
    else:
        evaluation.opens_at = opens_at
        evaluation.closes_at = closes_at
    evaluation.status = evaluation_service.CLOSED if closed else evaluation_service.OPEN
    db.session.commit()
    return evaluation


def _ensure_inactive_user(role, code, first_name, last_name, status):
    """An account in a status other than ACTIVE, created once.

    `create_user` only knows ACTIVE and PENDING; a rejected or disabled account is
    the result of the administrator's later decision, so the status is set here
    exactly the way those actions set it.
    """
    existing = db.session.query(Users).filter_by(username=code).first()
    if existing is None:
        existing = create_user(
            role=role,
            code=code,
            password=DEMO_PASSWORD,
            first_name=first_name,
            last_name=last_name,
            status="PENDING",
        )
    if existing.status != status:
        existing.status = status
        db.session.commit()
    return existing


def _ensure_inactive_structure(professors, semester):
    """One inactive department, course and class so «غیرفعال» has a row too.

    They are created while still active — a new course needs an active
    department, a new class an active course — and deactivated right after, which
    is the order the administrator's own «غیرفعال‌کردن» action takes.
    """
    name, code = DEMO_INACTIVE_DEPARTMENT
    department = _ensure_department(name, code)
    course_name, course_code = DEMO_INACTIVE_COURSE
    course = _ensure_course(course_name, course_code, department)
    class_course_code, professor_code, class_code = DEMO_INACTIVE_CLASS
    class_course = db.session.query(Courses).filter_by(course_code=class_course_code).one()
    offering = _ensure_class(
        class_course, professors[professor_code], semester, class_code
    )
    changed = False
    for record in (offering, course, department):
        if record.is_active:
            record.is_active = False
            changed = True
    if changed:
        db.session.commit()
    return offering


def _ensure_dropped_enrollment(offering, student):
    """A dropped enrollment, so the roster shows «فعال» next to «حذف‌شده»."""
    enrollment = (
        db.session.query(Enrollments)
        .filter_by(student_id=student.id, class_offering_id=offering.id)
        .first()
    )
    if enrollment is None:
        db.session.add(
            Enrollments(
                student_id=student.id,
                class_offering_id=offering.id,
                status="DROPPED",
                enrolled_at=datetime.utcnow(),
            )
        )
        db.session.commit()
    elif enrollment.status != "DROPPED":
        enrollment.status = "DROPPED"
        db.session.commit()


def seed_demo_data():
    professors = {}
    for code, first_name, last_name in DEMO_PROFESSORS:
        user = _ensure_user(
            role="PROFESSOR", code=code, first_name=first_name, last_name=last_name
        )
        professors[code] = (
            db.session.query(Professors).filter_by(user_id=user.id).one()
        )

    students = {}
    for code, first_name, last_name in DEMO_STUDENTS:
        user = _ensure_user(
            role="STUDENT", code=code, first_name=first_name, last_name=last_name
        )
        students[code] = db.session.query(Students).filter_by(user_id=user.id).one()
    student_list = [students[code] for code, *_ in DEMO_STUDENTS]

    departments = {
        code: _ensure_department(name, code) for name, code in DEMO_DEPARTMENTS
    }
    courses = {
        code: _ensure_course(name, code, departments[department_code])
        for name, code, department_code in DEMO_COURSES
    }
    semester = _ensure_semester()

    offerings = []
    for course_code, professor_code, class_code in DEMO_CLASSES:
        offerings.append(
            _ensure_class(
                courses[course_code],
                professors[professor_code],
                semester,
                class_code,
            )
        )

    existing = {
        (enrollment.student_id, enrollment.class_offering_id): enrollment
        for enrollment in db.session.query(Enrollments)
        .filter(Enrollments.class_offering_id.in_([item.id for item in offerings]))
        .all()
    }
    changed = False
    for offering, indexes in zip(offerings, DEMO_ENROLLMENT_INDEXES):
        for index in indexes:
            student = student_list[index]
            key = (student.id, offering.id)
            enrollment = existing.get(key)
            if enrollment is not None:
                if enrollment.status != "ACTIVE":
                    enrollment.status = "ACTIVE"
                    changed = True
                continue
            db.session.add(
                Enrollments(
                    student_id=student.id,
                    class_offering_id=offering.id,
                    status="ACTIVE",
                    enrolled_at=datetime.utcnow(),
                )
            )
            changed = True
    if changed:
        db.session.commit()

    question_set = _ensure_question_set()
    evaluation = _ensure_demo_evaluation(offerings[0], question_set)
    # Every derived state gets a row: the open evaluation above, one window that
    # has not opened yet and one that is over and closed.
    _ensure_state_evaluation(
        offerings[1], question_set, opens_in_days=3, closes_in_days=10, closed=False
    )
    _ensure_state_evaluation(
        offerings[2], question_set, opens_in_days=-10, closes_in_days=-3, closed=True
    )
    # One row per non-active status and one dropped enrollment, so «در انتظار
    # تایید», «ردشده», «غیرفعال» and «حذف‌شده» are visible from the start.
    for code, role, first_name, last_name, status in DEMO_INACTIVE_USERS:
        _ensure_inactive_user(role, code, first_name, last_name, status)
    _ensure_inactive_structure(professors, semester)
    _ensure_dropped_enrollment(offerings[0], student_list[-1])

    logins = ["Demo accounts:"]
    for code, first_name, last_name in DEMO_PROFESSORS:
        logins.append(
            f"Professor: {code} / {DEMO_PASSWORD} — دکتر {first_name} {last_name}"
        )
    for code, first_name, last_name in DEMO_STUDENTS:
        logins.append(f"Student: {code} / {DEMO_PASSWORD} — {first_name} {last_name}")
    logins.append("Admin: admin / admin123")
    return {
        "professors": len(DEMO_PROFESSORS),
        "students": len(DEMO_STUDENTS),
        "departments": len(DEMO_DEPARTMENTS) + 1,
        "courses": len(DEMO_COURSES) + 1,
        "semesters": 1,
        "classes": len(offerings) + 1,
        "question_sets": 1,
        "evaluations": 3,
        "demo_evaluation_id": evaluation.id,
        "logins": logins,
    }