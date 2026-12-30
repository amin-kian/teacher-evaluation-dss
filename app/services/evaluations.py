"""Class-evaluation lifecycle, submissions and result aggregation.

An evaluation attaches one published question set to one class offering for a
time window. There is no draft step: a new evaluation is stored as ``OPEN`` and
the state an administrator or student sees comes from the window, so
``effective_state`` reports ``SCHEDULED`` before ``opens_at``, ``OPEN`` inside
the window and ``CLOSED`` after ``closes_at``. An administrator may close an
evaluation early (stored ``CLOSED``) and reopen it while its window has not
ended.

Storage keeps naive UTC datetimes (see ``app.utils.times``); administrators
enter Asia/Tehran wall-clock time and results are aggregated from anonymous
submissions: participation and submissions share no column, so nothing ties an
answer to a student.
"""

from datetime import timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    AnswerOptions,
    Answers,
    ClassEvaluations,
    ClassOfferings,
    Courses,
    Enrollments,
    EvaluationParticipation,
    EvaluationSubmissions,
    Professors,
    QuestionSets,
    Questions,
    Semesters,
    Students,
)
from app.services import question_sets as question_set_service
from app.services.enrollments import ACTIVE as ENROLLMENT_ACTIVE
from app.services.errors import ServiceError
from app.utils.search import build_search_filters
from app.utils.times import (
    as_utc,
    to_storage,
    to_tehran,
    utc_now,
    utc_now_naive,
)


OPEN = "OPEN"
CLOSED = "CLOSED"
SCHEDULED = "SCHEDULED"
# Stored lifecycle, then the states an administrator or student actually sees.
STATUSES = (OPEN, CLOSED)
STATES = (SCHEDULED, OPEN, CLOSED)

STATE_LABELS = {
    SCHEDULED: "زمان‌بندی‌شده",
    OPEN: "باز",
    CLOSED: "پایان‌یافته",
}
STATE_BADGES = {
    SCHEDULED: "PENDING",
    OPEN: "ACTIVE",
    CLOSED: "INACTIVE",
}

# A class result is only shown once this many submissions exist.
MIN_RESULTS_SUBMISSIONS = 3

CLASS_REQUIRED = "کلاس انتخاب‌شده معتبر نیست."
CLASS_INACTIVE = "کلاس انتخاب‌شده فعال نیست."
DUPLICATE_EVALUATION = "برای این کلاس قبلاً ارزشیابی تعریف شده است."
SET_REQUIRED = "مجموعه سؤالات انتخاب‌شده معتبر نیست."
SET_NOT_PUBLISHED = (
    "فقط مجموعه سؤالات منتشرشده قابل استفاده در ارزشیابی است؛ ابتدا مجموعه را منتشر کنید."
)
INVALID_WINDOW = "زمان شروع و پایان ارزشیابی را کامل وارد کنید."
END_BEFORE_START = "زمان پایان باید بعد از زمان شروع باشد."
NOT_OPENABLE = "فقط ارزشیابی بسته‌شده را می‌توان دوباره باز کرد."
NOT_CLOSABLE = "فقط ارزشیابی باز قابل بستن است."
WINDOW_ENDED = (
    "زمان پایان این ارزشیابی گذشته است؛ برای باز کردن، ابتدا بازه زمانی را ویرایش کنید."
)
SUBMISSIONS_LOCK_SET = (
    "برای این ارزشیابی پاسخ ثبت شده است؛ تغییر مجموعه سؤالات امکان‌پذیر نیست."
)
SUBMISSIONS_LOCK_CLASS = "برای این ارزشیابی پاسخ ثبت شده است؛ تغییر کلاس امکان‌پذیر نیست."
SUBMISSIONS_END_IN_PAST = (
    "برای این ارزشیابی پاسخ ثبت شده است؛ زمان پایان باید در آینده باشد."
)

NO_ACTIVE_SEMESTER = "هیچ نیم‌سال فعالی تعیین نشده است؛ ابتدا یک نیم‌سال را فعال کنید."
NO_CLASS_SELECTED = "هیچ کلاسی برای ایجاد ارزشیابی انتخاب نشده است."
NOT_OPEN = "این ارزشیابی در حال حاضر برای پاسخ‌دهی باز نیست."
NOT_PARTICIPATING = "این دانشجو در این کلاس ثبت‌نام فعال ندارد."
ALREADY_PARTICIPATED = "این دانشجو قبلاً در این ارزشیابی شرکت کرده است."
ANSWER_REQUIRED = "پاسخ همه سؤال‌های فعال الزامی است."
INVALID_ANSWER = "گزینه انتخاب‌شده برای این سؤال معتبر نیست."

