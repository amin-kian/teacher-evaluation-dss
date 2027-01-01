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
    Courses,
    Departments,
    EvaluationParticipation,
    EvaluationSubmissions,
    Professors,
    Questions,
    Semesters,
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

# A professor whose eligible responses are below this is flagged «نمونه کم»: the
# score is still shown, but the sample is too small to read as a ranking.
LOW_SAMPLE_RESPONSES = 10

# Short keys for the three reasons a class carries no number, used by counters
# such as the administrator overview.
REASON_OPEN = "open"
REASON_SCHEDULED = "scheduled"
REASON_FEW = "few"
REASON_LABELS = {
    REASON_OPEN: "ارزشیابی باز",
    REASON_SCHEDULED: "زمان‌بندی‌شده",
    REASON_FEW: f"کمتر از {MIN_RESULTS_SUBMISSIONS} پاسخ",
}
REASON_ORDER = (REASON_FEW, REASON_OPEN, REASON_SCHEDULED)

# Why a professor has no rank yet: no class of theirs is eligible in scope.
UNRANKED_REASON = (
    "در محدودهٔ انتخاب‌شده کلاس واجد شرایطی ندارد؛ نتیجهٔ هر کلاس پس از "
    f"بسته‌شدن ارزشیابی و با دست‌کم {MIN_RESULTS_SUBMISSIONS} پاسخ نمایش داده می‌شود."
)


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


def professor_score(
    professor_id, *, semester_id=None, department_id=None, now=None
) -> dict | None:
    """Weighted mean of a professor's visible class averages.

    Each visible class (``class_result(...)["visible"]`` with a non-``None``
    average) contributes its average weighted by its submission count, so a
    class below the threshold never moves the score. ``semester_id`` limits the
    calculation to one semester (``None``/``"all"`` keeps every semester) and
    ``department_id`` to the courses of one department, so a department filter
    recomputes the score from those classes only. Returns ``None`` when no
    class qualifies.
    """
    rows = _scope_rows(
        semester_id=semester_id,
        department_id=department_id,
        professor_id=professor_id,
    )
    classes = []
    pairs = []
    for evaluation, detail in _visible_classes(_details(rows, now=now)):
        submissions = detail["submissions"]
        pairs.append((detail["average"], submissions))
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
    weighted_total, weight = _weighted_totals(pairs)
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


# ---------------------------------------------------------------------------
# Cross-class aggregates: semester overview, professor ranking, report rows
# ---------------------------------------------------------------------------


def _semester_filter(semester_id):
    """``None`` for «all»/empty, otherwise the integer semester id."""
    if semester_id is None:
        return None
    if isinstance(semester_id, str):
        text = semester_id.strip()
        if not text or text.lower() == "all":
            return None
    try:
        return int(semester_id)
    except (TypeError, ValueError):
        return None


