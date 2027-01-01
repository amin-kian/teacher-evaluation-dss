"""Administrator «تصمیم‌یار» pages: recommendation list, rule pages and simulation.

Rules are created and edited through ordinary form posts; the rule list and the
recommendation list follow the shared live-list contract (``?partial=1``
returns only the results fragment). The live simulation is read-only: it never
creates a rule, a run or a recommendation log.
"""

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.auth import role_required
from app.extensions import db
from app.models import Semesters
from app.services import decisions as decision_service
from app.services import scoring
from app.services import semesters as semester_service
from app.services.errors import ServiceError
from app.services.page_nav import current_url, safe_next_url

decisions = Blueprint("decisions", __name__, url_prefix="/admin/decisions")

SCOPE_OPTIONS = [("", "همه")] + [
    (key, decision_service.SCOPE_LABELS[key]) for key in decision_service.SCOPES
]
LEVEL_OPTIONS = [("", "همه")] + [
    (key, decision_service.LEVEL_LABELS[key]) for key in decision_service.RULE_LEVELS
]
STATUS_OPTIONS = [
    ("", "همه"),
    ("active", "فعال"),
    ("inactive", "غیرفعال"),
]
SUBJECT_OPTIONS = [
    ("", "همه"),
    (decision_service.SCOPE_PROFESSOR, "اساتید"),
    (decision_service.SCOPE_CLASS, "کلاس‌ها"),
]
REVIEW_FILTER_OPTIONS = [("", "همه")] + [
    (key, decision_service.REVIEW_LABELS[key])
    for key in (
        decision_service.REVIEW_ACCEPTED,
        decision_service.REVIEW_DISMISSED,
        decision_service.REVIEW_PENDING,
    )
]


# ---------------------------------------------------------------------------
# «پیشنهادها»: runs, live filters and review
# ---------------------------------------------------------------------------


def _decision_filters(args):
    query = (args.get("q") or "").strip()
    subject = (args.get("subject_type") or "").strip().upper()
    level = (args.get("level") or "").strip().upper()
    review = (args.get("review_status") or "").strip().upper()
    return {
        "query": query,
        "subject_filter": subject if subject in decision_service.SCOPES else "",
        "level_filter": level if level in decision_service.LOG_LEVELS else "",
        "review_filter": (
            review if review in decision_service.REVIEW_STATUSES else ""
        ),
    }


def _decision_list_url(filters, *, semester, run=None, include_run=True):
    params = {}
    if semester is not None:
        params["semester"] = semester.id
    if include_run and run is not None:
        params["run"] = run.id
    if filters["subject_filter"]:
        params["subject_type"] = filters["subject_filter"]
    if filters["level_filter"]:
        params["level"] = filters["level_filter"]
    if filters["review_filter"]:
        params["review_status"] = filters["review_filter"]
    if filters["query"]:
        params["q"] = filters["query"]
    return url_for("decisions.index", **params)


def _selected_semester(raw):
    text = (raw or "").strip()
    if text:
        try:
            semester = db.session.get(Semesters, int(text))
        except (TypeError, ValueError):
            semester = None
        if semester is not None:
            return semester
    return semester_service.active_semester()