# Student-facing wording: the same rules, told in the second person.
ALREADY_SUBMITTED = (
    "شما قبلاً در این ارزشیابی شرکت کرده‌اید و پاسخ نهایی قابل ویرایش نیست."
)
ENROLLMENT_REQUIRED = "شما در این کلاس ثبت‌نام فعال ندارید."

# «پاسخ من» column of the student list and its filter.
PARTICIPATED = "yes"
UNANSWERED = "no"
ANSWERED_CHOICES = ((PARTICIPATED, "پاسخ داده‌شده"), (UNANSWERED, "پاسخ داده‌نشده"))
PARTICIPATED_LABEL = "پاسخ داده‌اید"
PENDING_LABEL = "پاسخ نداده‌اید"


def _submission_count_expression():
    return (
        select(func.count(EvaluationSubmissions.id))
        .where(EvaluationSubmissions.class_evaluation_id == ClassEvaluations.id)
        .correlate(ClassEvaluations)
        .scalar_subquery()
    )


def _participation_count_expression():
    return (
        select(func.count(EvaluationParticipation.id))
        .where(EvaluationParticipation.class_evaluation_id == ClassEvaluations.id)
        .correlate(ClassEvaluations)
        .scalar_subquery()
    )


def _submission_count(evaluation_id):
    return (
        db.session.query(func.count(EvaluationSubmissions.id))
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation_id)
        .scalar()
        or 0
    )


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------


def effective_state(evaluation, now=None):
    """Window-derived state: SCHEDULED/OPEN/CLOSED.

    ``CLOSED`` is explicit; an ``OPEN`` evaluation is only really open while
    its window contains ``now`` — before ``opens_at`` it is scheduled and after
    ``closes_at`` it has ended.
    """
    if evaluation.status == CLOSED:
        return CLOSED
    moment = as_utc(now) if now is not None else utc_now()
    if moment < as_utc(evaluation.opens_at):
        return SCHEDULED
    if moment > as_utc(evaluation.closes_at):
        return CLOSED
    return OPEN


def state_label(state):
    return STATE_LABELS.get(state, state)


def state_badge(state):
    return STATE_BADGES.get(state, "INACTIVE")


def is_open(evaluation, now=None):
    return effective_state(evaluation, now) == OPEN


def can_change_question_set(evaluation):
    """Set and class are locked as soon as one anonymous answer exists."""
    return _submission_count(evaluation.id) == 0


def can_close(evaluation):
    return evaluation.status == OPEN


def can_open(evaluation, *, now=None):
    """Only a closed evaluation whose window has not ended can be reopened."""
    if evaluation.status != CLOSED:
        return False
    moment = as_utc(now) if now is not None else utc_now()
    return as_utc(evaluation.closes_at) > moment


# ---------------------------------------------------------------------------
# Create / update / open / close
# ---------------------------------------------------------------------------


def _clean_window(opens_at, closes_at):
    if opens_at is None or closes_at is None:
        raise ServiceError(INVALID_WINDOW, field="opens_at")
    opens = as_utc(opens_at)
    closes = as_utc(closes_at)
    if closes <= opens:
        raise ServiceError(END_BEFORE_START, field="closes_at")
    return to_storage(opens), to_storage(closes)


def _resolve_class(class_offering_id, *, exclude_evaluation_id=None):
    try:
        offering = db.session.get(ClassOfferings, int(class_offering_id))
    except (TypeError, ValueError):
        offering = None
    if offering is None:
        raise ServiceError(CLASS_REQUIRED, field="class_offering_id")
    if not offering.is_active:
        raise ServiceError(CLASS_INACTIVE, field="class_offering_id")
    query = db.session.query(ClassEvaluations.id).filter(
        ClassEvaluations.class_offering_id == offering.id
    )
    if exclude_evaluation_id is not None:
        query = query.filter(ClassEvaluations.id != exclude_evaluation_id)
    if query.first():
        raise ServiceError(DUPLICATE_EVALUATION, field="class_offering_id")
    return offering


