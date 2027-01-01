"""Scoring engine for class evaluations and professor scores.

This module turns the raw, anonymous answer rows into the numbers the result
panels show. It reads the same data as :func:`app.services.evaluations.results`
but computes every average from the raw ``answer_options.score`` values with
:class:`decimal.Decimal` and ``ROUND_HALF_UP``, so the displayed value is
deterministic (``2.675 → 2.68``, ``3.445 → 3.45``) instead of inheriting the
banker's rounding of a Python float.

Rules (see SPEC.md «Evaluations and scoring»):

* The scale is fixed: weak = 1, average = 2, good = 3, excellent = 4.
* Every question has equal weight, so the class average is the mean score of
  all answers (each complete sheet answers every active question once).
* A class result is only shown once the evaluation is ``CLOSED`` (effective
  state) **and** has at least ``MIN_RESULTS_SUBMISSIONS`` (3) anonymous
  submissions — the same rule for every role. Before that the payload carries no
  number at all and ``hidden_reason`` explains why.
* A professor's score is the weighted mean of the visible class averages, each
  class weighted by its number of submissions.

Bands (a boundary belongs to the upper band, so 3.24 is خوب and 3.25 is عالی):
weak < 1.75 ≤ average < 2.5 ≤ good < 3.25 ≤ excellent.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func

from app.extensions import db
from app.models import (
    AnswerOptions,
    Answers,
    ClassEvaluations,
    ClassOfferings,
    EvaluationParticipation,
    EvaluationSubmissions,
    Questions,
)
from app.services import evaluations as evaluation_service
from app.services.classes import active_student_count
from app.services.evaluations import MIN_RESULTS_SUBMISSIONS

QUANT = Decimal("0.01")

BAND_WEAK = Decimal("1.75")
BAND_AVERAGE = Decimal("2.5")
BAND_EXCELLENT = Decimal("3.25")

BAND_LABELS = {
    "weak": "ضعیف",
    "average": "متوسط",
    "good": "خوب",
    "excellent": "عالی",
}

# Badge variant of each band, so a score and its band read the same everywhere.
BAND_BADGES = {
    "weak": "REJECTED",
    "average": "PENDING",
    "good": "ACTIVE",
    "excellent": "ACTIVE",
}

# The two reasons a result is still hidden before its window has ended. The third
# one — «fewer than 3 submissions» — is built with the count in
# :func:`_hidden_reason`.
HIDDEN_SCHEDULED = (
    "این ارزشیابی هنوز آغاز نشده است؛ نتایج پس از پایان مهلت پاسخ‌دهی نمایش داده می‌شود."
)
HIDDEN_OPEN = (
    "این ارزشیابی هنوز باز است؛ نتایج پس از پایان مهلت پاسخ‌دهی نمایش داده می‌شود."
)
# The same three reasons in one short line, for a list row.
HIDDEN_SUMMARY_SCHEDULED = "هنوز آغاز نشده است"
HIDDEN_SUMMARY_OPEN = "نتایج پس از پایان مهلت نمایش داده می‌شود"

# The four-point scale is fixed; every distribution always lists all four rows.
SCORE_LABELS = {1: "ضعیف", 2: "متوسط", 3: "خوب", 4: "عالی"}
# Band of each scale value, so a chart can colour a bar by the band it is in.
SCORE_BANDS = {1: "weak", 2: "average", 3: "good", 4: "excellent"}


def round_score(value) -> Decimal | None:
    """Round an average to two decimals, half-up; ``None`` stays ``None``."""
    if value is None:
        return None
    return Decimal(str(value)).quantize(QUANT, rounding=ROUND_HALF_UP)


def percent(count: int, total: int) -> int:
    """Whole-number percentage, rounded half-up; ``0`` when the total is 0."""
    if not total:
        return 0
    value = Decimal(count) / Decimal(total) * Decimal("100")
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def band_of(average) -> tuple[str, str]:
    """Return ``(key, label)`` for an average; ``("", "")`` when it is missing."""
    if average is None:
        return "", ""
    value = round_score(average)
    if value >= BAND_EXCELLENT:
        return "excellent", BAND_LABELS["excellent"]
    if value >= BAND_AVERAGE:
        return "good", BAND_LABELS["good"]
    if value >= BAND_WEAK:
        return "average", BAND_LABELS["average"]
    return "weak", BAND_LABELS["weak"]


# ---------------------------------------------------------------------------
# Raw reads: questions, options and answer counts of one evaluation
# ---------------------------------------------------------------------------


def _question_rows(question_set_id):
    """Active questions of one set, in display order."""
    return (
        db.session.query(Questions.id, Questions.text)
        .filter(
            Questions.question_set_id == question_set_id,
            Questions.is_active.is_(True),
        )
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )


def _option_scores(question_set_id) -> dict[int, tuple]:
    """``{option_id: (question_id, score)}`` for the set's active questions."""
    rows = (
        db.session.query(
            AnswerOptions.id, AnswerOptions.question_id, AnswerOptions.score
        )
        .join(Questions, AnswerOptions.question_id == Questions.id)
        .filter(
            Questions.question_set_id == question_set_id,
            Questions.is_active.is_(True),
        )
        .all()
    )
    return {row.id: (row.question_id, int(row.score)) for row in rows}