def _decision_context(args):
    filters = _decision_filters(args)
    semesters = semester_service.all_semesters()
    semester = _selected_semester(args.get("semester"))
    runs = (
        decision_service.runs_for_semester(semester.id) if semester is not None else []
    )
    selected_run = None
    raw_run = (args.get("run") or "").strip()
    if raw_run:
        selected_run = next((run for run in runs if run.id == raw_run), None)
    if selected_run is None and runs:
        selected_run = runs[0]
    summary = (
        decision_service.run_summary(selected_run) if selected_run is not None else None
    )
    rows = (
        decision_service.log_rows(
            selected_run,
            subject=filters["subject_filter"],
            level=filters["level_filter"],
            status=filters["review_filter"],
            query=filters["query"],
        )
        if selected_run is not None
        else []
    )
    overview = (
        scoring.semester_overview(semester_id=semester.id)
        if semester is not None
        else None
    )
    eligible_classes = overview["eligible_classes"] if overview else 0
    can_run = bool(semester is not None and eligible_classes > 0)
    if semester is None:
        run_disabled_reason = (
            "هیچ نیم‌سال فعالی تعیین نشده است؛ ابتدا یک نیم‌سال را فعال کنید."
        )
    elif not can_run:
        run_disabled_reason = (
            "در این نیم‌سال هیچ ارزشیابی واجد شرایطی (بسته‌شده با دست‌کم 3 پاسخ) "
            "وجود ندارد؛ اجرای تحلیل ممکن نیست."
        )
    else:
        run_disabled_reason = ""
    return {
        **filters,
        "semesters": semesters,
        "semester": semester,
        "semester_id": semester.id if semester is not None else "",
        "runs": runs,
        "selected_run": selected_run,
        "selected_run_id": selected_run.id if selected_run is not None else "",
        "run_summary": summary,
        "rows": rows,
        "total": len(rows),
        "can_run": can_run,
        "run_disabled_reason": run_disabled_reason,
        "eligible_classes": eligible_classes,
        "list_url": _decision_list_url(filters, semester=semester, run=selected_run),
        "run_next_url": _decision_list_url(
            filters, semester=semester, run=None, include_run=False
        ),
        "is_filtered": bool(
            filters["query"]
            or filters["subject_filter"]
            or filters["level_filter"]
            or filters["review_filter"]
            or args.get("semester")
            or args.get("run")
        ),
        "subject_options": SUBJECT_OPTIONS,
        "level_options": [("", "همه")]
        + [
            (key, decision_service.LEVEL_LABELS[key])
            for key in decision_service.LOG_LEVELS
        ],
        "review_options": REVIEW_FILTER_OPTIONS,
    }


def _render_decisions(context):
    if request.args.get("partial") == "1":
        return render_template("components/decision_log_results.html", **context)
    return render_template("admin/decisions.html", **context)


@decisions.route("")
@role_required("ADMIN")
def index():
    return _render_decisions(_decision_context(request.args))


@decisions.route("/run", methods=["POST"])
@role_required("ADMIN")
def run():
    semester_id = request.form.get("semester", "")
    try:
        created = decision_service.run_decisions(semester_id, g.current_user.id)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(
            safe_next_url(request.form.get("next"), url_for("decisions.index"))
        )
    summary = decision_service.run_summary(created)
    flash(
        f"اجرای تحلیل ثبت شد؛ {summary['total']} پیشنهاد برای بررسی آماده است.",
        "success",
    )
    return redirect(
        safe_next_url(
            request.form.get("next"),
            url_for(
                "decisions.index", semester=created.semester_id, run=created.id
            ),
        )
    )


@decisions.route("/<log_id>")
@role_required("ADMIN")
def log_detail(log_id):
    log = decision_service.get_log(log_id)
    if log is None:
        abort(404)
    context = decision_service.log_detail_context(log)
    return render_template("admin/decision_detail.html", **context)


@decisions.route("/<log_id>/review", methods=["POST"])
@role_required("ADMIN")
def log_review(log_id):
    log = decision_service.get_log(log_id)
    if log is None:
        abort(404)
    try:
        decision_service.review_log(
            log,
            status=request.form.get("review_status"),
            note=request.form.get("review_note", ""),
            admin_id=g.current_user.id,
        )
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("بازبینی پیشنهاد ذخیره شد.", "success")
    return redirect(
        safe_next_url(
            request.form.get("next"),
            url_for("decisions.log_detail", log_id=log.id),
        )
    )


# ---------------------------------------------------------------------------
# Rule list
# ---------------------------------------------------------------------------