def _resolve_question_set(question_set_id):
    try:
        question_set = db.session.get(QuestionSets, int(question_set_id))
    except (TypeError, ValueError):
        question_set = None
    if question_set is None:
        raise ServiceError(SET_REQUIRED, field="question_set_id")
    if question_set.status != question_set_service.PUBLISHED:
        raise ServiceError(SET_NOT_PUBLISHED, field="question_set_id")
    return question_set


def create_evaluation(*, class_offering_id, question_set_id, opens_at, closes_at):
    """Store a new evaluation as ``OPEN``; the window decides its visible state."""
    offering = _resolve_class(class_offering_id)
    question_set = _resolve_question_set(question_set_id)
    opens_storage, closes_storage = _clean_window(opens_at, closes_at)
    evaluation = ClassEvaluations(
        class_offering_id=offering.id,
        question_set_id=question_set.id,
        opens_at=opens_storage,
        closes_at=closes_storage,
        status=OPEN,
    )
    db.session.add(evaluation)
    db.session.commit()
    return evaluation


def _submitted_id(value):
    """A blank or missing id means «unchanged».

    A locked (disabled) select is not posted at all, and a plain edit form may
    leave an untouched field out, so both must keep the stored value instead of
    being read as a request to change it.
    """
    text = "" if value is None else str(value).strip()
    return None if text == "" else text


def update_evaluation(
    evaluation,
    *,
    class_offering_id=None,
    question_set_id=None,
    opens_at=None,
    closes_at=None,
):
    """Edit an evaluation; the window is always editable, answers lock the rest.

    Changing the class or the question set is refused as soon as one anonymous
    submission exists, because those answers would no longer match the record.
    Once answers exist the window may still be corrected, but its end must stay
    in the future so the record cannot be pushed back into the past by mistake.
    """
    has_submissions = _submission_count(evaluation.id) > 0
    class_id = _submitted_id(class_offering_id)
    if class_id is not None and class_id != str(evaluation.class_offering_id):
        if has_submissions:
            raise ServiceError(SUBMISSIONS_LOCK_CLASS, field="class_offering_id")
        offering = _resolve_class(class_id, exclude_evaluation_id=evaluation.id)
        evaluation.class_offering_id = offering.id
    set_id = _submitted_id(question_set_id)
    if set_id is not None and set_id != str(evaluation.question_set_id):
        if has_submissions:
            raise ServiceError(SUBMISSIONS_LOCK_SET, field="question_set_id")
        question_set = _resolve_question_set(set_id)
        evaluation.question_set_id = question_set.id
    if opens_at is not None or closes_at is not None:
        opens_storage, closes_storage = _clean_window(
            opens_at if opens_at is not None else evaluation.opens_at,
            closes_at if closes_at is not None else evaluation.closes_at,
        )
        if (
            has_submissions
            and evaluation.status == OPEN
            and as_utc(closes_storage) <= utc_now()
        ):
            raise ServiceError(SUBMISSIONS_END_IN_PAST, field="closes_at")
        evaluation.opens_at = opens_storage
        evaluation.closes_at = closes_storage
    db.session.commit()
    return evaluation


def _require_answerable_question_set(evaluation):
    question_set = db.session.get(QuestionSets, evaluation.question_set_id)
    if question_set is None or question_set.status != question_set_service.PUBLISHED:
        raise ServiceError(SET_NOT_PUBLISHED, field="question_set_id")
    active_questions = (
        db.session.query(Questions.id)
        .filter(
            Questions.question_set_id == question_set.id,
            Questions.is_active.is_(True),
        )
        .count()
    )
    if not active_questions:
        raise ServiceError(
            question_set_service.PUBLISH_NEEDS_QUESTION, field="question_set_id"
        )
    return question_set


def open_evaluation(evaluation, *, now=None):
    """Reopen a ``CLOSED`` evaluation; its window must still be in the future."""
    if evaluation.status != CLOSED:
        raise ServiceError(NOT_OPENABLE, field="status")
    _require_answerable_question_set(evaluation)
    moment = as_utc(now) if now is not None else utc_now()
    if as_utc(evaluation.closes_at) <= moment:
        raise ServiceError(WINDOW_ENDED, field="closes_at")
    evaluation.status = OPEN
    db.session.commit()
    return evaluation


def close_evaluation(evaluation):
    """OPEN -> CLOSED immediately; answers stop being accepted."""
    if evaluation.status != OPEN:
        raise ServiceError(NOT_CLOSABLE, field="status")
    evaluation.status = CLOSED
    db.session.commit()
    return evaluation


