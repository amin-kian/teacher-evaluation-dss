from datetime import timedelta
import random

from flask import current_app
from sqlalchemy import func

from app.extensions import db
from app.models import (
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
from app.utils.time import utcnow_naive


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

# --- `seed-demo --with-answers` -------------------------------------------
# The past, inactive semester that gives the professor trend chart its second
# point: professor 9001 has two closed classes in it as well.
DEMO_ANSWER_SEMESTER_TITLE = "نیم‌سال دوم 1404-1405"

# Target mean per professor and the per-question variation around it: 9001
# mostly good/excellent (≈ 3.4), 9002 mixed (≈ 2.8), 9003 weaker (≈ 2.2).
DEMO_ANSWER_PROFILES = {
    "9001": (3.4, (0.18, 0.02, 0.28, -0.16, -0.06)),
    "9002": (2.8, (0.22, -0.12, 0.30, -0.28, -0.12)),
    "9003": (2.2, (0.12, -0.22, 0.34, -0.18, 0.02)),
}

# (professor, course, group, semester, state, submissions). Three closed
# classes with 6-10 answers, one closed class with exactly two, one open class
# with three, and one scheduled class so every state badge has a row. Professor
# 9001 has two eligible classes in each of two semesters, so the trend chart
# appears for them.
DEMO_ANSWER_CLASSES = (
    ("9001", "COMP101", "01", "current", "closed", 8),
    ("9001", "COMP201", "02", "current", "closed", 7),
    ("9001", "MATH101", "01", "current", "open", 3),
    ("9002", "COMP201", "01", "current", "closed", 7),
    ("9002", "MATH201", "02", "current", "scheduled", 0),
    ("9003", "MATH201", "01", "current", "closed", 6),
    ("9003", "COMP101", "02", "current", "closed", 2),
    ("9001", "COMP101", "01", "past", "closed", 6),
    ("9001", "MATH101", "01", "past", "closed", 5),
)

# Window of each demo state in days around now: (opens_in_days, closes_in_days).
DEMO_ANSWER_WINDOWS = {
    "closed": (-26, -12),
    "open": (-2, 5),
    "scheduled": (3, 12),
}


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
    """Anonymous demo sheets, written through the student submission service.

    The four demo sheets go through ``submit_evaluation`` exactly like a
    student's own submit: the participation row and the anonymous answer sheet
    are written in one transaction, the sheet carries no student id and only the
    Tehran calendar date. That is also why no column ties a sheet to a student.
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
    columns = [
        [pattern[index] for pattern in DEMO_SUBMISSION_SCORES]
        for index in range(len(DEMO_SUBMISSION_SCORES[0]))
    ]
    return _submit_demo_sheets(
        evaluation,
        question_set,
        columns=columns,
        size=target,
        moment=utcnow_naive(),
    )


def _ensure_demo_evaluation(offering, question_set, *, with_submissions=True):
    """One open evaluation with enough answers to show the results panel."""
    evaluation = (
        db.session.query(ClassEvaluations)
        .filter_by(class_offering_id=offering.id)
        .first()
    )
    moment = utcnow_naive()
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
    if with_submissions:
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
    moment = utcnow_naive()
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
                enrolled_at=utcnow_naive(),
            )
        )
        db.session.commit()
    elif enrollment.status != "DROPPED":
        enrollment.status = "DROPPED"
        db.session.commit()


def _active_question_options(question_set):
    detail = question_set_service.question_set_detail(question_set.id)
    return [
        (question, options)
        for question, options in (detail[1] if detail else [])
        if question.is_active and options
    ]


def _answer_candidates(evaluation, needed):
    """Enrolled students who have not answered yet, in enrollment order."""
    if needed <= 0:
        return []
    participating = {
        student_id
        for (student_id,) in db.session.query(EvaluationParticipation.student_id)
        .filter(EvaluationParticipation.class_evaluation_id == evaluation.id)
        .all()
    }
    enrolled = (
        db.session.query(Students)
        .join(Enrollments, Enrollments.student_id == Students.id)
        .filter(
            Enrollments.class_offering_id == evaluation.class_offering_id,
            Enrollments.status == "ACTIVE",
        )
        .order_by(Enrollments.id.asc())
        .all()
    )
    return [student for student in enrolled if student.id not in participating][:needed]


def _submit_demo_sheets(evaluation, question_set, *, columns, size, moment):
    """Submit the missing sheets of one class through ``submit_evaluation``.

    ``columns`` holds one score list per question, in question order; sheet
    ``index`` of a column is the score that sheet gives that question. Only the
    sheets that are still missing are written — every one of them goes through
    the same service a student's submit uses, so the participation row and the
    anonymous sheet are stored together and no answer is ever written directly.
    """
    pairs = _active_question_options(question_set)
    if not pairs:
        return 0
    submitted = (
        db.session.query(func.count(EvaluationSubmissions.id))
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation.id)
        .scalar()
        or 0
    )
    missing = size - submitted
    if missing <= 0:
        return 0
    added = 0
    for offset, student in enumerate(_answer_candidates(evaluation, missing)):
        index = submitted + offset
        answers = {}
        for position, (question, options) in enumerate(pairs):
            scores = columns[position % len(columns)]
            score = scores[index % len(scores)]
            option = next((item for item in options if item.score == score), options[0])
            answers[question.id] = option.id
        evaluation_service.submit_evaluation(evaluation, student.id, answers, now=moment)
        added += 1
    return added


def _answer_column(rng, size, target):
    """``size`` whole scores whose mean is as close to ``target`` as they can be."""
    values = [
        min(4, max(1, int(round(target + rng.uniform(-0.7, 0.7)))))
        for _ in range(size)
    ]
    for _ in range(size * 4):
        total = sum(values)
        if abs(total - target * size) <= 0.5:
            break
        if total < target * size:
            index = values.index(min(values))
            if values[index] >= 4:
                break
            values[index] += 1
        else:
            index = values.index(max(values))
            if values[index] <= 1:
                break
            values[index] -= 1
    return values


def _answer_columns(key, question_count, size, base, offsets):
    """One deterministic score column per question, each near its own target."""
    rng = random.Random(f"tds-demo-{key}")
    return [
        _answer_column(rng, size, base + offsets[index % len(offsets)])
        for index in range(question_count)
    ]


def _ensure_past_semester():
    """The past, inactive semester the trend chart gets its second point from."""
    normalized = normalize_label(DEMO_ANSWER_SEMESTER_TITLE)
    existing = (
        db.session.query(Semesters)
        .filter(func.lower(Semesters.title) == normalized.lower())
        .first()
    )
    if existing is not None:
        if existing.is_active:
            set_semester_active(existing, False)
        return existing
    return create_semester_from_jalali(
        title=DEMO_ANSWER_SEMESTER_TITLE,
        start_year=1404,
        start_month=6,
        start_day=1,
        end_year=1404,
        end_month=11,
        end_day=10,
        is_active=False,
    )


def _ensure_answer_class(professor, course, semester, class_code, student_list, needed):
    """The class of one demo answer row, with enough actively enrolled students."""
    offering = _ensure_class(course, professor, semester, class_code)
    existing = {
        enrollment.student_id
        for enrollment in db.session.query(Enrollments)
        .filter(
            Enrollments.class_offering_id == offering.id,
            Enrollments.status == "ACTIVE",
        )
        .all()
    }
    added = False
    for student in student_list:
        if len(existing) >= needed:
            break
        if student.id in existing:
            continue
        db.session.add(
            Enrollments(
                student_id=student.id,
                class_offering_id=offering.id,
                status="ACTIVE",
                enrolled_at=utcnow_naive(),
            )
        )
        existing.add(student.id)
        added = True
    if added:
        db.session.commit()
    return offering


def _position_answer_evaluation(offering, question_set, state, moment):
    """Give the class's evaluation the window of ``state`` and leave it open."""
    opens_in, closes_in = DEMO_ANSWER_WINDOWS[state]
    evaluation = (
        db.session.query(ClassEvaluations)
        .filter_by(class_offering_id=offering.id)
        .first()
    )
    if evaluation is None:
        evaluation = evaluation_service.create_evaluation(
            class_offering_id=offering.id,
            question_set_id=question_set.id,
            opens_at=moment + timedelta(days=opens_in),
            closes_at=moment + timedelta(days=closes_in),
        )
    else:
        evaluation.opens_at = moment + timedelta(days=opens_in)
        evaluation.closes_at = moment + timedelta(days=closes_in)
    # Answers are only accepted while the evaluation is open, so a demo class
    # that ends closed is closed after its sheets are in.
    evaluation.status = evaluation_service.OPEN
    db.session.commit()
    return evaluation


def _ensure_demo_answers(professors, courses, semester, question_set, student_list):
    """The ``--with-answers`` dataset: closed, thin, open and past classes."""
    moment = utcnow_naive()
    past = _ensure_past_semester()
    summary = []
    for professor_code, course_code, class_code, scope, state, size in DEMO_ANSWER_CLASSES:
        offering = _ensure_answer_class(
            professors[professor_code],
            courses[course_code],
            semester if scope == "current" else past,
            class_code,
            student_list,
            max(size, 1),
        )
        evaluation = _position_answer_evaluation(offering, question_set, state, moment)
        added = 0
        if size:
            base, offsets = DEMO_ANSWER_PROFILES[professor_code]
            columns = _answer_columns(
                f"{professor_code}-{course_code}-{class_code}-{scope}",
                len(_active_question_options(question_set)),
                size,
                base,
                offsets,
            )
            added = _submit_demo_sheets(
                evaluation,
                question_set,
                columns=columns,
                size=size,
                moment=moment + timedelta(days=DEMO_ANSWER_WINDOWS[state][0] + 1),
            )
        if state == "closed":
            evaluation.status = evaluation_service.CLOSED
            db.session.commit()
        summary.append(
            {
                "professor": professor_code,
                "course": course_code,
                "group": class_code,
                "semester": scope,
                "state": state,
                "submissions": size,
                "added": added,
                "evaluation_id": evaluation.id,
            }
        )
    return summary


def seed_demo_data(*, with_answers=False):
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
                    enrolled_at=utcnow_naive(),
                )
            )
            changed = True
    if changed:
        db.session.commit()

    question_set = _ensure_question_set()
    evaluation = _ensure_demo_evaluation(
        offerings[0], question_set, with_submissions=not with_answers
    )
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

    answer_rows = (
        _ensure_demo_answers(professors, courses, semester, question_set, student_list)
        if with_answers
        else []
    )

    logins = ["Demo accounts:"]
    for code, first_name, last_name in DEMO_PROFESSORS:
        logins.append(
            f"Professor: {code} / {DEMO_PASSWORD} — دکتر {first_name} {last_name}"
        )
    for code, first_name, last_name in DEMO_STUDENTS:
        logins.append(f"Student: {code} / {DEMO_PASSWORD} — {first_name} {last_name}")
    logins.append(f"Admin: admin / {current_app.config['ADMIN_PASSWORD']}" if current_app.config.get("TESTING") or current_app.config.get("DEBUG") else "Admin: admin (password from ADMIN_PASSWORD)")
    decision_run = _ensure_demo_decision_run(semester) if with_answers else None
    return {
        "professors": len(DEMO_PROFESSORS),
        "students": len(DEMO_STUDENTS),
        "departments": len(DEMO_DEPARTMENTS) + 1,
        "courses": len(DEMO_COURSES) + 1,
        "semesters": 2 if with_answers else 1,
        "classes": len(offerings) + 1 + (4 if with_answers else 0),
        "question_sets": 1,
        "evaluations": 3 + (6 if with_answers else 0),
        "demo_evaluation_id": evaluation.id,
        "answers": answer_rows,
        "summary": _answer_summary(answer_rows) + _decision_summary(decision_run),
        "decisions": decision_run,
        "logins": logins,
    }