def _rule_filters(args):
    query = (args.get("q") or "").strip()
    scope = (args.get("scope") or "").strip().upper()
    level = (args.get("level") or "").strip().upper()
    status = (args.get("status") or "").strip().lower()
    return {
        "query": query,
        "scope_filter": scope if scope in decision_service.SCOPES else "",
        "level_filter": level if level in decision_service.RULE_LEVELS else "",
        "status_filter": status if status in {"active", "inactive"} else "",
    }


def _rules_list_url(filters):
    params = {}
    if filters["query"]:
        params["q"] = filters["query"]
    if filters["scope_filter"]:
        params["scope"] = filters["scope_filter"]
    if filters["level_filter"]:
        params["level"] = filters["level_filter"]
    if filters["status_filter"]:
        params["status"] = filters["status_filter"]
    return url_for("decisions.rules", **params)


def _rule_row(rule):
    return {
        "id": rule.id,
        "name": rule.name,
        "condition_text": decision_service.condition_text(rule),
        "level_label": decision_service.LEVEL_LABELS.get(rule.level, rule.level),
        "level_badge": decision_service.LEVEL_BADGES.get(rule.level, "info"),
        "is_active": rule.is_active,
    }


def _rules_context(args):
    filters = _rule_filters(args)
    rows = decision_service.list_rules(
        query=filters["query"],
        scope=filters["scope_filter"],
        level=filters["level_filter"],
        status=filters["status_filter"],
    )
    context = {
        **filters,
        "rows": [_rule_row(rule) for rule in rows],
        "total": len(rows),
        "list_url": _rules_list_url(filters),
        "is_filtered": bool(
            filters["query"]
            or filters["scope_filter"]
            or filters["level_filter"]
            or filters["status_filter"]
        ),
        "scope_options": SCOPE_OPTIONS,
        "level_options": LEVEL_OPTIONS,
        "status_options": STATUS_OPTIONS,
    }
    return context


@decisions.route("/rules")
@role_required("ADMIN")
def rules():
    context = _rules_context(request.args)
    if request.args.get("partial") == "1":
        return render_template("components/decision_rule_results.html", **context)
    return render_template("admin/decision_rules.html", **context)


# ---------------------------------------------------------------------------
# Rule form + live simulation
# ---------------------------------------------------------------------------


def _range_text(metric_def):
    unit = decision_service.UNIT_LABELS[metric_def["unit"]]
    low = decision_service.format_number(metric_def["min"])
    if metric_def["max"] is None:
        return f"دست‌کم {low} {unit}"
    high = decision_service.format_number(metric_def["max"])
    return f"بین {low} تا {high} {unit}"


def _metrics_payload():
    return {
        scope: [
            {
                "value": key,
                "label": definition["label"],
                "unit": decision_service.UNIT_LABELS[definition["unit"]],
                "range": _range_text(definition),
            }
            for key, definition in defs.items()
        ]
        for scope, defs in decision_service.METRIC_DEFS.items()
    }


def _scope_metric_options(scope, selected):
    options = []
    for key, definition in decision_service.METRIC_DEFS[scope].items():
        options.append(
            {
                "value": key,
                "label": definition["label"],
                "unit": decision_service.UNIT_LABELS[definition["unit"]],
                "range": _range_text(definition),
                "selected": key == selected,
            }
        )
    return options


def _default_values():
    return {
        "name": "",
        "scope": decision_service.SCOPE_PROFESSOR,
        "metric": "weighted_average",
        "operator": decision_service.OPERATOR_LT,
        "threshold_min": "",
        "threshold_max": "",
        "level": decision_service.LEVEL_ATTENTION,
        "recommendation_text": "",
        "priority": str(decision_service.next_priority(decision_service.SCOPE_PROFESSOR)),
        "is_active": True,
    }


def _values_from_rule(rule):
    return {
        "name": rule.name,
        "scope": rule.scope,
        "metric": rule.metric,
        "operator": rule.operator,
        "threshold_min": decision_service.format_number(rule.threshold_min),
        "threshold_max": (
            decision_service.format_number(rule.threshold_max)
            if rule.threshold_max is not None
            else ""
        ),
        "level": rule.level,
        "recommendation_text": rule.recommendation_text,
        "priority": str(rule.priority),
        "is_active": bool(rule.is_active),
    }