def _selected_class_ids(class_ids):
    """``None`` keeps every class; an explicit list must name at least one."""
    if class_ids is None:
        return None
    selected = set()
    for value in class_ids:
        try:
            selected.add(int(value))
        except (TypeError, ValueError) as error:
            raise ServiceError(NO_CLASS_SELECTED, field="class_ids") from error
    if not selected:
        raise ServiceError(NO_CLASS_SELECTED, field="class_ids")
    return selected


def bulk_create_evaluations(
    *, question_set_id, opens_at=None, closes_at=None, class_ids=None, now=None
):
    """Create an evaluation for the active classes of the active semester.

    ``class_ids`` limits the run to the classes the administrator ticked;
    ``None`` covers every active class. Classes that already have an evaluation
    (open or closed) are skipped and inactive class offerings are ignored
    entirely. Every created evaluation is stored as ``OPEN``, so its window
    decides whether it is scheduled or open.
    Returns ``{"created": n, "skipped": m, "ids": [...]}``.
    """
    from app.services import semesters as semester_service

    selected = _selected_class_ids(class_ids)
    question_set = _resolve_question_set(question_set_id)
    semester = semester_service.active_semester()
    if semester is None:
        raise ServiceError(NO_ACTIVE_SEMESTER, field="semester_id")
    moment = as_utc(now) if now is not None else utc_now()
    if opens_at is None:
        opens_at = moment
    if closes_at is None:
        closes_at = moment + timedelta(days=14)
    opens_storage, closes_storage = _clean_window(opens_at, closes_at)
    offerings = (
        db.session.query(ClassOfferings.id)
        .filter(
            ClassOfferings.semester_id == semester.id,
            ClassOfferings.is_active.is_(True),
        )
        .order_by(ClassOfferings.id.asc())
        .all()
    )
    taken = {
        row[0]
        for row in db.session.query(ClassEvaluations.class_offering_id)
        .filter(
            ClassEvaluations.class_offering_id.in_(
                [offering_id for (offering_id,) in offerings]
            )
        )
        .all()
    }
    created_ids = []
    skipped = 0
    for (offering_id,) in offerings:
        if selected is not None and offering_id not in selected:
            continue
        if offering_id in taken:
            skipped += 1
            continue
        evaluation = ClassEvaluations(
            class_offering_id=offering_id,
            question_set_id=question_set.id,
            opens_at=opens_storage,
            closes_at=closes_storage,
            status=OPEN,
        )
        db.session.add(evaluation)
        db.session.flush()
        created_ids.append(evaluation.id)
    db.session.commit()
    return {"created": len(created_ids), "skipped": skipped, "ids": created_ids}


def format_bulk_summary(summary):
    return (
        f"{summary['created']} ارزشیابی ایجاد شد و "
        f"{summary['skipped']} کلاس به دلیل داشتن ارزشیابی قبلی نادیده گرفته شد."
    )


# ---------------------------------------------------------------------------
# Participation and anonymous submissions
# ---------------------------------------------------------------------------


def _active_questions(question_set_id):
    return (
        db.session.query(Questions)
        .filter(
            Questions.question_set_id == question_set_id,
            Questions.is_active.is_(True),
        )
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )


def has_participated(evaluation_id, student_id):
    return (
        db.session.query(EvaluationParticipation.id)
        .filter(
            EvaluationParticipation.class_evaluation_id == evaluation_id,
            EvaluationParticipation.student_id == student_id,
        )
        .first()
        is not None
    )


def record_participation(evaluation, student_id):
    """Remember that a student took part; stores no link to any submission."""
    if has_participated(evaluation.id, student_id):
        raise ServiceError(ALREADY_PARTICIPATED, field="student_id")
    participation = EvaluationParticipation(
        student_id=student_id, class_evaluation_id=evaluation.id
    )
    try:
        db.session.add(participation)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        raise ServiceError(ALREADY_PARTICIPATED, field="student_id") from error
    return participation


def _answer_rows(evaluation, answers):
    """Validate an answer mapping and return ``[(question_id, option_id), ...]``.

    Every active question of the attached set needs one of its own options; the
    sheet is rejected as a whole otherwise, so a half-answered submission can
    never reach the database.
    """
    questions = _active_questions(evaluation.question_set_id)
    if not questions:
        raise ServiceError(
            question_set_service.PUBLISH_NEEDS_QUESTION, field="answers"
        )
    options = {
        option.id: option
        for option in db.session.query(AnswerOptions)
        .filter(AnswerOptions.question_id.in_([question.id for question in questions]))
        .all()
    }
    mapping = {}
    for key, value in (answers or {}).items():
        try:
            mapping[int(key)] = int(value)
        except (TypeError, ValueError):
            continue
    rows = []
    for question in questions:
        option_id = mapping.get(question.id)
        if option_id is None:
            raise ServiceError(ANSWER_REQUIRED, field="answers")
        option = options.get(option_id)
        if option is None or option.question_id != question.id:
            raise ServiceError(INVALID_ANSWER, field="answers")
        rows.append((question.id, option.id))
    return rows