def _answer_counts(evaluation_id, option_scores) -> dict[int, int]:
    """Count chosen answers per option id inside one evaluation."""
    counts = {option_id: 0 for option_id in option_scores}
    rows = (
        db.session.query(AnswerOptions.id, func.count(Answers.id))
        .join(Answers, Answers.answer_option_id == AnswerOptions.id)
        .join(
            EvaluationSubmissions, Answers.submission_id == EvaluationSubmissions.id
        )
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation_id)
        .group_by(AnswerOptions.id)
        .all()
    )
    for option_id, count in rows:
        if option_id in counts:
            counts[option_id] = int(count or 0)
    return counts


def _distribution(option_scores, counts, question_id=None) -> list[dict]:
    """Distribution over the fixed four scores (weak → excellent).

    Counts the answers overall, or only those of ``question_id`` when given.
    Percent is of the answers in the same scope."""
    buckets = {score: 0 for score in SCORE_LABELS}
    for option_id, (owner_id, score) in option_scores.items():
        if question_id is not None and owner_id != question_id:
            continue
        buckets[score] += counts.get(option_id, 0)
    total = sum(buckets.values())
    return [
        {
            "score": score,
            "label": SCORE_LABELS[score],
            "count": buckets[score],
            "percent": percent(buckets[score], total),
        }
        for score in sorted(SCORE_LABELS)
    ]


def _mean(distribution) -> Decimal | None:
    """Mean score of a distribution, or ``None`` when it holds no answers."""
    total = sum(row["count"] for row in distribution)
    if not total:
        return None
    weighted = sum(Decimal(row["score"]) * row["count"] for row in distribution)
    return (weighted / Decimal(total)).quantize(QUANT, rounding=ROUND_HALF_UP)


def _submission_count(evaluation_id) -> int:
    return (
        db.session.query(func.count(EvaluationSubmissions.id))
        .filter(EvaluationSubmissions.class_evaluation_id == evaluation_id)
        .scalar()
        or 0
    )


def _participant_count(evaluation_id) -> int:
    return (
        db.session.query(func.count(EvaluationParticipation.id))
        .filter(EvaluationParticipation.class_evaluation_id == evaluation_id)
        .scalar()
        or 0
    )


# ---------------------------------------------------------------------------
# Class result
# ---------------------------------------------------------------------------


def _zero_distribution(distribution) -> list[dict]:
    """The same four rows with no counts: the shape stays, the numbers go."""
    return [
        {**row, "count": 0, "percent": 0}
        for row in distribution
    ]


def class_result(evaluation, *, now=None) -> dict:
    """Full scoring view of one class evaluation.

    Returns the effective state, submission/participant counts, the overall
    average with its band and distribution, one row per active question with
    its own average, band, count and distribution, and the participation
    percentage (participants ÷ active students, capped at 100).

    ``visible`` is ``True`` only once the evaluation is ``CLOSED`` (effective
    state) **and** has at least ``MIN_RESULTS_SUBMISSIONS`` submissions — the
    same rule for every role, the administrator included. Until then no number
    leaves this function: the averages stay ``None``, the counts and
    percentages stay ``0`` and ``hidden_reason`` carries the message that
    explains why (not started, still open, or fewer than three answers). The
    counts ``submissions``, ``participants`` and ``enrolled`` are always
    available, so «N از M دانشجو» can be shown at any time.
    """
    question_set_id = evaluation.question_set_id
    option_scores = _option_scores(question_set_id)
    counts = _answer_counts(evaluation.id, option_scores)

    submissions = _submission_count(evaluation.id)
    participants = _participant_count(evaluation.id)
    state = evaluation_service.effective_state(evaluation, now)
    visible = state == evaluation_service.CLOSED and submissions >= MIN_RESULTS_SUBMISSIONS

    overall_distribution = _distribution(option_scores, counts)
    overall = _mean(overall_distribution)

    questions = []
    for question in _question_rows(question_set_id):
        distribution = _distribution(option_scores, counts, question.id)
        questions.append(
            {
                "id": question.id,
                "text": question.text,
                "average": _mean(distribution),
                "count": sum(row["count"] for row in distribution),
                "band_key": "",
                "band_label": "",
                "distribution": distribution,
            }
        )

    enrolled = active_student_count(evaluation.class_offering_id)
    participation = min(percent(participants, enrolled), 100)

    if not visible:
        overall = None
        participation = None
        overall_distribution = _zero_distribution(overall_distribution)
        for row in questions:
            row["average"] = None
            row["count"] = 0
            row["band_key"] = ""
            row["band_label"] = ""
            row["distribution"] = _zero_distribution(row["distribution"])

    band_key, band_label = band_of(overall)
    for row in questions:
        row["band_key"], row["band_label"] = band_of(row["average"])

    return {
        "evaluation": evaluation,
        "state": state,
        "submissions": submissions,
        "participants": participants,
        "enrolled": enrolled,
        "participation": participation,
        "minimum": MIN_RESULTS_SUBMISSIONS,
        "visible": visible,
        "average": overall,
        "band_key": band_key,
        "band_label": band_label,
        "band_badge": BAND_BADGES.get(band_key, ""),
        "hidden_reason": None if visible else _hidden_reason(state, submissions),
        "hidden_summary": None if visible else _hidden_summary(state, submissions),
        "questions": questions,
        "distribution": overall_distribution,
    }


