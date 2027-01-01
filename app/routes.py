from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from app.auth import ROLE_DASHBOARDS, full_name, role_required
from app.models import Professors, Students
from app.services import professor_results as professor_results_service
from app.services.dashboard import dashboard_context
from app.services.enrollments import professor_classes, student_classes


main = Blueprint("main", __name__)


@main.route("/")
def home():
    if g.current_user is None:
        return redirect(url_for("auth.login"))
    return redirect(url_for(ROLE_DASHBOARDS[g.current_user.role]))


@main.route("/admin")
@role_required("ADMIN")
def admin_dashboard():
    return dashboard()


@main.route("/professor")
@role_required("PROFESSOR")
def professor_dashboard():
    return dashboard()


@main.route("/student")
@role_required("STUDENT")
def student_dashboard():
    return dashboard()


@main.route("/student/classes")
@role_required("STUDENT")
def student_my_classes():
    profile = Students.query.filter_by(user_id=g.current_user.id).first()
    groups = student_classes(profile.id) if profile else []
    return render_template("student/classes.html", groups=groups)


@main.route("/professor/classes")
@role_required("PROFESSOR")
def professor_my_classes():
    profile = Professors.query.filter_by(user_id=g.current_user.id).first()
    groups = professor_classes(profile.id) if profile else []
    return render_template("professor/classes.html", groups=groups)


@main.route("/professor/results")
@role_required("PROFESSOR")
def professor_results():
    """Own class results with live search and semester filter."""
    profile = professor_results_service.profile_for_user(g.current_user.id)
    query = (request.args.get("q") or "").strip()
    context = (
        professor_results_service.results_page(
            profile.id, semester_raw=request.args.get("semester"), query=query
        )
        if profile
        else {
            "rows": [],
            "total": 0,
            "query": query,
            "semester_id": None,
            "semester_filter": "",
            "semesters": [],
            "is_all": False,
            "summary": {"average": None, "band_label": "", "band_badge": ""},
            "show_score": False,
            "eligible_classes": 0,
            "eligible_submissions": 0,
            "trend": None,
        }
    )
    context["next_url"] = None
    if request.args.get("partial") == "1":
        return render_template("components/professor_results.html", **context)
    return render_template("professor/results.html", **context)


@main.route("/professor/results/<int:evaluation_id>")
@role_required("PROFESSOR")
def professor_class_result(evaluation_id):
    """One class result; another professor's id is a 404, not a 403."""
    profile = professor_results_service.profile_for_user(g.current_user.id)
    page = (
        professor_results_service.class_page(profile.id, evaluation_id)
        if profile
        else None
    )
    if page is None:
        abort(404)
    page["question_count"] = len(page["detail"]["questions"])
    return render_template("professor/result_detail.html", **page)


def dashboard():
    return render_template(
        "dashboard.html",
        welcome_name=full_name(g.current_user),
        **dashboard_context(g.current_user),
    )