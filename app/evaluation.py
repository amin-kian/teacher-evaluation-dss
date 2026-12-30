"""Administrator routes for question sets and class evaluations.

Question sets are authored here (add/edit/reorder questions, publish, archive)
and evaluations attach a published set to a class offering with a Jalali
window in Asia/Tehran time. Both sections follow the live-list contract used by
the academic pages: the list page renders the results fragment on ``?partial=1``
so the shared live-search script can refresh it in place.
"""

from datetime import timedelta

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.auth import role_required
from app.extensions import db
from app.models import AnswerOptions, Questions
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services import semesters as semester_service
from app.services.errors import ServiceError
from app.services.page_nav import safe_next_url
from app.utils.search import normalize_text
from app.utils.times import (
    HOURS,
    MINUTES,
    tehran_now,
    tehran_parts,
    tehran_to_storage,
    to_storage,
)


evaluation = Blueprint("evaluation", __name__, url_prefix="/admin")
PAGE_SIZE = 15
# Start-time choice of the evaluation form: the window opens right away or at
# the Jalali date/time the administrator entered.
START_NOW = "now"
START_SCHEDULED = "scheduled"


def _page_number():
    try:
        return max(int(request.args.get("page", "1")), 1)
    except (TypeError, ValueError):
        return 1


def _page_count(total):
    return max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)


def _render_list(page_template, fragment_template, context):
    if request.args.get("partial") == "1":
        return render_template(fragment_template, **context)
    return render_template(page_template, **context)


def _next_or(endpoint, *, anchor=None, **values):
    """Redirect back to the caller's URL when it round-tripped through the form.

    ``next`` is only honoured when it is a same-origin relative URL, so POST
    handlers always answer with a redirect (post/redirect/get) and the flash
    message survives the round trip. ``anchor`` pins the browser to one card of
    the question-set workspace after a no-script post.
    """
    target = safe_next_url(request.form.get("next"), url_for(endpoint, **values))
    if anchor:
        target = f"{target.split('#', 1)[0]}#{anchor}"
    return redirect(target)


def _wants_json():
    """Workspace callers (fetch) get JSON; plain browser posts get redirects."""
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    return "application/json" in request.headers.get("Accept", "")


def _payload():
    """Form fields or a JSON body as a mapping the handlers can read alike."""
    if request.is_json:
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else {}
    return request.form


def _payload_text(payload, name):
    value = payload.get(name, "")
    return "" if value is None else str(value)


def _json_error(exc):
    """4xx JSON answer carrying the same Persian message the flash would show."""
    status = 403 if exc.field == "status" else 400
    return jsonify(ok=False, errors={exc.field or "form": str(exc)}), status


def _question_set_form_context(values, question_set=None, field_errors=None, error=None):
    return {
        "values": values,
        "question_set": question_set,
        "field_errors": field_errors or {},
        "error": error,
    }


# ---------------------------------------------------------------------------
# Question sets
# ---------------------------------------------------------------------------