def _posted_values():
    return {
        "name": request.form.get("name", ""),
        "scope": request.form.get("scope", decision_service.SCOPE_PROFESSOR),
        "metric": request.form.get("metric", ""),
        "operator": request.form.get("operator", decision_service.OPERATOR_LT),
        "threshold_min": request.form.get("threshold_min", ""),
        "threshold_max": request.form.get("threshold_max", ""),
        "level": request.form.get("level", decision_service.LEVEL_ATTENTION),
        "recommendation_text": request.form.get("recommendation_text", ""),
        "priority": request.form.get("priority", ""),
        "is_active": "is_active" in request.form,
    }


def _simulation_semester(raw):
    text = (raw or "").strip()
    if text:
        try:
            semester = db.session.get(Semesters, int(text))
        except (TypeError, ValueError):
            semester = None
        if semester is not None:
            return semester
    return semester_service.active_semester()


def _draft_from_values(values):
    return {
        "scope": values.get("scope"),
        "metric": values.get("metric"),
        "operator": values.get("operator"),
        "threshold_min": values.get("threshold_min"),
        "threshold_max": values.get("threshold_max"),
    }


def _simulation_context(values, semester):
    if semester is None:
        simulation = {
            "ok": False,
            "error": "هیچ نیم‌سال فعالی تعیین نشده است؛ برای پیش‌نمایش یک نیم‌سال انتخاب کنید.",
            "count": 0,
            "matches": [],
            "subject_count": 0,
        }
        semester_id = ""
    else:
        semester_id = str(semester.id)
        simulation = decision_service.simulate_rule(
            _draft_from_values(values), semester.id
        )
    return {
        "simulation": simulation,
        "simulation_matches": simulation.get("matches", [])[:5],
        "semesters": semester_service.all_semesters(),
        "simulation_semester_id": semester_id,
    }


def _duplicate_message(other):
    return (
        f"قانون فعال دیگری («{other.name}») با همین دامنه، شاخص، عملگر و آستانه "
        "وجود دارد؛ ذخیرهٔ این قانون بلامانع است."
    )


def _duplicate_for_rule(rule):
    return decision_service.duplicate_active_rule(
        {
            "scope": rule.scope,
            "metric": rule.metric,
            "operator": rule.operator,
            "threshold_min": rule.threshold_min,
            "threshold_max": rule.threshold_max,
        },
        exclude_id=rule.id,
    )


def _form_context(values, *, rule=None, field_errors=None, error=None, semester=None):
    scope = values.get("scope")
    if scope not in decision_service.SCOPES:
        scope = decision_service.SCOPE_PROFESSOR
    metric = values.get("metric")
    definitions = decision_service.METRIC_DEFS[scope]
    if metric not in definitions:
        metric = next(iter(definitions))
    metric_def = definitions[metric]
    context = {
        "values": values,
        "rule": rule,
        "field_errors": field_errors or {},
        "error": error,
        "scope_options": [
            (key, decision_service.SCOPE_LABELS[key])
            for key in decision_service.SCOPES
        ],
        "metric_options": _scope_metric_options(scope, metric),
        "operator_options": decision_service.OPERATOR_OPTIONS,
        "level_options": [
            (key, decision_service.LEVEL_LABELS[key])
            for key in decision_service.RULE_LEVELS
        ],
        "unit_label": decision_service.UNIT_LABELS[metric_def["unit"]],
        "range_hint": _range_text(metric_def),
        "metrics_json": _metrics_payload(),
        "condition_preview": (
            decision_service.condition_text(
                {
                    "scope": scope,
                    "metric": metric,
                    "operator": values.get("operator"),
                    "threshold_min": values.get("threshold_min"),
                    "threshold_max": values.get("threshold_max"),
                }
            )
        ),
    }
    context.update(_simulation_context(values, semester))
    return context


