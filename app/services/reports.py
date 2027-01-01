"""View models for the administrator report pages.

Every average, distribution, percentage, rank and band comes from
:mod:`app.services.scoring`; this module only reads the filters, shapes rows,
chart payloads and print summaries. No number is computed here, and no page or
export can show a number the scoring engine hides: a hidden class row carries
its state badge and the standard reason text instead of an average.
"""

import csv
import io
from datetime import date
from urllib.parse import quote

import jdatetime

from app.extensions import db
from app.models import (
    ClassOfferings,
    Courses,
    Departments,
    Professors,
    Semesters,
)
from app.services import evaluations as evaluation_service
from app.services import scoring
from app.services import semesters as semester_service
from app.utils.search import normalize_search

SEMESTER_ALL = "all"
SORT_RANK = "rank"

PROFESSOR_CSV_HEADERS = (
    "رتبه",
    "نام استاد",
    "کد پرسنلی",
    "امتیاز وزنی",
    "رده",
    "کلاس‌های واجد شرایط",
    "تعداد پاسخ‌ها",
    "نمونه کم",
    "وضعیت",
)
CLASS_CSV_HEADERS = (
    "درس",
    "کد درس",
    "گروه",
    "استاد",
    "نیم‌سال",
    "وضعیت ارزشیابی",
    "تعداد پاسخ‌ها",
    "تعداد دانشجویان",
    "درصد مشارکت",
    "میانگین",
    "رده",
    "توضیح",
)
SORT_NAME = "name"
SORT_RESPONSES = "responses"
SORT_OPTIONS = (
    (SORT_RANK, "رتبه"),
    (SORT_NAME, "نام استاد"),
    (SORT_RESPONSES, "تعداد پاسخ‌ها"),
)
SORT_LABELS = dict(SORT_OPTIONS)

STATE_ALL = ""
STATE_ELIGIBLE = "eligible"
STATE_OPTIONS = (
    (STATE_ELIGIBLE, "واجد شرایط"),
    (scoring.REASON_FEW, "پنهان (کمتر از 3 پاسخ)"),
    (scoring.REASON_OPEN, "ارزشیابی باز"),
    (scoring.REASON_SCHEDULED, "زمان‌بندی‌شده"),
)
STATE_LABELS = dict(STATE_OPTIONS)
STATE_KEYS = {key for key, _label in STATE_OPTIONS}

RANKING_EXPLANATION = (
    "رتبه‌بندی بر پایهٔ امتیاز وزنی با دو رقم اعشار است؛ امتیاز برابر رتبهٔ مشترک "
    "می‌گیرد (1، 1، 3) و در تساوی، پاسخ‌های بیشتر و سپس نام استاد ترتیب را تعیین "
    "می‌کند. استاد بدون کلاس واجد شرایط رتبه ندارد و در انتهای فهرست می‌آید."
)


def semester_scope(raw):
    """``(semester_id, is_all)`` for a report filter; default is the active one."""
    text = (raw or "").strip()
    if text == SEMESTER_ALL:
        return None, True
    if text:
        try:
            semester = db.session.get(Semesters, int(text))
        except (TypeError, ValueError):
            semester = None
        if semester is not None:
            return semester.id, False
    active = semester_service.active_semester()
    return (active.id if active else None), False


def department_scope(raw):
    """The integer department id of the filter, or ``None`` for «all»."""
    text = (raw or "").strip()
    if not text or text == "all":
        return None
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _semester_filter_value(semester_id, is_all):
    if is_all:
        return SEMESTER_ALL
    return str(semester_id) if semester_id is not None else ""


def _semester_title(semester_id, is_all):
    if is_all:
        return "همه نیم‌سال‌ها"
    if semester_id is None:
        return "همه نیم‌سال‌ها"
    semester = db.session.get(Semesters, semester_id)
    return semester.title if semester else "همه نیم‌سال‌ها"


def _department_label(department_id):
    if department_id is None:
        return "همه گروه‌ها"
    department = db.session.get(Departments, department_id)
    return department.name if department else "همه گروه‌ها"


def departments():
    """Every department, for the report filter select (old data included)."""
    return (
        db.session.query(Departments)
        .order_by(Departments.name.asc(), Departments.id.asc())
        .all()
    )


def _filters_text(items):
    """Applied filters as ``(label, value)`` pairs for the print header."""
    return [(label, value) for label, value in items if value]


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


def _distribution_chart(distribution):
    return {
        "labels": [row["label"] for row in distribution],
        "bands": [scoring.SCORE_BANDS[row["score"]] for row in distribution],
        "counts": [row["count"] for row in distribution],
        "percents": [row["percent"] for row in distribution],
        "scores": [row["score"] for row in distribution],
    }


