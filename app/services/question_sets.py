"""Question-set lifecycle: draft → published → archived.

The answer scale is fixed by the specification (weak = 1, average = 2, good = 3,
excellent = 4), so every question is created with those four options and only
the question wording is editable. A published set is immutable because students
answer it; changing wording means drafting a new version.
"""

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import AnswerOptions, ClassEvaluations, QuestionSets, Questions
from app.services.errors import ServiceError
from app.services.validation import validate_label
from app.utils.search import (
    build_search_filters,
    make_search_key,
    normalize_label,
    normalize_search,
)
from app.utils.times import utc_now_naive


DRAFT = "DRAFT"
PUBLISHED = "PUBLISHED"
ARCHIVED = "ARCHIVED"
STATUSES = (DRAFT, PUBLISHED, ARCHIVED)
STATUS_LABELS = {
    DRAFT: "پیش‌نویس",
    PUBLISHED: "منتشرشده",
    ARCHIVED: "بایگانی‌شده",
}
STATUS_BADGES = {DRAFT: "PENDING", PUBLISHED: "ACTIVE", ARCHIVED: "INACTIVE"}

# (option text, score) in display order.
DEFAULT_OPTIONS = (("ضعیف", 1), ("متوسط", 2), ("خوب", 3), ("عالی", 4))

TITLE_REQUIRED = "عنوان مجموعه سؤالات نمی‌تواند خالی باشد."
VERSION_REQUIRED = "شماره نسخه نمی‌تواند خالی باشد."
DUPLICATE_SET = "مجموعه‌ای با همین عنوان و نسخه قبلاً ثبت شده است."
QUESTION_REQUIRED = "متن سؤال نمی‌تواند خالی باشد."
DUPLICATE_QUESTION = "این متن در همین مجموعه سؤالات وجود دارد."
PUBLISH_NEEDS_QUESTION = "برای انتشار، مجموعه باید حداقل یک سؤال فعال داشته باشد."
LOCKED = (
    "مجموعه سؤالات منتشرشده یا بایگانی‌شده قابل ویرایش نیست؛ "
    "برای تغییر، نسخه تازه‌ای بسازید."
)
NOT_DRAFT = "فقط مجموعه پیش‌نویس قابل انتشار است."
ALREADY_ARCHIVED = "این مجموعه سؤالات قبلاً بایگانی شده است."
IN_USE = "این مجموعه در ارزشیابی‌ها استفاده شده و قابل بایگانی نیست."
SET_DELETE_IN_USE = "این مجموعه در ارزشیابی‌ها استفاده شده و قابل حذف نیست."
FIXED_OPTIONS = (
    "گزینه‌های پاسخ ثابت و چهارگزینه‌ای هستند و امکان ویرایش یا حذف ندارند."
)


def _question_count_expression():
    return (
        select(func.count(Questions.id))
        .where(Questions.question_set_id == QuestionSets.id)
        .correlate(QuestionSets)
        .scalar_subquery()
    )


def _evaluation_count_expression():
    return (
        select(func.count(ClassEvaluations.id))
        .where(ClassEvaluations.question_set_id == QuestionSets.id)
        .correlate(QuestionSets)
        .scalar_subquery()
    )


def _clean_title(title):
    try:
        return validate_label(title, max_length=200, error=TITLE_REQUIRED)
    except ValueError as error:
        raise ServiceError(str(error), field="title") from error


def _clean_version(version):
    try:
        return validate_label(version, max_length=50, error=VERSION_REQUIRED)
    except ValueError as error:
        raise ServiceError(str(error), field="version") from error


def _clean_description(description):
    value = normalize_label(description or "")
    if len(value) > 500:
        raise ServiceError(
            "توضیحات حداکثر می‌تواند ۵۰۰ نویسه باشد.", field="description"
        )
    return value


def _clean_question_text(text):
    try:
        return validate_label(text, max_length=500, error=QUESTION_REQUIRED)
    except ValueError as error:
        raise ServiceError(str(error), field="text") from error


def _check_duplicate(title, version, *, exclude_id=None):
    query = db.session.query(QuestionSets.id).filter(
        func.lower(QuestionSets.title) == title.lower(),
        func.lower(QuestionSets.version) == version.lower(),
    )
    if exclude_id is not None:
        query = query.filter(QuestionSets.id != exclude_id)
    if query.first():
        raise ServiceError(DUPLICATE_SET, field="version")


def _owner_set(question):
    return db.session.get(QuestionSets, question.question_set_id)


