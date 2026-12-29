"""Student routes: own evaluations and the anonymous answer form.

A student only reaches the evaluations of classes they actively attend: the
service queries join enrollments, so an evaluation of another class is answered
with 404 instead of revealing that it exists. The submit endpoint answers with a
redirect to a thank-you page that carries no submission id, so the browser
history stays unlinkable to a stored answer sheet.
"""

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.auth import role_required
from app.models import Students
from app.services import evaluations as evaluation_service
from app.services import semesters as semester_service
from app.services.errors import ServiceError
from app.utils.search import normalize_text

student = Blueprint("student", __name__, url_prefix="/student")
PAGE_SIZE = 15
# Form field of one question: ``question-<question id>=<option id>``.
QUESTION_FIELD = "question-"
SUBMITTED_MESSAGE = "پاسخ‌های شما بی‌نام ثبت شد. سپاس از مشارکت شما."


def _page_number():
    try:
        return max(int(normalize_text(request.args.get("page", "1"))), 1)
    except (TypeError, ValueError):
        return 1


def _page_count(total):
    return max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)


def _render_list(page_template, fragment_template, context):
    if request.args.get("partial") == "1":
        return render_template(fragment_template, **context)
    return render_template(page_template, **context)


def _profile():
    """Student profile of the signed-in account (``None`` for a bare account)."""
    return Students.query.filter_by(user_id=g.current_user.id).first()


def _semester_filter():
    """Chosen semester, ``all`` for every semester, otherwise the active one.

    Defaulting to the active semester keeps the list on what a student can
    answer now; ``?semester=all`` opens the whole history.
    """
    raw = (request.args.get("semester") or "").strip()
    if raw == "all":
        return None
    if raw:
        try:
            return int(normalize_text(raw))
        except (TypeError, ValueError):
            return None
    semester = semester_service.active_semester()
    return semester.id if semester else None


@student.route("/evaluations")
@role_required("STUDENT")
def evaluations_list():
    profile = _profile()
    query = (request.args.get("q") or "").strip()
    state_filter = (request.args.get("state") or "").upper()
    if state_filter not in evaluation_service.STATES:
        state_filter = ""
    answered_filter = (request.args.get("answered") or "").strip().lower()
    if answered_filter not in dict(evaluation_service.ANSWERED_CHOICES):
        answered_filter = ""
    semester_filter = _semester_filter()
    page = _page_number()
    if profile:
        rows, total = evaluation_service.list_student_evaluations(
            profile.id,
            query=query,
            state=state_filter,
            semester_id=semester_filter,
            answered=answered_filter,
            page=page,
            per_page=PAGE_SIZE,
        )
    else:
        rows, total = [], 0
    page_count = _page_count(total)
    context = {
        "rows": rows,
        "total": total,
        "query": query,
        "state_filter": state_filter,
        "answered_filter": answered_filter,
        "semester_filter": semester_filter or "",
        "state_options": evaluation_service.state_choices(),
        "answered_options": evaluation_service.ANSWERED_CHOICES,
        "semesters": semester_service.all_semesters(),
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list(
        "student/evaluations.html",
        "components/student_evaluation_results.html",
        context,
    )


def _detail_or_404(evaluation_id):
    """Detail of an evaluation of one of the student's classes, else 404."""
    profile = _profile()
    detail = (
        evaluation_service.student_evaluation_detail(evaluation_id, profile.id)
        if profile
        else None
    )
    if detail is None:
        abort(404)
    return detail


def _form_context(detail, values=None, error=None):
    values = values or {}
    questions = detail["questions"]
    return {
        "detail": detail,
        "evaluation": detail["evaluation"],
        "values": values,
        "error": error,
        "question_count": len(questions),
        "answered_count": sum(
            1 for item in questions if str(item["question"].id) in values
        ),
        "storage_key": f"student-evaluation:{detail['evaluation'].id}",
    }


def _answers_from_form(form):
    """Read ``question-<id>=<option id>`` fields into a question -> option map."""
    answers = {}
    for field, value in form.items():
        if not field.startswith(QUESTION_FIELD):
            continue
        question_id = normalize_text(field[len(QUESTION_FIELD) :])
        option_id = normalize_text(value)
        if question_id.isdigit() and option_id:
            answers[question_id] = option_id
    return answers


@student.route("/evaluations/<int:evaluation_id>")
@role_required("STUDENT")
def evaluation_form(evaluation_id):
    detail = _detail_or_404(evaluation_id)
    if detail["participated"]:
        return redirect(url_for("student.evaluation_done", evaluation_id=evaluation_id))
    return render_template("student/evaluation_form.html", **_form_context(detail))


@student.route("/evaluations/<int:evaluation_id>/submit", methods=["POST"])
@role_required("STUDENT")
def evaluation_submit(evaluation_id):
    detail = _detail_or_404(evaluation_id)
    profile = _profile()
    answers = _answers_from_form(request.form)
    try:
        evaluation_service.submit_evaluation(
            detail["evaluation"], profile.id, answers
        )
    except ServiceError as exc:
        # A concurrent double submit is the only failure that leaves a
        # participation row behind; the student belongs on the thank-you page.
        if evaluation_service.has_participated(evaluation_id, profile.id):
            flash(evaluation_service.ALREADY_SUBMITTED, "error")
            return redirect(
                url_for("student.evaluation_done", evaluation_id=evaluation_id)
            )
        return render_template(
            "student/evaluation_form.html",
            **_form_context(detail, values=answers, error=str(exc)),
        )
    flash(SUBMITTED_MESSAGE, "success")
    return redirect(url_for("student.evaluation_done", evaluation_id=evaluation_id))


@student.route("/evaluations/<int:evaluation_id>/done")
@role_required("STUDENT")
def evaluation_done(evaluation_id):
    detail = _detail_or_404(evaluation_id)
    if not detail["participated"]:
        return redirect(url_for("student.evaluation_form", evaluation_id=evaluation_id))
    return render_template(
        "student/evaluation_done.html",
        detail=detail,
        evaluation=detail["evaluation"],
        question_count=len(detail["questions"]),
    )