def _departments_chart(departments_rows):
    if not departments_rows:
        return None
    return {
        "labels": [row["name"] for row in departments_rows],
        "titles": [row["name"] for row in departments_rows],
        "values": [float(row["average"]) for row in departments_rows],
        "bands": [row["band_key"] for row in departments_rows],
        "texts": [
            f"{row['name']}: {row['average']} ({row['band_label']})"
            for row in departments_rows
        ],
    }


def _weakest_chart(questions):
    """The five questions with the lowest average, as a bar payload."""
    ranked = sorted(
        (question for question in questions if question["average"] is not None),
        key=lambda question: (question["average"], question["number"]),
    )[:5]
    if not ranked:
        return None
    return {
        "labels": [str(question["number"]) for question in ranked],
        "titles": [question["text"] for question in ranked],
        "values": [float(question["average"]) for question in ranked],
        "bands": [question["band_key"] for question in ranked],
        "texts": [
            f"{question['text']}: {question['average']} ({question['band_label']})"
            for question in ranked
        ],
    }


def overview_page(*, semester_raw=None, department_raw=None, now=None):
    """Everything ``/admin/reports`` renders for one filter state."""
    semester_id, is_all = semester_scope(semester_raw)
    department_id = department_scope(department_raw)
    overview = scoring.semester_overview(
        semester_id=semester_id,
        department_id=department_id,
        now=now,
    )
    questions = [
        {**question, "number": index + 1}
        for index, question in enumerate(overview["questions"])
    ]
    breakdown = [
        {
            "key": key,
            "label": scoring.REASON_LABELS[key],
            "count": overview["hidden_by_reason"][key],
        }
        for key in scoring.REASON_ORDER
        if overview["hidden_by_reason"].get(key)
    ]
    return {
        "overview": overview,
        "questions": questions,
        "breakdown": breakdown,
        "semesters": semester_service.all_semesters(),
        "departments": departments(),
        "semester_filter": _semester_filter_value(semester_id, is_all),
        "department_filter": str(department_id) if department_id else "",
        "has_evaluations": overview["total_classes"] > 0,
        "distribution_chart": _distribution_chart(overview["distribution"])
        if overview["visible"]
        else None,
        "departments_chart": _departments_chart(overview["departments"])
        if overview["visible"]
        else None,
        "weakest_chart": _weakest_chart(questions) if overview["visible"] else None,
        "print_filters": _filters_text(
            [
                ("نیم‌سال", _semester_title(semester_id, is_all)),
                ("گروه آموزشی", _department_label(department_id)),
            ]
        ),
    }


# ---------------------------------------------------------------------------
# Professor comparison
# ---------------------------------------------------------------------------


def _matches(query_tokens, *parts):
    if not query_tokens:
        return True
    haystack = normalize_search(" ".join(str(part or "") for part in parts))
    return all(token in haystack for token in query_tokens)


def _ranking_chart(rows):
    """Top 15 weighted scores; labels are rank numbers, names live in the tooltip."""
    top = sorted(
        (row for row in rows if row["average"] is not None),
        key=lambda row: (row["rank"], -row["eligible_responses"], row["name"]),
    )[:15]
    if not top:
        return None
    return {
        "labels": [str(row["rank"]) for row in top],
        "titles": [row["name"] for row in top],
        "values": [float(row["average"]) for row in top],
        "texts": [
            f"{row['rank']}. {row['name']}: {row['average']} ({row['band_label']})"
            for row in top
        ],
    }


def professors_page(
    *, semester_raw=None, department_raw=None, query="", sort="rank", now=None
):
    """Everything ``/admin/reports/professors`` renders for one filter state."""
    semester_id, is_all = semester_scope(semester_raw)
    department_id = department_scope(department_raw)
    sort = sort if sort in SORT_LABELS else SORT_RANK
    query = (query or "").strip()
    tokens = normalize_search(query).split(" ") if query else []
    tokens = [token for token in tokens if token]

    rows = scoring.professor_ranking(
        semester_id=semester_id,
        department_id=department_id,
        now=now,
    )
    rows = [
        row
        for row in rows
        if _matches(tokens, row["name"], row["personnel_code"])
    ]
    if sort == SORT_NAME:
        rows.sort(key=lambda row: (row["name"], row["professor_id"]))
    elif sort == SORT_RESPONSES:
        rows.sort(
            key=lambda row: (
                -row["eligible_responses"],
                row["rank"] if row["rank"] is not None else 10**9,
                row["name"],
            )
        )
    return {
        "rows": rows,
        "total": len(rows),
        "query": query,
        "sort": sort,
        "sort_options": SORT_OPTIONS,
        "semesters": semester_service.all_semesters(),
        "departments": departments(),
        "semester_filter": _semester_filter_value(semester_id, is_all),
        "department_filter": str(department_id) if department_id else "",
        "ranking_chart": _ranking_chart(rows),
        "ranking_explanation": RANKING_EXPLANATION,
        "print_filters": _filters_text(
            [
                ("نیم‌سال", _semester_title(semester_id, is_all)),
                ("گروه آموزشی", _department_label(department_id)),
                ("جست‌وجو", query),
                ("ترتیب", SORT_LABELS[sort]),
            ]
        ),
    }