def _ensure_demo_decision_run(semester):
    """One demo decision run per semester, so «پیشنهادها» is not empty.

    The default rules are created first; the run is recorded only once per
    semester so repeating `seed-demo --with-answers` never adds a second run.
    """
    from werkzeug.security import generate_password_hash

    from app.models import DecisionRun, Users
    from app.services import decisions as decision_service

    decision_service.ensure_default_rules()
    existing = (
        db.session.query(DecisionRun)
        .filter(DecisionRun.semester_id == semester.id)
        .order_by(DecisionRun.created_at.asc(), DecisionRun.id.asc())
        .first()
    )
    if existing is not None:
        return existing
    admin = db.session.query(Users).filter_by(username="admin").first()
    if admin is None:
        admin_password = current_app.config.get("ADMIN_PASSWORD")
        if admin_password is None:
            raise ServiceError("ADMIN_PASSWORD is required to create the administrator.")
        admin = Users(
            username="admin",
            password_hash=generate_password_hash(admin_password),
            role="ADMIN",
            status="ACTIVE",
        )
        db.session.add(admin)
        db.session.commit()
    return decision_service.run_decisions(semester.id, admin.id)


def _decision_summary(run):
    if run is None:
        return []
    counts = run.counts or {}
    levels = counts.get("levels", {})
    parts = [
        f"{level} {levels[level]}"
        for level in ("CRITICAL", "ATTENTION", "INSUFFICIENT_DATA", "NORMAL", "EXCELLENT")
        if levels.get(level)
    ]
    lines = [
        "Decision run: "
        f"{counts.get('professors_decided', 0)} professors, "
        f"{counts.get('classes_decided', 0)} classes, "
        f"{counts.get('skipped_no_data', 0)} skipped for no data"
        + (f" ({', '.join(parts)})" if parts else "")
    ]
    return lines


def _answer_summary(answer_rows):
    """One printed line per demo class, with the score the engine reports."""
    from app.services import scoring

    if not answer_rows:
        return []
    lines = ["Demo answers:"]
    for row in answer_rows:
        evaluation = db.session.get(ClassEvaluations, row["evaluation_id"])
        detail = scoring.class_result(evaluation)
        semester = "past" if row["semester"] == "past" else "current"
        score = (
            f"average {detail['average']} ({detail['band_label']})"
            if detail["visible"]
            else "hidden"
        )
        lines.append(
            f"  professor {row['professor']} — {row['course']} group "
            f"{row['group']} ({semester}, {row['state']}): "
            f"{detail['submissions']} submissions, {score}"
            + (f", +{row['added']} new" if row["added"] else "")
        )
    return lines