def _optional_id(value):
    """An optional integer filter: ``None`` for empty/all, else the id."""
    if value in (None, "", "all"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _scope_rows(*, semester_id=None, department_id=None, professor_id=None):
    """Evaluations in scope as ``(evaluation, offering, course, professor, semester)``.

    ``semester_id`` accepts an id, ``"all"`` or ``None``; ``department_id`` and
    ``professor_id`` narrow the scope further. The order is deterministic so
    every page and export lists the same rows in the same order.
    """
    query = (
        db.session.query(
            ClassEvaluations, ClassOfferings, Courses, Professors, Semesters
        )
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
    )
    semester = _semester_filter(semester_id)
    if semester is not None:
        query = query.filter(ClassOfferings.semester_id == semester)
    department = _optional_id(department_id)
    if department is not None:
        query = query.filter(Courses.department_id == department)
    professor = _optional_id(professor_id)
    if professor is not None:
        query = query.filter(ClassOfferings.professor_id == professor)
    return query.order_by(
        Semesters.start_date.desc(),
        Courses.name.asc(),
        ClassOfferings.class_code.asc(),
        ClassEvaluations.id.asc(),
    ).all()


def _hidden_key(detail) -> str | None:
    """Which of the three reasons keeps a class result hidden; ``None`` if visible."""
    if detail["visible"]:
        return None
    if detail["state"] == evaluation_service.SCHEDULED:
        return REASON_SCHEDULED
    if detail["state"] == evaluation_service.OPEN:
        return REASON_OPEN
    return REASON_FEW


def _details(rows, *, now=None):
    """Each scope row with its engine detail appended, scored exactly once."""
    return [
        (
            evaluation,
            offering,
            course,
            professor,
            semester,
            class_result(evaluation, now=now),
        )
        for evaluation, offering, course, professor, semester in rows
    ]


def _visible_classes(details):
    """``(evaluation, detail)`` pairs that may show numbers under the rule."""
    return [
        (row[0], row[5])
        for row in details
        if row[5]["visible"] and row[5]["average"] is not None
    ]


def _hidden_reasons(details) -> dict[str, int]:
    """Count the rows that carry no number, split by the three reasons."""
    counts = {key: 0 for key in REASON_ORDER}
    for row in details:
        key = _hidden_key(row[5])
        if key is not None:
            counts[key] += 1
    return counts


def _weighted_totals(pairs) -> tuple[Decimal, int]:
    """``(weighted_total, weight)`` of ``(average, submissions)`` pairs."""
    weighted_total = Decimal("0")
    weight = 0
    for average, submissions in pairs:
        weighted_total += average * submissions
        weight += submissions
    return weighted_total, weight


def _weighted_average(pairs) -> Decimal | None:
    """Weighted mean of ``(average, submissions)`` pairs, half-up; ``None`` if empty."""
    weighted_total, weight = _weighted_totals(pairs)
    if not weight:
        return None
    return (weighted_total / Decimal(weight)).quantize(QUANT, rounding=ROUND_HALF_UP)


def semester_overview(
    *, semester_id=None, department_id=None, professor_id=None, now=None
) -> dict:
    """Aggregate of every class in scope, split by the one visibility rule.

    The average is the weighted mean of the eligible class averages (each class
    weighted by its submissions, exactly like :func:`professor_score`); the
    distribution, the per-question averages and the per-department averages are
    summed from the eligible classes only, so no hidden answer can leak into an
    aggregate. ``hidden_by_reason`` counts the classes that carry no number and
    why, and ``participation_rate`` is the share of active enrollments of all
    evaluated classes that submitted (capped at 100). While nothing is eligible
    every number stays empty and ``visible`` is ``False``.
    """
    rows = _details(
        _scope_rows(
            semester_id=semester_id,
            department_id=department_id,
            professor_id=professor_id,
        ),
        now=now,
    )
    visible = _visible_classes(rows)

    counts = {score: 0 for score in SCORE_LABELS}
    questions: dict[int, dict] = {}
    department_pairs: dict[int, list] = {}
    for _evaluation, _offering, course, _professor, _semester, detail in rows:
        if not detail["visible"]:
            continue
        for row in detail["distribution"]:
            counts[row["score"]] += row["count"]
        for question in detail["questions"]:
            entry = questions.setdefault(
                question["id"], {"text": question["text"], "counts": {score: 0 for score in SCORE_LABELS}}
            )
            for row in question["distribution"]:
                entry["counts"][row["score"]] += row["count"]
        department_pairs.setdefault(course.department_id, []).append(
            (detail["average"], detail["submissions"])
        )

    distribution = _distribution_rows(counts)
    question_rows = []
    for question_id, entry in questions.items():
        rows_for_question = _distribution_rows(entry["counts"])
        mean = _mean(rows_for_question)
        band_key, band_label = band_of(mean)
        question_rows.append(
            {
                "id": question_id,
                "text": entry["text"],
                "average": mean,
                "count": sum(entry["counts"].values()),
                "band_key": band_key,
                "band_label": band_label,
                "band_badge": BAND_BADGES.get(band_key, ""),
                "distribution": rows_for_question,
            }
        )

    names = _department_names(department_pairs)
    department_rows = []
    for department_id_, pairs in department_pairs.items():
        mean = _weighted_average(pairs)
        band_key, band_label = band_of(mean)
        department_rows.append(
            {
                "department_id": department_id_,
                "name": names.get(department_id_, ""),
                "average": mean,
                "band_key": band_key,
                "band_label": band_label,
                "band_badge": BAND_BADGES.get(band_key, ""),
                "classes": len(pairs),
                "submissions": sum(submissions for _average, submissions in pairs),
            }
        )
    department_rows.sort(key=lambda row: (-row["average"], row["name"]))

    pairs = [(detail["average"], detail["submissions"]) for _, detail in visible]
    average = _weighted_average(pairs)
    band_key, band_label = band_of(average)
    submissions_total = sum(row[5]["submissions"] for row in rows)
    enrolled_total = sum(row[5]["enrolled"] for row in rows)
    return {
        "average": average,
        "band_key": band_key,
        "band_label": band_label,
        "band_badge": BAND_BADGES.get(band_key, ""),
        "visible": bool(visible),
        "eligible_classes": len(visible),
        "eligible_responses": sum(detail["submissions"] for _, detail in visible),
        "total_classes": len(rows),
        "hidden_classes": len(rows) - len(visible),
        "hidden_by_reason": _hidden_reasons(rows),
        "participation_rate": min(percent(submissions_total, enrolled_total), 100),
        "submissions_total": submissions_total,
        "enrolled_total": enrolled_total,
        "distribution": distribution,
        "questions": question_rows,
        "departments": department_rows,
    }


def _distribution_rows(counts) -> list[dict]:
    """The fixed four scale rows with counts and percentages of their own total."""
    total = sum(counts.values())
    return [
        {
            "score": score,
            "label": SCORE_LABELS[score],
            "count": counts[score],
            "percent": percent(counts[score], total),
        }
        for score in sorted(SCORE_LABELS)
    ]


def _department_names(department_ids) -> dict[int, str]:
    """``{department_id: name}`` for the departments referenced by a report."""
    if not department_ids:
        return {}
    rows = (
        db.session.query(Departments.id, Departments.name)
        .filter(Departments.id.in_(list(department_ids)))
        .all()
    )
    return {row.id: row.name for row in rows}



def professor_ranking(
    *, semester_id=None, department_id=None, professor_id=None, now=None
) -> list[dict]:
    """One row per professor who has at least one class in the filtered scope.

    A professor's score is the weighted mean of their eligible class averages in
    scope; with a department filter only the classes whose course belongs to
    that department count, so the score is recomputed instead of being filtered
    afterwards. Rows are ordered by the displayed score (two decimals)
    descending. Professors with the same displayed score share a rank
    (competition ranking: 1, 1, 3) and are ordered by more eligible responses
    first, then by name. A professor without an eligible class has no rank and
    no score, carries :data:`UNRANKED_REASON`, and comes last ordered by name.
    ``low_sample`` marks a professor with fewer than ``LOW_SAMPLE_RESPONSES``
    eligible responses.
    """
    rows = _details(
        _scope_rows(
            semester_id=semester_id,
            department_id=department_id,
            professor_id=professor_id,
        ),
        now=now,
    )
    by_professor: dict[int, dict] = {}
    for row in rows:
        by_professor.setdefault(row[3].id, {"professor": row[3], "rows": []})
        by_professor[row[3].id]["rows"].append(row)

    entries = []
    for entry in by_professor.values():
        professor = entry["professor"]
        class_rows = entry["rows"]
        visible = _visible_classes(class_rows)
        pairs = [(detail["average"], detail["submissions"]) for _, detail in visible]
        average = _weighted_average(pairs)
        band_key, band_label = band_of(average)
        responses = sum(detail["submissions"] for _, detail in visible)
        entries.append(
            {
                "professor_id": professor.id,
                "name": f"{professor.first_name} {professor.last_name}",
                "personnel_code": professor.personnel_code,
                "average": average,
                "band_key": band_key,
                "band_label": band_label,
                "band_badge": BAND_BADGES.get(band_key, ""),
                "eligible_classes": len(visible),
                "eligible_responses": responses,
                "total_classes": len(class_rows),
                "hidden_classes": len(class_rows) - len(visible),
                "hidden_by_reason": _hidden_reasons(class_rows),
                "low_sample": bool(visible) and responses < LOW_SAMPLE_RESPONSES,
                "rank": None,
                "reason": None if visible else UNRANKED_REASON,
            }
        )

    ranked = sorted(
        (row for row in entries if row["average"] is not None),
        key=lambda row: (-row["average"], -row["eligible_responses"], row["name"]),
    )
    previous = None
    position = 0
    for index, row in enumerate(ranked, start=1):
        # Same displayed score → same rank; the next distinct score takes its
        # own position, so 1, 1, 3 rather than 1, 1, 2.
        if row["average"] != previous:
            position = index
            previous = row["average"]
        row["rank"] = position

    unranked = sorted(
        (row for row in entries if row["average"] is None), key=lambda row: row["name"]
    )
    return ranked + unranked


def class_report_rows(
    *, semester_id=None, department_id=None, professor_id=None, now=None
) -> list[dict]:
    """One row per evaluation in scope for the administrator class report.

    A row that is eligible under the one visibility rule carries its average,
    band and participation percentage; a hidden row carries no number at all —
    only the three reason keys (:data:`REASON_FEW`, :data:`REASON_OPEN`,
    :data:`REASON_SCHEDULED`) and the standard reason text. Counts ``N`` and
    ``M`` (submissions and active students) are always present.
    """
    rows = _details(
        _scope_rows(
            semester_id=semester_id,
            department_id=department_id,
            professor_id=professor_id,
        ),
        now=now,
    )
    report = []
    for evaluation, offering, course, professor, semester, detail in rows:
        state = detail["state"]
        hidden_key = _hidden_key(detail)
        report.append(
            {
                "evaluation_id": evaluation.id,
                "class_offering_id": offering.id,
                "class_code": offering.class_code,
                "course_id": course.id,
                "course_name": course.name,
                "course_code": course.course_code,
                "department_id": course.department_id,
                "professor_id": professor.id,
                "professor_name": f"{professor.first_name} {professor.last_name}",
                "personnel_code": professor.personnel_code,
                "semester_id": semester.id,
                "semester_title": semester.title,
                "state": state,
                "state_label": evaluation_service.state_label(state),
                "state_badge": evaluation_service.state_badge(state),
                "visible": detail["visible"],
                "eligibility": "eligible" if detail["visible"] else hidden_key,
                "submissions": detail["submissions"],
                "enrolled": detail["enrolled"],
                "participation": detail["participation"],
                "average": detail["average"],
                "band_key": detail["band_key"],
                "band_label": detail["band_label"],
                "band_badge": detail["band_badge"],
                "hidden_key": hidden_key,
                "hidden_reason": detail["hidden_reason"],
                "hidden_summary": detail["hidden_summary"],
            }
        )
    return report



# ---------------------------------------------------------------------------
# Metric snapshot for the decision engine
# ---------------------------------------------------------------------------


def _lowest_question_average(detail) -> Decimal | None:
    """Lowest question average of a scored class result, or ``None``."""
    values = [
        question["average"]
        for question in detail["questions"]
        if question["average"] is not None
    ]
    return min(values) if values else None


def _previous_semester(semester):
    """The semester right before ``semester`` by start date, or ``None``."""
    if semester is None:
        return None
    return (
        db.session.query(Semesters)
        .filter(Semesters.start_date < semester.start_date)
        .order_by(Semesters.start_date.desc(), Semesters.id.desc())
        .first()
    )


def decision_metrics(semester_id, *, now=None) -> dict:
    """Decision-engine metrics for every professor and eligible class.

    Every value is built here from the same reads as the reports, so the
    decision page never computes a number of its own. Subjects without any
    eligible data are left out and counted in ``skipped_no_data``; the engine
    records the low-sample rule for professors, so a professor below
    ``LOW_SAMPLE_RESPONSES`` still appears (with ``low_sample`` true) and
    receives no rule evaluation. ``metrics`` values are Decimal/int/None.

    * professor participation is the share of active enrollments of the
      professor's **eligible** classes that took part (capped at 100), the same
      shape as the class participation percentage;
    * ``delta_vs_previous_semester`` is the current weighted score minus the
      previous semester's weighted score (``None`` when that semester has no
      eligible class for the professor);
    * ``lowest_question_average`` is the lowest question average among the
      subject's eligible classes.
    """
    semester = db.session.get(Semesters, int(semester_id))
    ranking = professor_ranking(semester_id=semester_id, now=now)
    details = _details(_scope_rows(semester_id=semester_id), now=now)
    previous = _previous_semester(semester)

    participants: dict[int, int] = {}
    enrolled: dict[int, int] = {}
    lowest: dict[int, Decimal] = {}
    for _evaluation, _offering, _course, professor, _semester, detail in details:
        if not (detail["visible"] and detail["average"] is not None):
            continue
        participants[professor.id] = participants.get(professor.id, 0) + detail[
            "participants"
        ]
        enrolled[professor.id] = enrolled.get(professor.id, 0) + detail["enrolled"]
        value = _lowest_question_average(detail)
        if value is not None:
            current = lowest.get(professor.id)
            if current is None or value < current:
                lowest[professor.id] = value

    professors = []
    skipped_professors = 0
    for row in ranking:
        if row["average"] is None:
            skipped_professors += 1
            continue
        delta = None
        if previous is not None:
            previous_score = professor_score(
                row["professor_id"], semester_id=previous.id, now=now
            )
            if previous_score and previous_score["average"] is not None:
                delta = (row["average"] - previous_score["average"]).quantize(
                    QUANT, rounding=ROUND_HALF_UP
                )
        attended = participants.get(row["professor_id"], 0)
        seats = enrolled.get(row["professor_id"], 0)
        rate = min(percent(attended, seats), 100) if seats else 0
        professors.append(
            {
                "professor_id": row["professor_id"],
                "name": row["name"],
                "metrics": {
                    "weighted_average": row["average"],
                    "participation_rate": rate,
                    "eligible_responses": row["eligible_responses"],
                    "delta_vs_previous_semester": delta,
                    "lowest_question_average": lowest.get(row["professor_id"]),
                },
                "low_sample": row["eligible_responses"] < LOW_SAMPLE_RESPONSES,
            }
        )

    classes = []
    skipped_classes = 0
    for evaluation, offering, course, professor, _semester, detail in details:
        if not (detail["visible"] and detail["average"] is not None):
            skipped_classes += 1
            continue
        classes.append(
            {
                "evaluation_id": evaluation.id,
                "professor_id": professor.id,
                "course_name": course.name,
                "class_code": offering.class_code,
                "professor_name": f"{professor.first_name} {professor.last_name}",
                "name": (
                    f"{course.name} · گروه {offering.class_code} · "
                    f"{professor.first_name} {professor.last_name}"
                ),
                "metrics": {
                    "average": detail["average"],
                    "participation_rate": detail["participation"],
                    "response_count": detail["submissions"],
                    "lowest_question_average": _lowest_question_average(detail),
                },
            }
        )
    return {
        "professors": professors,
        "classes": classes,
        "skipped_no_data": skipped_professors + skipped_classes,
        "skipped_professors": skipped_professors,
        "skipped_classes": skipped_classes,
    }