# ---------------------------------------------------------------------------
# Class report
# ---------------------------------------------------------------------------


def _csv_safe(value):
    """Neutralise spreadsheet formulas in a text cell.

    A cell starting with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return
    is prefixed with one single quote so Excel shows it as text.
    """
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _csv_number(value):
    """Two-decimal score with a dot, English digits; ``None`` stays empty."""
    if value is None:
        return ""
    return format(value, ".2f")


def _csv_int(value):
    return "" if value is None else str(int(value))


def _csv_bytes(header, rows):
    """CSV text as UTF-8 with BOM and CRLF line endings."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


def _export_payload(header, rows, ascii_stem, persian_stem):
    today = jdatetime.date.fromgregorian(date=date.today()).strftime("%Y%m%d")
    ascii_name = f"{ascii_stem}-{today}.csv"
    persian_name = f"{persian_stem}-{today}.csv"
    return {
        "content": _csv_bytes(header, rows),
        "ascii_filename": ascii_name,
        "utf8_filename": persian_name,
        "content_disposition": (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(persian_name, safe='')}"
        ),
    }


def professors_csv(
    *, semester_raw=None, department_raw=None, query="", sort="rank", now=None
):
    """Professors report as CSV, honouring the exact page filters and order."""
    page = professors_page(
        semester_raw=semester_raw,
        department_raw=department_raw,
        query=query,
        sort=sort,
        now=now,
    )
    rows = []
    for row in page["rows"]:
        ranked = row["average"] is not None
        rows.append(
            [
                _csv_int(row["rank"]) if ranked else "",
                _csv_safe(row["name"]),
                _csv_safe(row["personnel_code"]),
                _csv_number(row["average"]) if ranked else "",
                _csv_safe(row["band_label"]) if ranked else "",
                _csv_int(row["eligible_classes"]),
                _csv_int(row["eligible_responses"]),
                "بله" if row["low_sample"] else "خیر",
                _csv_safe(row["reason"]) if row["reason"] else "",
            ]
        )
    return _export_payload(
        PROFESSOR_CSV_HEADERS,
        rows,
        "professors-report",
        "گزارش-مقایسه-اساتید",
    )


def classes_csv(
    *, semester_raw=None, department_raw=None, query="", state="", now=None
):
    """Class report as CSV, honouring the exact page filters and order."""
    page = classes_page(
        semester_raw=semester_raw,
        department_raw=department_raw,
        query=query,
        state=state,
        now=now,
    )
    rows = []
    for row in page["rows"]:
        visible = row["visible"]
        rows.append(
            [
                _csv_safe(row["course_name"]),
                _csv_safe(row["course_code"]),
                _csv_safe(row["class_code"]),
                _csv_safe(row["professor_name"]),
                _csv_safe(row["semester_title"]),
                _csv_safe(row["state_label"]),
                _csv_int(row["submissions"]),
                _csv_int(row["enrolled"]),
                _csv_int(row["participation"]) if visible else "",
                _csv_number(row["average"]) if visible else "",
                _csv_safe(row["band_label"]) if visible else "",
                "" if visible else _csv_safe(row["hidden_reason"]),
            ]
        )
    return _export_payload(
        CLASS_CSV_HEADERS,
        rows,
        "classes-report",
        "گزارش-کلاس‌ها",
    )


def class_rows(
    *,
    semester_id=None,
    department_id=None,
    professor_id=None,
    query="",
    state="",
    now=None,
):
    """Filtered class report rows shared by the list page and its CSV export."""
    state = state if state in STATE_KEYS else STATE_ALL
    query = (query or "").strip()
    tokens = [token for token in normalize_search(query).split(" ") if token]
    rows = scoring.class_report_rows(
        semester_id=semester_id,
        department_id=department_id,
        professor_id=professor_id,
        now=now,
    )
    result = []
    for row in rows:
        if state == STATE_ELIGIBLE and not row["visible"]:
            continue
        if state and state != STATE_ELIGIBLE and row["eligibility"] != state:
            continue
        if not _matches(
            tokens,
            row["course_name"],
            row["course_code"],
            row["professor_name"],
            row["class_code"],
        ):
            continue
        result.append(row)
    return result


def professor_detail_page(professor_id, *, semester_raw=None, now=None):
    """Everything the administrator professor report renders for one filter.

    It reuses the professor result view models (same summary, trend chart and
    class rows) so the administrator and the professor read the same partials.
    """
    from app.services import decisions as decision_service
    from app.services import professor_results as professor_results_service

    professor = db.session.get(Professors, professor_id)
    if professor is None:
        return None
    semester_id, is_all = semester_scope(semester_raw)
    summary = scoring.professor_results(
        professor_id, semester_id=semester_id, now=now
    )
    show_score = not is_all and summary["score"] is not None
    rows = professor_results_service.class_rows(
        professor_id, semester_id=semester_id, now=now
    )
    return {
        "professor": professor,
        "professor_name": f"{professor.first_name} {professor.last_name}",
        "personnel_code": professor.personnel_code,
        "rows": rows,
        "total": len(rows),
        "query": "",
        "semester_id": semester_id,
        "semester_filter": _semester_filter_value(semester_id, is_all),
        "semesters": summary["semesters"],
        "is_all": is_all,
        "summary": summary,
        "show_score": show_score,
        "eligible_classes": summary["eligible_classes"],
        "eligible_submissions": summary["total_submissions"],
        "trend": professor_results_service._trend_chart(summary["trend"]),
        "row_link_endpoint": "reports.class_detail",
        "latest_decision": decision_service.latest_log_for_professor(professor_id),
        "print_filters": _filters_text(
            [("نیم‌سال", _semester_title(semester_id, is_all))]
        ),
    }


def class_detail_page(evaluation_id, *, now=None):
    """One class result for the administrator, or ``None`` for an unknown id."""
    from app.services import decisions as decision_service
    from app.services import professor_results as professor_results_service

    evaluation = evaluation_service.get_evaluation(evaluation_id)
    if evaluation is None:
        return None
    offering = db.session.get(ClassOfferings, evaluation.class_offering_id)
    if offering is None:
        return None
    course = db.session.get(Courses, offering.course_id)
    professor = db.session.get(Professors, offering.professor_id)
    semester = db.session.get(Semesters, offering.semester_id)
    if course is None or professor is None or semester is None:
        return None
    detail = scoring.class_result(evaluation, now=now)
    return {
        "evaluation": evaluation,
        "offering": offering,
        "course": course,
        "professor": professor,
        "professor_name": f"{professor.first_name} {professor.last_name}",
        "semester": semester,
        "detail": detail,
        "state": detail["state"],
        "state_label": evaluation_service.state_label(detail["state"]),
        "state_badge": evaluation_service.state_badge(detail["state"]),
        "charts": professor_results_service._charts(detail),
        "question_count": len(detail["questions"]),
        "latest_decision": decision_service.latest_log_for_class(evaluation_id),
        "print_filters": _filters_text(
            [
                ("درس", course.name),
                ("گروه", offering.class_code),
                ("استاد", f"{professor.first_name} {professor.last_name}"),
                ("نیم‌سال", semester.title),
                ("وضعیت", evaluation_service.state_label(detail["state"])),
            ]
        ),
    }


def classes_page(
    *, semester_raw=None, department_raw=None, query="", state="", now=None
):
    """Everything ``/admin/reports/classes`` renders for one filter state."""
    semester_id, is_all = semester_scope(semester_raw)
    department_id = department_scope(department_raw)
    state = state if state in STATE_KEYS else STATE_ALL
    query = (query or "").strip()
    rows = class_rows(
        semester_id=semester_id,
        department_id=department_id,
        query=query,
        state=state,
        now=now,
    )
    return {
        "rows": rows,
        "total": len(rows),
        "query": query,
        "state_filter": state,
        "state_options": STATE_OPTIONS,
        "state_labels": STATE_LABELS,
        "semesters": semester_service.all_semesters(),
        "departments": departments(),
        "semester_filter": _semester_filter_value(semester_id, is_all),
        "department_filter": str(department_id) if department_id else "",
        "print_filters": _filters_text(
            [
                ("نیم‌سال", _semester_title(semester_id, is_all)),
                ("گروه آموزشی", _department_label(department_id)),
                ("وضعیت", STATE_LABELS.get(state, "همه") if state else "همه"),
                ("جست‌وجو", query),
            ]
        ),
    }