def _check_duplicate_question(question_set_id, text, *, exclude_id=None):
    """Refuse two questions with the same wording inside one set.

    Compared through ``normalize_search`` so Arabic/Persian letter variants and
    half-spaces count as the same text.
    """
    key = normalize_search(text)
    query = db.session.query(Questions.id, Questions.text).filter(
        Questions.question_set_id == question_set_id
    )
    if exclude_id is not None:
        query = query.filter(Questions.id != exclude_id)
    for _, existing in query.all():
        if normalize_search(existing) == key:
            raise ServiceError(DUPLICATE_QUESTION, field="text")


def _require_editable(question_set):
    if question_set is None or question_set.status != DRAFT:
        raise ServiceError(LOCKED, field="status")


def editable(question_set):
    """Published and archived sets are read-only."""
    return question_set.status == DRAFT


def create_question_set(*, title, version, description=""):
    clean_title = _clean_title(title)
    clean_version = _clean_version(version)
    clean_description = _clean_description(description)
    _check_duplicate(clean_title, clean_version)
    question_set = QuestionSets(
        title=clean_title,
        version=clean_version,
        description=clean_description,
        status=DRAFT,
        search_key=make_search_key(clean_title, clean_version, clean_description),
    )
    try:
        db.session.add(question_set)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate(clean_title, clean_version)
        raise ServiceError(DUPLICATE_SET, field="version") from error
    return question_set


def update_question_set(question_set, *, title=None, version=None, description=None):
    _require_editable(question_set)
    clean_title = _clean_title(question_set.title if title is None else title)
    clean_version = _clean_version(question_set.version if version is None else version)
    clean_description = _clean_description(
        question_set.description if description is None else description
    )
    _check_duplicate(clean_title, clean_version, exclude_id=question_set.id)
    question_set.title = clean_title
    question_set.version = clean_version
    question_set.description = clean_description
    question_set.search_key = make_search_key(
        clean_title, clean_version, clean_description
    )
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        _check_duplicate(clean_title, clean_version, exclude_id=question_set.id)
        raise ServiceError(DUPLICATE_SET, field="version") from error
    return question_set


def publish_question_set(question_set):
    if question_set.status != DRAFT:
        raise ServiceError(NOT_DRAFT, field="status")
    active_questions = (
        db.session.query(Questions.id)
        .filter(
            Questions.question_set_id == question_set.id,
            Questions.is_active.is_(True),
        )
        .count()
    )
    if not active_questions:
        raise ServiceError(PUBLISH_NEEDS_QUESTION, field="questions")
    question_set.status = PUBLISHED
    question_set.published_at = utc_now_naive()
    db.session.commit()
    return question_set


def archive_question_set(question_set):
    if question_set.status == ARCHIVED:
        raise ServiceError(ALREADY_ARCHIVED, field="status")
    in_use = (
        db.session.query(ClassEvaluations.id)
        .filter(
            ClassEvaluations.question_set_id == question_set.id,
            # An evaluation that is not closed yet may still collect answers.
            ClassEvaluations.status == "OPEN",
        )
        .first()
    )
    if in_use is not None:
        raise ServiceError(IN_USE, field="status")
    question_set.status = ARCHIVED
    db.session.commit()
    return question_set


def add_question(question_set, *, text):
    _require_editable(question_set)
    clean_text = _clean_question_text(text)
    _check_duplicate_question(question_set.id, clean_text)
    highest = (
        db.session.query(func.max(Questions.display_order))
        .filter(Questions.question_set_id == question_set.id)
        .scalar()
    )
    question = Questions(
        question_set_id=question_set.id,
        text=clean_text,
        display_order=(highest or 0) + 1,
        is_active=True,
    )
    db.session.add(question)
    db.session.flush()
    db.session.add_all(
        [
            AnswerOptions(
                question_id=question.id,
                text=option_text,
                score=score,
                display_order=position,
            )
            for position, (option_text, score) in enumerate(DEFAULT_OPTIONS, start=1)
        ]
    )
    db.session.commit()
    return question


def update_question(question, *, text):
    _require_editable(_owner_set(question))
    clean_text = _clean_question_text(text)
    _check_duplicate_question(
        question.question_set_id, clean_text, exclude_id=question.id
    )
    question.text = clean_text
    db.session.commit()
    return question


def toggle_question(question):
    _require_editable(_owner_set(question))
    question.is_active = not question.is_active
    db.session.commit()
    return question


def move_question(question, *, direction):
    """Swap a question with its neighbour and renumber the set."""
    _require_editable(_owner_set(question))
    ordered = (
        db.session.query(Questions)
        .filter(Questions.question_set_id == question.question_set_id)
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )
    index = next(
        (position for position, item in enumerate(ordered) if item.id == question.id),
        None,
    )
    if index is None:
        return question
    target = index - 1 if direction == "up" else index + 1
    if not 0 <= target < len(ordered):
        return question
    ordered[index], ordered[target] = ordered[target], ordered[index]
    for position, item in enumerate(ordered, start=1):
        item.display_order = position
    db.session.commit()
    return question