def _store_answers(submission, rows):
    db.session.add_all(
        [
            Answers(
                submission_id=submission.id,
                question_id=question_id,
                answer_option_id=option_id,
            )
            for question_id, option_id in rows
        ]
    )


def record_submission(evaluation, answers, *, now=None):
    """Store one anonymous submission: no student id and a date, never a time.

    ``answers`` maps question ids to the chosen answer-option ids. The stored
    date is the Asia/Tehran calendar date of the submission.
    """
    moment = as_utc(now) if now is not None else utc_now()
    if effective_state(evaluation, moment) != OPEN:
        raise ServiceError(NOT_OPEN, field="answers")
    rows = _answer_rows(evaluation, answers)
    submission = EvaluationSubmissions(
        class_evaluation_id=evaluation.id,
        submitted_on=to_tehran(moment).date(),
    )
    db.session.add(submission)
    db.session.flush()
    _store_answers(submission, rows)
    db.session.commit()
    return submission


def _attends_class(student_id, class_offering_id):
    """Whether the student has an active enrollment in the class offering."""
    return (
        db.session.query(Enrollments.id)
        .filter(
            Enrollments.student_id == student_id,
            Enrollments.class_offering_id == class_offering_id,
            Enrollments.status == ENROLLMENT_ACTIVE,
        )
        .first()
        is not None
    )


def submit_evaluation(evaluation, student_id, answers, *, now=None):
    """Answer an evaluation: participation and anonymous sheet, one transaction.

    The participation row (who took part) and the answer sheet (what was
    answered) are written together, but they still share no column: the sheet
    carries no student id and the participation row carries no submission id.
    Both rows are inserted inside a single transaction so a rejected or
    duplicate submission leaves neither of them behind.

    Returns the anonymous submission. ``ServiceError`` is raised for a closed
    window, a student who is not actively enrolled, a student who already
    answered (including a concurrent request that won the unique constraint)
    and an incomplete answer sheet.
    """
    moment = as_utc(now) if now is not None else utc_now()
    if effective_state(evaluation, moment) != OPEN:
        raise ServiceError(NOT_OPEN, field="answers")
    if not _attends_class(student_id, evaluation.class_offering_id):
        raise ServiceError(ENROLLMENT_REQUIRED, field="answers")
    if has_participated(evaluation.id, student_id):
        raise ServiceError(ALREADY_SUBMITTED, field="answers")
    rows = _answer_rows(evaluation, answers)
    participation = EvaluationParticipation(
        student_id=student_id, class_evaluation_id=evaluation.id
    )
    submission = EvaluationSubmissions(
        class_evaluation_id=evaluation.id,
        submitted_on=to_tehran(moment).date(),
    )
    try:
        db.session.add_all([participation, submission])
        db.session.flush()
        _store_answers(submission, rows)
        db.session.commit()
    except IntegrityError as error:
        # A second request from the same student slipped in between the check
        # and the insert; rolling back also discards the answer sheet.
        db.session.rollback()
        raise ServiceError(ALREADY_SUBMITTED, field="answers") from error
    return submission


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


def _score_rows(evaluation_id):
    return (
        db.session.query(
            Questions.id.label("question_id"),
            Questions.text.label("text"),
            func.avg(AnswerOptions.score).label("average"),
            func.count(Answers.id).label("answer_count"),
        )
        .join(Answers, Answers.question_id == Questions.id)
        .join(AnswerOptions, Answers.answer_option_id == AnswerOptions.id)
        .join(
            EvaluationSubmissions, Answers.submission_id == EvaluationSubmissions.id
        )
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation_id)
        .group_by(Questions.id, Questions.text, Questions.display_order)
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )


def _counts(evaluation_id):
    submissions = (
        db.session.query(func.count(EvaluationSubmissions.id))
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation_id)
        .scalar()
        or 0
    )
    participants = (
        db.session.query(func.count(EvaluationParticipation.id))
        .filter(EvaluationParticipation.class_evaluation_id == evaluation_id)
        .scalar()
        or 0
    )
    return submissions, participants


