from functools import wraps

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash
from sqlalchemy import func

from app.extensions import db
from app.models import Professors, Students, Users
from app.services.login_throttle import BLOCKED_MESSAGE
from app.services.text import normalize_search
from app.services.users import DuplicateUserCode, UserServiceError, create_user
from app.services.validation import validate_code


auth = Blueprint("auth", __name__)
ROLE_DASHBOARDS = {
    "ADMIN": "main.admin_dashboard",
    "PROFESSOR": "main.professor_dashboard",
    "STUDENT": "main.student_dashboard",
}


def dashboard_endpoint(role):
    return ROLE_DASHBOARDS[role]


def full_name(user):
    if user.role == "ADMIN":
        return "مدیر سیستم"
    profile_model = Students if user.role == "STUDENT" else Professors
    profile = db.session.query(profile_model).filter_by(user_id=user.id).first()
    return f"{profile.first_name} {profile.last_name}" if profile else user.username


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.current_user is None:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped_view


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped_view(*args, **kwargs):
            if g.current_user.role not in roles:
                return render_template("403.html"), 403
            return view(*args, **kwargs)

        return wrapped_view

    return decorator


@auth.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user is not None:
        return redirect(url_for(dashboard_endpoint(g.current_user.role)))
    error = None
    field_errors = {}
    if request.method == "POST":
        raw_username = request.form.get("code", "")
        throttle_key = raw_username.strip().lower()
        client_ip = request.remote_addr or "unknown"
        throttle = current_app.extensions["login_throttle"]
        if throttle.is_blocked(throttle_key, client_ip):
            flash(BLOCKED_MESSAGE, "error")
            return render_template("login.html", username=raw_username)
        if raw_username == "admin":
            username = "admin"
        else:
            try:
                username = validate_code(raw_username)
            except ValueError:
                username = ""
        password = request.form.get("password", "")
        user = (
            db.session.query(Users)
            .filter(func.lower(Users.username) == username.lower())
            .first()
            if username
            else None
        )
        # Credentials are checked before the account status is revealed.
        if user is None or not check_password_hash(user.password_hash, password):
            throttle.record_failure(throttle_key, client_ip)
            error = "نام کاربری یا گذرواژه نادرست است."
        elif user.status == "PENDING":
            throttle.record_failure(throttle_key, client_ip)
            error = "حساب شما هنوز توسط مدیر تایید نشده است."
        elif user.status == "REJECTED":
            throttle.record_failure(throttle_key, client_ip)
            error = "ثبت‌نام شما رد شده است. با مدیر تماس بگیرید."
        elif user.status == "DISABLED":
            throttle.record_failure(throttle_key, client_ip)
            error = "حساب شما غیرفعال شده است."
        else:
            throttle.reset(throttle_key, client_ip)
            session.clear()
            session.permanent = True
            session["user_id"] = user.id
            session["role"] = user.role
            return redirect(url_for(dashboard_endpoint(user.role)))

        flash(error, "error")
    return render_template(
        "login.html", username=request.form.get("code", "") if request.method == "POST" else ""
    )


@auth.route("/register", methods=["GET", "POST"])
def register():
    values = request.form if request.method == "POST" else {}
    error = None
    field_errors = {}
    if request.method == "POST":
        role = request.form.get("role", "")
        if request.form.get("password") != request.form.get("confirm_password"):
            error = "گذرواژه و تکرار آن یکسان نیستند."
            field_errors["confirm_password"] = error
        else:
            try:
                create_user(
                    role=role,
                    code=request.form.get("code", ""),
                    password=request.form.get("password", ""),
                    first_name=request.form.get("first_name", ""),
                    last_name=request.form.get("last_name", ""),
                    status="PENDING",
                )
            except DuplicateUserCode:
                prior = Users.query.filter(
                    func.lower(Users.username)
                    == normalize_search(request.form.get("code", "")).lower()
                ).first()
                if prior and prior.status == "REJECTED":
                    error = "این کد قبلاً ثبت شده است. برای پیگیری با مدیر تماس بگیرید."
                else:
                    error = "این کد قبلاً ثبت شده است."
                field_errors["code"] = error
            except UserServiceError as service_error:
                error = str(service_error)
                if service_error.field:
                    field_errors[service_error.field] = error
                elif error.startswith("کد فقط"):
                    field_errors["code"] = error
                elif error.startswith("گذرواژه باید"):
                    field_errors["password"] = error
                elif error.startswith("نام فقط"):
                    field_errors["first_name"] = error
            if error is None:
                return render_template("auth/registration_complete.html")
    return render_template("auth/register.html", values=values, error=error, field_errors=field_errors)


@auth.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("با موفقیت از سامانه خارج شدید.", "success")
    return redirect(url_for("auth.login"))