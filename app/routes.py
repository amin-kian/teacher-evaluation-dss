from flask import Blueprint, g, redirect, render_template, url_for

from app.auth import ROLE_DASHBOARDS, full_name, role_required
from app.models import Professors, Students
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


def dashboard():
    return render_template(
        "dashboard.html",
        welcome_name=full_name(g.current_user),
        **dashboard_context(g.current_user),
    )