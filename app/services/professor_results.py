"""View models for the professor result pages.

Every average, distribution, percentage, band and trend comes from
:mod:`app.services.scoring`; this module only loads the professor's own classes,
applies the live filters and shapes the rows, tiles and chart payloads the
templates render. No average is computed here, and no page of it can show a
number the engine hides: a row with ``visible`` false carries the short hidden
reason instead of a score.
"""

from sqlalchemy import func

from app.extensions import db
from app.models import ClassEvaluations, ClassOfferings, Courses, Professors, Semesters
from app.services import evaluations as evaluation_service
from app.services import scoring
from app.services import semesters as semester_service
from app.utils.search import build_search_filters

SEMESTER_ALL = "all"


def profile_for_user(user_id):
    """Professor profile of a signed-in account (``None`` for a bare account)."""
    return db.session.query(Professors).filter_by(user_id=user_id).first()


def semester_scope(raw):
    """``(semester_id, is_all)`` for the filter: default the active semester.

    An explicit id picks that semester, ``all`` opens every semester and no
    parameter (or an unknown id) falls back to the active semester.
    """
    text = (raw or "").strip()
    if text == SEMESTER_ALL:
        return None, True
    if text:
        try:
            return int(text), False
        except (TypeError, ValueError):
            return None, True
    semester = semester_service.active_semester()
    return (semester.id if semester else None), False


def _base_query(professor_id):
    return (
        db.session.query(ClassEvaluations, ClassOfferings, Courses, Semesters)
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Semesters, ClassOfferings.semester_id == Semesters.id)
        .filter(ClassOfferings.professor_id == professor_id)
    )


def class_rows(professor_id, *, semester_id=None, query="", now=None):
    """The professor's own class evaluations, one scoring row each."""
    statement = _base_query(professor_id)
    if semester_id is not None:
        statement = statement.filter(ClassOfferings.semester_id == semester_id)
    conditions = build_search_filters(
        query,
        Courses.search_key,
        func.lower(Courses.course_code),
        func.lower(ClassOfferings.class_code),
    )
    rows = (
        statement.filter(*conditions)
        .order_by(
            Semesters.start_date.desc(),
            Courses.name.asc(),
            ClassOfferings.class_code.asc(),
        )
        .all()
    )
    views = []
    for evaluation, offering, course, semester in rows:
        detail = scoring.class_result(evaluation, now=now)
        views.append(
            {
                "evaluation": evaluation,
                "offering": offering,
                "course": course,
                "semester": semester,
                "detail": detail,
                "state": detail["state"],
                "state_label": evaluation_service.state_label(detail["state"]),
                "state_badge": evaluation_service.state_badge(detail["state"]),
            }
        )
    return views


def _trend_chart(points):
    """Bar payload for «روند امتیاز در نیم‌سال‌ها»; only when two semesters exist."""
    if len(points) < 2:
        return None
    return {
        "labels": [point["semester_title"] for point in points],
        "values": [float(point["average"]) for point in points],
        "bands": [point["band_key"] for point in points],
        "texts": [
            f"{point['semester_title']}: {point['average']} ({point['band_label']})"
            for point in points
        ],
    }


def results_page(professor_id, *, semester_raw=None, query="", now=None):
    """Everything ``/professor/results`` renders, for one filter state."""
    semester_id, is_all = semester_scope(semester_raw)
    summary = scoring.professor_results(professor_id, semester_id=semester_id, now=now)
    # «همه نیم‌سال‌ها» has no single weighted score: only the list and the trend.
    show_score = not is_all and summary["score"] is not None
    rows = class_rows(professor_id, semester_id=semester_id, query=query, now=now)
    return {
        "rows": rows,
        "total": len(rows),
        "query": query,
        "semester_id": semester_id,
        "semester_filter": SEMESTER_ALL if is_all else (semester_id or ""),
        "semesters": summary["semesters"],
        "is_all": is_all,
        "summary": summary,
        "show_score": show_score,
        "eligible_classes": summary["eligible_classes"],
        "eligible_submissions": summary["total_submissions"],
        "trend": _trend_chart(summary["trend"]),
    }


def _charts(detail):
    """Chart payloads built from the engine's output; ``None`` while hidden."""
    if not detail["visible"]:
        return None
    return {
        "distribution": {
            "labels": [row["label"] for row in detail["distribution"]],
            "bands": [scoring.SCORE_BANDS[row["score"]] for row in detail["distribution"]],
            "counts": [row["count"] for row in detail["distribution"]],
            "percents": [row["percent"] for row in detail["distribution"]],
            "scores": [row["score"] for row in detail["distribution"]],
        },
        "questions": {
            "labels": [str(index + 1) for index in range(len(detail["questions"]))],
            "titles": [question["text"] for question in detail["questions"]],
            "values": [
                float(question["average"]) if question["average"] is not None else 0.0
                for question in detail["questions"]
            ],
            "bands": [question["band_key"] for question in detail["questions"]],
            "texts": [
                (
                    f"{question['text']}: {question['average']}"
                    f" ({question['band_label']})"
                    if question["average"] is not None
                    else question["text"]
                )
                for question in detail["questions"]
            ],
        },
    }


def class_page(professor_id, evaluation_id, *, now=None):
    """One class result page, or ``None`` when another professor owns it."""
    row = (
        _base_query(professor_id)
        .filter(ClassEvaluations.id == evaluation_id)
        .first()
    )
    if row is None:
        return None
    evaluation, offering, course, semester = row
    detail = scoring.class_result(evaluation, now=now)
    return {
        "evaluation": evaluation,
        "offering": offering,
        "course": course,
        "semester": semester,
        "detail": detail,
        "state": detail["state"],
        "state_label": evaluation_service.state_label(detail["state"]),
        "state_badge": evaluation_service.state_badge(detail["state"]),
        "charts": _charts(detail),
    }