@decisions.route("/rules/new", methods=["GET", "POST"])
@role_required("ADMIN")
def rule_new():
    semester = _simulation_semester(request.args.get("semester"))
    if request.method == "POST":
        values = _posted_values()
        field_errors = {}
        error = None
        try:
            rule = decision_service.create_rule(values)
        except ServiceError as exc:
            error = str(exc)
            if exc.field:
                field_errors[exc.field] = error
        else:
            flash("قانون جدید ذخیره شد.", "success")
            other = _duplicate_for_rule(rule)
            if other is not None:
                flash(_duplicate_message(other), "info")
            return redirect(
                safe_next_url(request.form.get("next"), url_for("decisions.rules"))
            )
        return render_template(
            "admin/decision_rule_form.html",
            **_form_context(
                values,
                field_errors=field_errors,
                error=error,
                semester=semester,
            ),
        )
    values = _default_values()
    return render_template(
        "admin/decision_rule_form.html",
        **_form_context(values, semester=semester),
    )


@decisions.route("/rules/<int:rule_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def rule_edit(rule_id):
    rule = decision_service.get_rule(rule_id)
    if rule is None:
        abort(404)
    semester = _simulation_semester(request.args.get("semester"))
    duplicate_warning = None
    other = _duplicate_for_rule(rule)
    if other is not None:
        duplicate_warning = _duplicate_message(other)
    if request.method == "POST":
        values = _posted_values()
        field_errors = {}
        error = None
        try:
            decision_service.update_rule(rule, values)
        except ServiceError as exc:
            error = str(exc)
            if exc.field:
                field_errors[exc.field] = error
            duplicate_warning = None
        else:
            flash("تغییرات قانون ذخیره شد.", "success")
            other = _duplicate_for_rule(rule)
            duplicate_warning = _duplicate_message(other) if other is not None else None
            if duplicate_warning:
                flash(duplicate_warning, "info")
            return redirect(
                safe_next_url(
                    request.form.get("next"),
                    url_for("decisions.rule_edit", rule_id=rule.id),
                )
            )
        return render_template(
            "admin/decision_rule_form.html",
            **_form_context(
                values,
                rule=rule,
                field_errors=field_errors,
                error=error,
                semester=semester,
            ),
            duplicate_warning=duplicate_warning,
        )
    values = _values_from_rule(rule)
    return render_template(
        "admin/decision_rule_form.html",
        **_form_context(values, rule=rule, semester=semester),
        duplicate_warning=duplicate_warning,
    )


@decisions.route("/rules/<int:rule_id>/toggle", methods=["POST"])
@role_required("ADMIN")
def rule_toggle(rule_id):
    rule = decision_service.get_rule(rule_id)
    if rule is None:
        abort(404)
    decision_service.set_rule_active(rule, not rule.is_active)
    flash("قانون فعال شد." if rule.is_active else "قانون غیرفعال شد.", "success")
    return redirect(
        safe_next_url(
            request.form.get("next"),
            url_for("decisions.rule_edit", rule_id=rule.id),
        )
    )


@decisions.route("/rules/simulate")
@role_required("ADMIN")
def rule_simulate():
    semester = _simulation_semester(request.args.get("semester"))
    if semester is None:
        return jsonify(
            ok=False,
            error="هیچ نیم‌سال فعالی تعیین نشده است؛ برای پیش‌نمایش یک نیم‌سال انتخاب کنید.",
            count=0,
            matches=[],
            subject_count=0,
        )
    result = decision_service.simulate_rule(request.args, semester.id)
    return jsonify(
        ok=result["ok"],
        error=result.get("error"),
        count=result.get("count", 0),
        condition_text=result.get("condition_text", ""),
        semester_title=semester.title,
        subject_count=result.get("subject_count", 0),
        matches=[
            {"name": match["name"], "value_text": match["value_text"]}
            for match in result.get("matches", [])[:5]
        ],
    )