def results(evaluation, *, now=None):
    """Aggregate anonymous answers; averages stay hidden below the threshold."""
    submissions, participants = _counts(evaluation.id)
    questions = [
        {
            "id": row.question_id,
            "text": row.text,
            "average": round(float(row.average), 2) if row.average is not None else None,
            "count": row.answer_count,
        }
        for row in _score_rows(evaluation.id)
    ]
    weighted_total = sum(
        question["average"] * question["count"]
        for question in questions
        if question["average"] is not None
    )
    answer_count = sum(question["count"] for question in questions)
    return {
        "evaluation": evaluation,
        "state": effective_state(evaluation, now),
        "submissions": submissions,
        "participants": participants,
        "minimum": MIN_RESULTS_SUBMISSIONS,
        "visible": submissions >= MIN_RESULTS_SUBMISSIONS,
        "average": round(weighted_total / answer_count, 2) if answer_count else None,
        "questions": questions,
    }


# ---------------------------------------------------------------------------
# Listing, detail and form choices
# ---------------------------------------------------------------------------


def state_choices():
    return [(state, STATE_LABELS[state]) for state in STATES]


def _evaluation_conditions(*, query="", state="", semester_id=None, now=None):
    conditions = build_search_filters(
        query,
        Courses.search_key,
        Professors.search_key,
        Semesters.search_key,
        func.lower(ClassOfferings.class_code),
    )
    if semester_id is not None:
        conditions.append(ClassOfferings.semester_id == semester_id)
    moment = to_storage(now) if now is not None else utc_now_naive()
    state = (state or "").upper()
    if state == SCHEDULED:
        conditions.extend(
            [
                ClassEvaluations.status == OPEN,
                ClassEvaluations.opens_at > moment,
            ]
        )
    elif state == OPEN:
        conditions.extend(
            [
                ClassEvaluations.status == OPEN,
                ClassEvaluations.opens_at <= moment,
                ClassEvaluations.closes_at >= moment,
            ]
        )
    elif state == CLOSED:
        conditions.append(
            or_(
                ClassEvaluations.status == CLOSED,
                and_(
                    ClassEvaluations.status == OPEN,
                    ClassEvaluations.closes_at < moment,
                ),
            )
        )
    return conditions


def _evaluation_joins(query):
    """Attach the course, professor and semester rows every listing needs."""
    return (
        query.join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
    )


def _evaluation_base_query():
    return _evaluation_joins(
        db.session.query(
            ClassEvaluations,
            ClassOfferings,
            Courses,
            Professors,
            Semesters,
            QuestionSets,
            _submission_count_expression().label("submission_count"),
            _participation_count_expression().label("participation_count"),
        )
    ).join(QuestionSets, ClassEvaluations.question_set_id == QuestionSets.id)


def _matching_count(conditions):
    return (
        _evaluation_joins(db.session.query(func.count(ClassEvaluations.id)))
        .filter(*conditions)
        .scalar()
        or 0
    )