@evaluation.route("/question-sets")
@role_required("ADMIN")
def question_sets_list():
    query = request.args.get("q", "").strip()
    status_filter = (request.args.get("status") or "").upper()
    if status_filter not in question_set_service.STATUSES:
        status_filter = ""
    page = _page_number()
    rows, total = question_set_service.list_question_sets(
        query=query, status=status_filter, page=page, per_page=PAGE_SIZE
    )
    page_count = _page_count(total)
    context = {
        "rows": rows,
        "total": total,
        "query": query,
        "status_filter": status_filter,
        "status_labels": question_set_service.STATUS_LABELS,
        "status_badges": question_set_service.STATUS_BADGES,
        "status_options": [
            (status, question_set_service.STATUS_LABELS[status])
            for status in question_set_service.STATUSES
        ],
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list(
        "admin/question_sets.html",
        "components/question_set_results.html",
        context,
    )


@evaluation.route("/question-sets/new", methods=["GET", "POST"])
@role_required("ADMIN")
def question_set_new():
    values = (
        request.form
        if request.method == "POST"
        else {"title": "", "version": "", "description": ""}
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            created = question_set_service.create_question_set(
                title=request.form.get("title", ""),
                version=request.form.get("version", ""),
                description=request.form.get("description", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "title"] = error
        else:
            flash("مجموعه سؤالات ایجاد شد. اکنون سؤال‌ها را اضافه کنید.", "success")
            return _next_or("evaluation.question_set_detail", set_id=created.id)
    return render_template(
        "admin/question_set_form.html",
        **_question_set_form_context(values, field_errors=field_errors, error=error),
    )


@evaluation.route("/question-sets/<int:set_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def question_set_edit(set_id):
    question_set = question_set_service.get_question_set(set_id)
    if question_set is None:
        abort(404)
    values = (
        request.form
        if request.method == "POST"
        else {
            "title": question_set.title,
            "version": question_set.version,
            "description": question_set.description or "",
        }
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            question_set_service.update_question_set(
                question_set,
                title=request.form.get("title", ""),
                version=request.form.get("version", ""),
                description=request.form.get("description", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "title"] = error
        else:
            flash("مجموعه سؤالات به‌روزرسانی شد.", "success")
            return _next_or("evaluation.question_set_detail", set_id=question_set.id)
    return render_template(
        "admin/question_set_form.html",
        **_question_set_form_context(
            values, question_set=question_set, field_errors=field_errors, error=error
        ),
    )


@evaluation.route("/question-sets/<int:set_id>/publish", methods=["POST"])
@role_required("ADMIN")
def question_set_publish(set_id):
    question_set = question_set_service.get_question_set(set_id)
    if question_set is None:
        abort(404)
    try:
        question_set_service.publish_question_set(question_set)
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("مجموعه سؤالات منتشر شد و در ارزشیابی‌ها قابل انتخاب است.", "success")
    return _next_or("evaluation.question_set_detail", set_id=question_set.id)


@evaluation.route("/question-sets/<int:set_id>/archive", methods=["POST"])
@role_required("ADMIN")
def question_set_archive(set_id):
    question_set = question_set_service.get_question_set(set_id)
    if question_set is None:
        abort(404)
    try:
        question_set_service.archive_question_set(question_set)
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("مجموعه سؤالات بایگانی شد.", "success")
    return _next_or("evaluation.question_set_detail", set_id=question_set.id)


@evaluation.route("/question-sets/<int:set_id>")
@role_required("ADMIN")
def question_set_detail(set_id):
    """The question-set workspace (or just its list fragment on ``?partial=1``)."""
    detail = question_set_service.question_set_detail(set_id)
    if detail is None:
        abort(404)
    question_set, questions = detail
    context = {
        "question_set": question_set,
        "questions": questions,
        "editable": question_set_service.editable(question_set),
        "status_labels": question_set_service.STATUS_LABELS,
        "status_badges": question_set_service.STATUS_BADGES,
        "next_url": safe_next_url(
            request.args.get("next"),
            url_for("evaluation.question_set_detail", set_id=question_set.id),
        ),
    }
    return _render_list(
        "admin/question_set_detail.html", "components/question_list.html", context
    )


@evaluation.route("/question-sets/<int:set_id>/questions", methods=["POST"])
@role_required("ADMIN")
def question_add(set_id):
    question_set = question_set_service.get_question_set(set_id)
    if question_set is None:
        abort(404)
    payload = _payload()
    wants_json = _wants_json()
    try:
        question = question_set_service.add_question(
            question_set, text=_payload_text(payload, "text")
        )
    except ServiceError as exc:
        if wants_json:
            return _json_error(exc)
        flash(str(exc), "error")
        return _next_or("evaluation.question_set_detail", set_id=question_set.id)
    if wants_json:
        return jsonify(
            ok=True,
            question=question_set_service.question_payload(question),
            order=question_set_service.ordered_question_ids(question_set.id),
            # The workspace appends the server-rendered card, so the card markup
            # stays in one template instead of being rebuilt in JavaScript.
            html=render_template(
                "components/question_card.html",
                question=question,
                options=question_set_service.question_options(question.id),
                editable=True,
                next_url=safe_next_url(
                    request.form.get("next"),
                    url_for(
                        "evaluation.question_set_detail", set_id=question.question_set_id
                    ),
                ),
            ),
        )
    flash("سؤال به مجموعه اضافه شد.", "success")
    return _next_or(
        "evaluation.question_set_detail",
        anchor=f"question-{question.id}",
        set_id=question_set.id,
    )


@evaluation.route("/questions/<int:question_id>/edit", methods=["POST"])
@role_required("ADMIN")
def question_update(question_id):
    question = db.get_or_404(Questions, question_id)
    payload = _payload()
    wants_json = _wants_json()
    try:
        question_set_service.update_question(
            question, text=_payload_text(payload, "text")
        )
    except ServiceError as exc:
        if wants_json:
            return _json_error(exc)
        flash(str(exc), "error")
    else:
        if wants_json:
            return jsonify(
                ok=True, question=question_set_service.question_payload(question)
            )
        flash("متن سؤال به‌روزرسانی شد.", "success")
    return _next_or(
        "evaluation.question_set_detail",
        anchor=f"question-{question.id}",
        set_id=question.question_set_id,
    )


@evaluation.route("/questions/<int:question_id>/toggle", methods=["POST"])
@role_required("ADMIN")
def question_toggle(question_id):
    question = db.get_or_404(Questions, question_id)
    wants_json = _wants_json()
    try:
        question_set_service.toggle_question(question)
    except ServiceError as exc:
        if wants_json:
            return _json_error(exc)
        flash(str(exc), "error")
    else:
        if wants_json:
            return jsonify(
                ok=True, question=question_set_service.question_payload(question)
            )
        flash(
            "سؤال فعال شد." if question.is_active else "سؤال غیرفعال شد.", "success"
        )
    return _next_or(
        "evaluation.question_set_detail",
        anchor=f"question-{question.id}",
        set_id=question.question_set_id,
    )


@evaluation.route("/questions/<int:question_id>/move", methods=["POST"])
@role_required("ADMIN")
def question_move(question_id):
    question = db.get_or_404(Questions, question_id)
    payload = _payload()
    wants_json = _wants_json()
    direction = _payload_text(payload, "direction").lower()
    try:
        question_set_service.move_question(question, direction=direction)
    except ServiceError as exc:
        if wants_json:
            return _json_error(exc)
        flash(str(exc), "error")
    else:
        if wants_json:
            return jsonify(
                ok=True,
                question=question_set_service.question_payload(question),
                order=question_set_service.ordered_question_ids(
                    question.question_set_id
                ),
            )
    return _next_or(
        "evaluation.question_set_detail",
        anchor=f"question-{question.id}",
        set_id=question.question_set_id,
    )


@evaluation.route("/questions/<int:question_id>/delete", methods=["POST"])
@role_required("ADMIN")
def question_delete(question_id):
    question = db.get_or_404(Questions, question_id)
    set_id = question.question_set_id
    wants_json = _wants_json()
    try:
        question_set_service.delete_question(question)
    except ServiceError as exc:
        if wants_json:
            return _json_error(exc)
        flash(str(exc), "error")
    else:
        if wants_json:
            return jsonify(
                ok=True,
                question={"id": question_id},
                order=question_set_service.ordered_question_ids(set_id),
            )
        flash("سؤال حذف شد.", "success")
    return _next_or("evaluation.question_set_detail", set_id=set_id)


@evaluation.route("/question-sets/<int:set_id>/delete", methods=["POST"])
@role_required("ADMIN")
def question_set_delete(set_id):
    question_set = question_set_service.get_question_set(set_id)
    if question_set is None:
        abort(404)
    try:
        question_set_service.delete_question_set(question_set)
    except ServiceError as exc:
        flash(str(exc), "error")
        return _next_or("evaluation.question_set_detail", set_id=set_id)
    flash("مجموعه سؤالات حذف شد.", "success")
    return _next_or("evaluation.question_sets_list")


@evaluation.route("/options/<int:option_id>/edit", methods=["POST"])
@role_required("ADMIN")
def option_edit(option_id):
    """Answer options are fixed; the attempt is reported, never applied."""
    option = db.get_or_404(AnswerOptions, option_id)
    try:
        question_set_service.reject_option_edit(option)
    except ServiceError as exc:
        flash(str(exc), "error")
    owner = db.session.get(Questions, option.question_id)
    set_id = owner.question_set_id if owner is not None else None
    if set_id is None:
        return redirect(request.referrer or url_for("evaluation.question_sets_list"))
    return _next_or("evaluation.question_set_detail", set_id=set_id)


# ---------------------------------------------------------------------------
# Evaluations
# ---------------------------------------------------------------------------


def _window_parts(value):
    year, month, day, hour, minute = tehran_parts(value)
    return {"year": year, "month": month, "day": day, "hour": hour, "minute": minute}


def _default_window():
    opens = tehran_now().replace(hour=8, minute=0, second=0, microsecond=0)
    closes = (opens + timedelta(days=7)).replace(hour=23, minute=55)
    return opens, closes


def _window_values(opens_at=None, closes_at=None):
    """Initial/prefilled Jalali date and Tehran wall-clock values for the form."""
    default_opens, default_closes = _default_window()
    opens = _window_parts(default_opens if opens_at is None else opens_at)
    closes = _window_parts(default_closes if closes_at is None else closes_at)
    values = {}
    for prefix, parts in (("opens", opens), ("closes", closes)):
        for key in ("year", "month", "day"):
            values[f"{prefix}_date_{key}"] = parts[key]
        values[f"{prefix}_hour"] = parts["hour"]
        values[f"{prefix}_minute"] = parts["minute"]
    return values


def _parse_side(form, prefix):
    """Read one side of the window as stored naive-UTC from Jalali + Tehran time."""
    try:
        gregorian = semester_service.parse_jalali_date(
            form.get(f"{prefix}_date_year", ""),
            form.get(f"{prefix}_date_month", ""),
            form.get(f"{prefix}_date_day", ""),
        )
    except ValueError as error:
        raise ServiceError(str(error), field=f"{prefix}_date_year") from error
    hour_text = normalize_text(str(form.get(f"{prefix}_hour", "")))
    minute_text = normalize_text(str(form.get(f"{prefix}_minute", "")))
    if not hour_text.isdigit() or not minute_text.isdigit():
        raise ServiceError(evaluation_service.INVALID_WINDOW, field=f"{prefix}_hour")
    hour = int(hour_text)
    minute = int(minute_text)
    if hour not in HOURS or minute not in range(60):
        raise ServiceError(evaluation_service.INVALID_WINDOW, field=f"{prefix}_hour")
    return tehran_to_storage(gregorian, hour, minute)


def _opens_from_form(form):
    """«همین الان» starts the window now; «زمان مشخص» uses the Jalali date."""
    if (form.get("start_mode") or "").strip() == START_NOW:
        return to_storage(tehran_now())
    return _parse_side(form, "opens")


def _evaluation_form_context(values, record=None, field_errors=None, error=None):
    include_class = record.class_offering_id if record is not None else None
    include_set = record.question_set_id if record is not None else None
    hours = list(HOURS)
    minutes = list(MINUTES)
    for prefix in ("opens", "closes"):
        for key, options in (("hour", hours), ("minute", minutes)):
            raw = normalize_text(str(values.get(f"{prefix}_{key}", "") or ""))
            if raw.isdigit() and int(raw) not in options:
                options.append(int(raw))
                options.sort()
    locked = record is not None and not evaluation_service.can_change_question_set(
        record
    )
    classes = evaluation_service.class_choices(include_id=include_class)
    question_sets = question_set_service.question_set_choices(include_id=include_set)
    locked_class_label = ""
    locked_set_label = ""
    if locked:
        for offering, course, professor, semester in classes:
            if offering.id == record.class_offering_id:
                locked_class_label = (
                    f"{course.name} — گروه {offering.class_code} — "
                    f"{professor.first_name} {professor.last_name} — {semester.title}"
                )
                break
        for question_set in question_sets:
            if question_set.id == record.question_set_id:
                locked_set_label = f"{question_set.title} — نسخه {question_set.version}"
                break
    return {
        "values": values,
        "record": record,
        "classes": classes,
        "question_sets": question_sets,
        "locked": locked,
        "locked_message": evaluation_service.SUBMISSIONS_LOCK_SET,
        "locked_class_label": locked_class_label,
        "locked_set_label": locked_set_label,
        "hours": hours,
        "minutes": minutes,
        "month_names": semester_service.JALALI_MONTHS,
        "years": semester_service.JALALI_YEARS,
        "days": semester_service.JALALI_DAYS,
        "field_errors": field_errors or {},
        "error": error,
        "start_now": values.get("start_mode") != START_SCHEDULED,
    }


def _semester_filter():
    raw = request.args.get("semester", "")
    try:
        return int(raw) if raw and raw != "all" else None
    except (TypeError, ValueError):
        return None


@evaluation.route("/evaluations")
@role_required("ADMIN")
def evaluations_list():
    query = request.args.get("q", "").strip()
    state_filter = (request.args.get("state") or "").upper()
    if state_filter not in evaluation_service.STATES:
        state_filter = ""
    semester_filter = _semester_filter()
    page = _page_number()
    rows, total = evaluation_service.list_evaluations(
        query=query,
        state=state_filter,
        semester_id=semester_filter,
        page=page,
        per_page=PAGE_SIZE,
    )
    page_count = _page_count(total)
    context = {
        "rows": [evaluation_service.row_view(row) for row in rows],
        "total": total,
        "query": query,
        "state_filter": state_filter,
        "semester_filter": semester_filter or "",
        "semesters": semester_service.all_semesters(),
        "state_options": evaluation_service.state_choices(),
        "state_labels": evaluation_service.STATE_LABELS,
        "state_badges": evaluation_service.STATE_BADGES,
        "minimum_submissions": evaluation_service.MIN_RESULTS_SUBMISSIONS,
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list(
        "admin/evaluations.html",
        "components/evaluation_results.html",
        context,
    )


@evaluation.route("/evaluations/new", methods=["GET", "POST"])
@role_required("ADMIN")
def evaluation_new():
    field_errors = {}
    error = None
    if request.method == "POST":
        values = request.form
        try:
            created = evaluation_service.create_evaluation(
                class_offering_id=request.form.get("class_offering_id", ""),
                question_set_id=request.form.get("question_set_id", ""),
                opens_at=_opens_from_form(request.form),
                closes_at=_parse_side(request.form, "closes"),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "class_offering_id"] = error
        else:
            if request.form.get("start_mode", "").strip() == START_NOW:
                flash(
                    "ارزشیابی ایجاد شد و همین الان برای پاسخ‌دهی دانشجویان باز است.",
                    "success",
                )
            else:
                flash(
                    "ارزشیابی ایجاد شد و از زمان شروع تعیین‌شده برای دانشجویان باز می‌شود.",
                    "success",
                )
            return _next_or(
                "evaluation.evaluation_detail", evaluation_id=created.id
            )
    else:
        values = {
            "class_offering_id": request.args.get("class", ""),
            "question_set_id": request.args.get("question_set", ""),
            "start_mode": START_NOW,
            **_window_values(),
        }
    return render_template(
        "admin/evaluation_form.html",
        **_evaluation_form_context(values, field_errors=field_errors, error=error),
    )


@evaluation.route("/evaluations/bulk", methods=["GET", "POST"])
@role_required("ADMIN")
def evaluation_bulk():
    """Create one evaluation per ticked class that still has none."""
    error = None
    field_errors = {}
    if request.method == "POST":
        values = request.form
        try:
            summary = evaluation_service.bulk_create_evaluations(
                question_set_id=request.form.get("question_set_id", ""),
                opens_at=_parse_side(request.form, "opens"),
                closes_at=_parse_side(request.form, "closes"),
                class_ids=request.form.getlist("class_ids"),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "question_set_id"] = error
        else:
            flash(evaluation_service.format_bulk_summary(summary), "success")
            return _next_or("evaluation.evaluations_list")
    else:
        values = {"question_set_id": "", **_window_values()}
    hours = list(HOURS)
    minutes = list(MINUTES)
    uncovered = evaluation_service.classes_without_evaluation()
    chosen = set(request.form.getlist("class_ids")) if request.method == "POST" else None
    return render_template(
        "admin/evaluation_bulk.html",
        values=values,
        question_sets=question_set_service.question_set_choices(),
        semester=semester_service.active_semester(),
        uncovered=uncovered,
        chosen=chosen,
        hours=hours,
        minutes=minutes,
        month_names=semester_service.JALALI_MONTHS,
        years=semester_service.JALALI_YEARS,
        days=semester_service.JALALI_DAYS,
        field_errors=field_errors,
        error=error,
    )


@evaluation.route("/evaluations/<int:evaluation_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def evaluation_edit(evaluation_id):
    record = evaluation_service.get_evaluation(evaluation_id)
    if record is None:
        abort(404)
    field_errors = {}
    error = None
    if request.method == "POST":
        values = request.form
        try:
            evaluation_service.update_evaluation(
                record,
                class_offering_id=request.form.get("class_offering_id", ""),
                question_set_id=request.form.get("question_set_id", ""),
                opens_at=_parse_side(request.form, "opens"),
                closes_at=_parse_side(request.form, "closes"),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "class_offering_id"] = error
        else:
            flash("ارزشیابی به‌روزرسانی شد.", "success")
            return _next_or(
                "evaluation.evaluation_detail", evaluation_id=record.id
            )
    else:
        values = {
            "class_offering_id": record.class_offering_id,
            "question_set_id": record.question_set_id,
            **_window_values(record.opens_at, record.closes_at),
        }
    return render_template(
        "admin/evaluation_form.html",
        **_evaluation_form_context(
            values, record=record, field_errors=field_errors, error=error
        ),
    )


@evaluation.route("/evaluations/<int:evaluation_id>")
@role_required("ADMIN")
def evaluation_detail(evaluation_id):
    detail = evaluation_service.evaluation_detail(evaluation_id)
    if detail is None:
        abort(404)
    detail["next_url"] = safe_next_url(
        request.args.get("next"),
        url_for("evaluation.evaluation_detail", evaluation_id=evaluation_id),
    )
    return render_template("admin/evaluation_detail.html", **detail)


@evaluation.route("/evaluations/<int:evaluation_id>/open", methods=["POST"])
@role_required("ADMIN")
def evaluation_open(evaluation_id):
    record = evaluation_service.get_evaluation(evaluation_id)
    if record is None:
        abort(404)
    try:
        evaluation_service.open_evaluation(record)
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("ارزشیابی باز شد؛ دانشجویان در بازه تعیین‌شده می‌توانند پاسخ دهند.", "success")
    return _next_or("evaluation.evaluation_detail", evaluation_id=record.id)


@evaluation.route("/evaluations/<int:evaluation_id>/close", methods=["POST"])
@role_required("ADMIN")
def evaluation_close(evaluation_id):
    record = evaluation_service.get_evaluation(evaluation_id)
    if record is None:
        abort(404)
    try:
        evaluation_service.close_evaluation(record)
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("ارزشیابی بسته شد و پاسخ‌دهی جدید ثبت نمی‌شود.", "success")
    return _next_or("evaluation.evaluation_detail", evaluation_id=record.id)
