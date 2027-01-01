"""Administrator report pages: overview, professor comparison and class report.

Every page follows the shared live-list contract: the full page renders the
results fragment, and ``?partial=1`` returns only that fragment so the shared
live-search script can refresh it in place. All numbers come from
``app/services/scoring.py`` through ``app/services/reports.py``.
"""

from urllib.parse import urlencode

from flask import Blueprint, Response, abort, render_template, request

from app.auth import role_required
from app.services import reports as report_service
from app.services.page_nav import current_url


reports = Blueprint("reports", __name__, url_prefix="/admin/reports")


def _render(page_template, fragment_template, context):
    if request.args.get("partial") == "1":
        return render_template(fragment_template, **context)
    return render_template(page_template, **context)


def _export_query():
    """The current filter query string, for the «خروجی CSV» header link."""
    skip = {"partial", "next", "page"}
    pairs = [
        (key, value)
        for key, value in request.args.items(multi=True)
        if key not in skip and str(value).strip()
    ]
    return urlencode(pairs)


def _csv_response(payload):
    response = Response(payload["content"], content_type="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = payload["content_disposition"]
    return response


@reports.route("")
@role_required("ADMIN")
def overview():
    context = report_service.overview_page(
        semester_raw=request.args.get("semester"),
        department_raw=request.args.get("department"),
    )
    return _render(
        "admin/reports_overview.html",
        "components/reports_overview.html",
        context,
    )


@reports.route("/professors")
@role_required("ADMIN")
def professors():
    context = report_service.professors_page(
        semester_raw=request.args.get("semester"),
        department_raw=request.args.get("department"),
        query=request.args.get("q", ""),
        sort=request.args.get("sort", report_service.SORT_RANK),
    )
    context["export_query"] = _export_query()
    return _render(
        "admin/reports_professors.html",
        "components/reports_professors.html",
        context,
    )


@reports.route("/professors/<int:professor_id>")
@role_required("ADMIN")
def professor_detail(professor_id):
    context = report_service.professor_detail_page(
        professor_id, semester_raw=request.args.get("semester")
    )
    if context is None:
        abort(404)
    context["row_link_next"] = current_url()
    if request.args.get("partial") == "1":
        return render_template("components/professor_results.html", **context)
    return render_template("admin/report_professor_detail.html", **context)


@reports.route("/classes/<int:evaluation_id>")
@role_required("ADMIN")
def class_detail(evaluation_id):
    context = report_service.class_detail_page(evaluation_id)
    if context is None:
        abort(404)
    return render_template("admin/report_class_detail.html", **context)


@reports.route("/classes")
@role_required("ADMIN")
def classes():
    context = report_service.classes_page(
        semester_raw=request.args.get("semester"),
        department_raw=request.args.get("department"),
        query=request.args.get("q", ""),
        state=request.args.get("state", ""),
    )
    context["export_query"] = _export_query()
    return _render(
        "admin/reports_classes.html",
        "components/reports_classes.html",
        context,
    )


@reports.route("/professors.csv")
@role_required("ADMIN")
def professors_export():
    payload = report_service.professors_csv(
        semester_raw=request.args.get("semester"),
        department_raw=request.args.get("department"),
        query=request.args.get("q", ""),
        sort=request.args.get("sort", report_service.SORT_RANK),
    )
    return _csv_response(payload)


@reports.route("/classes.csv")
@role_required("ADMIN")
def classes_export():
    payload = report_service.classes_csv(
        semester_raw=request.args.get("semester"),
        department_raw=request.args.get("department"),
        query=request.args.get("q", ""),
        state=request.args.get("state", ""),
    )
    return _csv_response(payload)