def list_evaluations(
    *,
    query="",
    state="",
    semester_id=None,
    page=1,
    per_page=15,
    now=None,
):
    conditions = _evaluation_conditions(
        query=query, state=state, semester_id=semester_id, now=now
    )
    total = _matching_count(conditions)
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        _evaluation_base_query()
        .filter(*conditions)
        .order_by(
            ClassEvaluations.closes_at.desc(),
            ClassEvaluations.id.desc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return rows, total


def row_view(row, *, now=None):
    """Turn one list row into a template-friendly record with its state."""
    evaluation, offering, course, professor, semester, question_set = row[:6]
    state = effective_state(evaluation, now)
    return {
        "evaluation": evaluation,
        "offering": offering,
        "course": course,
        "professor": professor,
        "semester": semester,
        "question_set": question_set,
        "state": state,
        "state_label": state_label(state),
        "state_badge": state_badge(state),
        "submissions": row.submission_count or 0,
        "participants": row.participation_count or 0,
        "can_open": can_open(evaluation, now=now),
        "can_close": can_close(evaluation),
    }


def evaluation_detail(evaluation_id, *, now=None):
    row = (
        _evaluation_base_query()
        .filter(ClassEvaluations.id == evaluation_id)
        .first()
    )
    if row is None:
        return None
    detail = row_view(row, now=now)
    detail["can_change_question_set"] = detail["submissions"] == 0
    detail["results"] = results(detail["evaluation"], now=now)
    return detail


def get_evaluation(evaluation_id):
    try:
        return db.session.get(ClassEvaluations, int(evaluation_id))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Student view: evaluations of the classes a student actively attends
# ---------------------------------------------------------------------------


def _enrollment_exists(student_id):
    """Only a class the student actively attends offers its evaluations."""
    return (
        select(Enrollments.id)
        .where(
            Enrollments.student_id == student_id,
            Enrollments.status == ENROLLMENT_ACTIVE,
            Enrollments.class_offering_id == ClassOfferings.id,
        )
        .correlate(ClassOfferings)
        .exists()
    )


def _participation_exists(student_id):
    """Whether the student already answered (never which sheet was theirs)."""
    return (
        select(EvaluationParticipation.id)
        .where(
            EvaluationParticipation.class_evaluation_id == ClassEvaluations.id,
            EvaluationParticipation.student_id == student_id,
        )
        .correlate(ClassEvaluations)
        .exists()
    )


def _student_conditions(
    student_id, *, query="", state="", semester_id=None, answered="", now=None
):
    conditions = _evaluation_conditions(
        query=query, state=state, semester_id=semester_id, now=now
    )
    conditions.append(_enrollment_exists(student_id))
    answered = (answered or "").lower()
    if answered == PARTICIPATED:
        conditions.append(_participation_exists(student_id))
    elif answered == UNANSWERED:
        conditions.append(~_participation_exists(student_id))
    return conditions


def student_row_view(row, participated, *, now=None):
    """One evaluation as a student sees it: state plus own participation."""
    evaluation, offering, course, professor, semester, question_set = row[:6]
    state = effective_state(evaluation, now)
    return {
        "evaluation": evaluation,
        "offering": offering,
        "course": course,
        "professor": professor,
        "semester": semester,
        "question_set": question_set,
        "state": state,
        "state_label": state_label(state),
        "state_badge": state_badge(state),
        "participated": bool(participated),
        "participated_label": PARTICIPATED_LABEL if participated else PENDING_LABEL,
        "participated_badge": "ACTIVE" if participated else "PENDING",
        "can_answer": state == OPEN and not participated,
    }


def _student_participated_ids(student_id, evaluation_ids):
    """Participation flags of the current page in one extra query."""
    if not evaluation_ids:
        return set()
    rows = (
        db.session.query(EvaluationParticipation.class_evaluation_id)
        .filter(
            EvaluationParticipation.student_id == student_id,
            EvaluationParticipation.class_evaluation_id.in_(evaluation_ids),
        )
        .all()
    )
    return {evaluation_id for (evaluation_id,) in rows}


def list_student_evaluations(
    student_id,
    *,
    query="",
    state="",
    semester_id=None,
    answered="",
    page=1,
    per_page=15,
    now=None,
):
    """Evaluations of the student's classes, with search, filters and paging.

    Conditions mirror the administrator list (search over course, professor,
    semester and group, derived state filter, semester filter, the same page
    size) plus the student-only rules: only actively attended classes and an
    optional «پاسخ داده‌ام / نداده‌ام» filter. Returns ``(views, total)``.
    """
    conditions = _student_conditions(
        student_id,
        query=query,
        state=state,
        semester_id=semester_id,
        answered=answered,
        now=now,
    )
    total = _matching_count(conditions)
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        _evaluation_joins(
            db.session.query(
                ClassEvaluations,
                ClassOfferings,
                Courses,
                Professors,
                Semesters,
                QuestionSets,
            )
        )
        .join(QuestionSets, ClassEvaluations.question_set_id == QuestionSets.id)
        .filter(*conditions)
        .order_by(
            ClassEvaluations.closes_at.desc(),
            ClassEvaluations.id.desc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    answered_ids = _student_participated_ids(student_id, [row[0].id for row in rows])
    views = [
        student_row_view(row, row[0].id in answered_ids, now=now) for row in rows
    ]
    return views, total


def student_evaluation_detail(evaluation_id, student_id, *, now=None):
    """One evaluation of a class the student attends, with its active questions.

    Returns ``None`` when the evaluation does not exist or belongs to a class the
    student is not actively enrolled in, so the caller can answer 404 without
    revealing that another class has an evaluation with that id.
    """
    row = (
        _evaluation_joins(
            db.session.query(
                ClassEvaluations,
                ClassOfferings,
                Courses,
                Professors,
                Semesters,
                QuestionSets,
            )
        )
        .join(QuestionSets, ClassEvaluations.question_set_id == QuestionSets.id)
        .filter(
            ClassEvaluations.id == evaluation_id,
            _enrollment_exists(student_id),
        )
        .first()
    )
    if row is None:
        return None
    detail = student_row_view(
        row, has_participated(evaluation_id, student_id), now=now
    )
    collected = question_set_service.question_set_detail(
        detail["evaluation"].question_set_id
    )
    pairs = collected[1] if collected else []
    detail["questions"] = [
        {"question": question, "options": options}
        for question, options in pairs
        if question.is_active
    ]
    return detail


def student_pending_count(student_id, *, now=None):
    """Open evaluations of the student's classes that still have no answer."""
    conditions = _student_conditions(
        student_id, state=OPEN, answered=UNANSWERED, now=now
    )
    return _matching_count(conditions)


def student_pending_for_user(user_id, *, now=None):
    """Pending count of an account; 0 when the account has no student profile."""
    profile = db.session.query(Students).filter_by(user_id=user_id).first()
    return student_pending_count(profile.id, now=now) if profile else 0


def class_choices(*, include_id=None):
    """Active class offerings that do not have an evaluation yet."""
    taken = db.session.query(ClassEvaluations.class_offering_id)
    query = (
        db.session.query(ClassOfferings, Courses, Professors, Semesters)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .filter(ClassOfferings.is_active.is_(True))
    )
    if include_id is None:
        query = query.filter(ClassOfferings.id.notin_(taken))
    else:
        query = query.filter(
            or_(ClassOfferings.id.notin_(taken), ClassOfferings.id == include_id)
        )
    return query.order_by(
        Semesters.start_date.desc(),
        Courses.name.asc(),
        ClassOfferings.class_code.asc(),
    ).all()


def classes_without_evaluation():
    """Active classes of the active semester that still have no evaluation."""
    from app.services import semesters as semester_service

    semester = semester_service.active_semester()
    if semester is None:
        return []
    taken = db.session.query(ClassEvaluations.class_offering_id)
    return (
        db.session.query(ClassOfferings, Courses, Professors)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .filter(
            ClassOfferings.semester_id == semester.id,
            ClassOfferings.is_active.is_(True),
            ClassOfferings.id.notin_(taken),
        )
        .order_by(Courses.name.asc(), ClassOfferings.class_code.asc())
        .all()
    )


# ---------------------------------------------------------------------------
# Professor score and dashboard providers
# ---------------------------------------------------------------------------


def professor_weighted_average(professor_id, *, semester_id=None, now=None):
    """Weighted mean of class scores, weighted by each class's submissions.

    Classes that have not reached the minimum number of submissions do not
    contribute, so a single response can never move a professor's score.
    """
    evaluation_ids = (
        db.session.query(ClassEvaluations.id)
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .filter(
            ClassOfferings.professor_id == professor_id,
            ClassEvaluations.status.in_((OPEN, CLOSED)),
        )
    )
    if semester_id is not None:
        evaluation_ids = evaluation_ids.filter(
            ClassOfferings.semester_id == semester_id
        )
    weighted_total = 0.0
    weight = 0
    for (evaluation_id,) in evaluation_ids.all():
        evaluation = db.session.get(ClassEvaluations, evaluation_id)
        aggregate = results(evaluation, now=now)
        if not aggregate["visible"] or aggregate["average"] is None:
            continue
        weighted_total += aggregate["average"] * aggregate["submissions"]
        weight += aggregate["submissions"]
    if not weight:
        return None
    return round(weighted_total / weight, 2)


def open_evaluations_count(*, now=None):
    """Evaluations that are open for answers right now."""
    moment = to_storage(now) if now is not None else utc_now_naive()
    return (
        db.session.query(ClassEvaluations.id)
        .filter(
            ClassEvaluations.status == OPEN,
            ClassEvaluations.opens_at <= moment,
            ClassEvaluations.closes_at >= moment,
        )
        .count()
    )


def scheduled_evaluations_count(*, now=None):
    """Open-state evaluations whose window starts later."""
    moment = to_storage(now) if now is not None else utc_now_naive()
    return (
        db.session.query(ClassEvaluations.id)
        .filter(
            ClassEvaluations.status == OPEN,
            ClassEvaluations.opens_at > moment,
        )
        .count()
    )