def delete_question(question):
    """Remove a question from a draft set and renumber what is left."""
    _require_editable(_owner_set(question))
    question_set_id = question.question_set_id
    db.session.query(AnswerOptions).filter(
        AnswerOptions.question_id == question.id
    ).delete(synchronize_session=False)
    db.session.delete(question)
    db.session.flush()
    remaining = (
        db.session.query(Questions)
        .filter(Questions.question_set_id == question_set_id)
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )
    for position, item in enumerate(remaining, start=1):
        item.display_order = position
    db.session.commit()


def delete_question_set(question_set):
    """Delete a draft set together with its questions and fixed options.

    Published sets are locked instead of deleted, and a set that an evaluation
    already points at is refused even if somehow still a draft.
    """
    _require_editable(question_set)
    referenced = (
        db.session.query(ClassEvaluations.id)
        .filter(ClassEvaluations.question_set_id == question_set.id)
        .first()
    )
    if referenced is not None:
        raise ServiceError(SET_DELETE_IN_USE, field="question_set_id")
    question_ids = [
        question_id
        for (question_id,) in db.session.query(Questions.id)
        .filter(Questions.question_set_id == question_set.id)
        .all()
    ]
    if question_ids:
        db.session.query(AnswerOptions).filter(
            AnswerOptions.question_id.in_(question_ids)
        ).delete(synchronize_session=False)
        db.session.query(Questions).filter(
            Questions.question_set_id == question_set.id
        ).delete(synchronize_session=False)
    db.session.delete(question_set)
    db.session.commit()


def reject_option_edit(option):
    """Answer options are fixed; editing them is always refused."""
    raise ServiceError(FIXED_OPTIONS, field="options")


def list_question_sets(*, query="", status="", page=1, per_page=15):
    conditions = build_search_filters(query, QuestionSets.search_key)
    status = (status or "").upper()
    if status in STATUSES:
        conditions.append(QuestionSets.status == status)
    total = db.session.query(func.count(QuestionSets.id)).filter(*conditions).scalar()
    total = total or 0
    page = min(max(page, 1), max((total + per_page - 1) // per_page, 1))
    rows = (
        db.session.query(
            QuestionSets,
            _question_count_expression().label("question_count"),
            _evaluation_count_expression().label("evaluation_count"),
        )
        .filter(*conditions)
        .order_by(QuestionSets.created_at.desc(), QuestionSets.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return rows, total


def get_question_set(question_set_id):
    return db.session.get(QuestionSets, question_set_id)


def question_set_detail(question_set_id):
    """Return ``(question_set, [(question, options), ...])`` or ``None``."""
    question_set = db.session.get(QuestionSets, question_set_id)
    if question_set is None:
        return None
    questions = (
        db.session.query(Questions)
        .filter(Questions.question_set_id == question_set_id)
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )
    options = {}
    if questions:
        rows = (
            db.session.query(AnswerOptions)
            .filter(
                AnswerOptions.question_id.in_([question.id for question in questions])
            )
            .order_by(AnswerOptions.display_order.asc(), AnswerOptions.id.asc())
            .all()
        )
        for option in rows:
            options.setdefault(option.question_id, []).append(option)
    return question_set, [
        (question, options.get(question.id, [])) for question in questions
    ]


def question_options(question_id):
    """The fixed answer options of one question in display order."""
    return (
        db.session.query(AnswerOptions)
        .filter(AnswerOptions.question_id == question_id)
        .order_by(AnswerOptions.display_order.asc(), AnswerOptions.id.asc())
        .all()
    )


def question_payload(question):
    """JSON-friendly view of one question for the no-reload editor."""
    return {
        "id": question.id,
        "text": question.text,
        "is_active": bool(question.is_active),
        "display_order": question.display_order,
    }


def ordered_question_ids(question_set_id):
    """Question ids in their current display order (used to renumber the DOM)."""
    return [
        question_id
        for (question_id,) in db.session.query(Questions.id)
        .filter(Questions.question_set_id == question_set_id)
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    ]


def question_set_choices(*, include_id=None):
    """Published sets that can be attached to an evaluation."""
    query = db.session.query(QuestionSets)
    if include_id is None:
        query = query.filter(QuestionSets.status == PUBLISHED)
    else:
        query = query.filter(
            or_(QuestionSets.status == PUBLISHED, QuestionSets.id == include_id)
        )
    return query.order_by(
        QuestionSets.title.asc(), QuestionSets.version.asc(), QuestionSets.id.asc()
    ).all()


def published_count():
    return (
        db.session.query(QuestionSets.id)
        .filter(QuestionSets.status == PUBLISHED)
        .count()
    )