def _hidden_reason(state, submissions: int) -> str:
    """Why no number is shown yet: not started, still open, or too few answers."""
    if state == evaluation_service.SCHEDULED:
        return HIDDEN_SCHEDULED
    if state == evaluation_service.OPEN:
        return HIDDEN_OPEN
    return (
        f"نتایج تنها پس از ثبت حداقل {MIN_RESULTS_SUBMISSIONS} پاسخ نمایش داده می‌شود. "
        f"اکنون {submissions} پاسخ ثبت شده است."
    )


def _hidden_summary(state, submissions: int) -> str:
    """The same three reasons in one line, for a list row."""
    if state == evaluation_service.SCHEDULED:
        return HIDDEN_SUMMARY_SCHEDULED
    if state == evaluation_service.OPEN:
        return HIDDEN_SUMMARY_OPEN
    return f"دست‌کم {MIN_RESULTS_SUBMISSIONS} پاسخ لازم است (اکنون {submissions})"


# ---------------------------------------------------------------------------
# Professor score: weighted mean of the visible class averages
# ---------------------------------------------------------------------------


def professor_score(professor_id, *, semester_id=None, now=None) -> dict | None:
    """Weighted mean of a professor's visible class averages.

    Each visible class (``class_result(...)["visible"]`` with a non-``None``
    average) contributes its average weighted by its submission count, so a
    class below the threshold never moves the score. ``semester_id`` limits the
    calculation to one semester. Returns ``None`` when no class qualifies.
    """
    query = (
        db.session.query(ClassEvaluations.id)
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .filter(ClassOfferings.professor_id == professor_id)
    )
    if semester_id is not None:
        query = query.filter(ClassOfferings.semester_id == semester_id)

    weighted_total = Decimal("0")
    weight = 0
    classes = []
    for (evaluation_id,) in query.order_by(ClassEvaluations.id.asc()).all():
        evaluation = db.session.get(ClassEvaluations, evaluation_id)
        detail = class_result(evaluation, now=now)
        if not detail["visible"] or detail["average"] is None:
            continue
        submissions = detail["submissions"]
        weighted_total += detail["average"] * submissions
        weight += submissions
        classes.append(
            {
                "evaluation_id": evaluation.id,
                "offering_id": evaluation.class_offering_id,
                "average": detail["average"],
                "band_key": detail["band_key"],
                "band_label": detail["band_label"],
                "submissions": submissions,
            }
        )
    if not weight:
        return None
    average = (weighted_total / Decimal(weight)).quantize(
        QUANT, rounding=ROUND_HALF_UP
    )
    band_key, band_label = band_of(average)
    return {
        "average": average,
        "band_key": band_key,
        "band_label": band_label,
        "band_badge": BAND_BADGES.get(band_key, ""),
        "weighted_total": weighted_total,
        "weight": weight,
        "classes": classes,
    }


def professor_results(professor_id, *, semester_id=None, now=None) -> dict:
    """Scoring summary of a professor for one semester or for every semester.

    ``trend`` holds one point per semester that has at least two visible
    classes, so a single class cannot draw a misleading trend line. The
    returned ``semesters`` list is reused by callers that render a filter.
    """
    from app.services import semesters as semester_service

    semesters = semester_service.all_semesters()
    score = professor_score(professor_id, semester_id=semester_id, now=now)

    trend = []
    for semester in semesters:
        snapshot = professor_score(professor_id, semester_id=semester.id, now=now)
        if snapshot and len(snapshot["classes"]) >= 2:
            trend.append(
                {
                    "semester_id": semester.id,
                    "semester_title": semester.title,
                    "average": snapshot["average"],
                    "band_key": snapshot["band_key"],
                    "band_label": snapshot["band_label"],
                }
            )

    return {
        "score": score,
        "average": score["average"] if score else None,
        "band_key": score["band_key"] if score else "",
        "band_label": score["band_label"] if score else "",
        "classes": score["classes"] if score else [],
        "eligible_classes": len(score["classes"]) if score else 0,
        "total_submissions": score["weight"] if score else 0,
        "trend": trend,
        "semesters": semesters,
    }
