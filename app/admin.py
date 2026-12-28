from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import role_required
from app.extensions import db
from app.models import Professors, Students, Users
from app.services.users import (
    DuplicateUserCode,
    UserServiceError,
    approve_user,
    create_user,
    list_users,
    reset_password,
    set_status,
    update_user,
)
from app.services.page_nav import safe_next_url
from app.services.text import normalize_search


admin = Blueprint("admin", __name__, url_prefix="/admin")
ROLES = {"STUDENT", "PROFESSOR"}
STATUSES = {"PENDING", "ACTIVE", "REJECTED", "DISABLED"}
PAGE_SIZE = 15


def _list_filters(*, approvals=False):
    roles = ROLES if approvals else {"ADMIN", *ROLES}
    role = request.args.get("role", "")
    status = request.args.get("status", "")
    try:
        page = max(int(request.args.get("page", "1")), 1)
    except ValueError:
        page = 1
    return {
        "query": normalize_search(request.args.get("q", "")),
        "role_filter": role if role in roles else "",
        "status_filter": status if not approvals and status in STATUSES else "",
        "page": page,
    }


def _list_response(endpoint, *, approvals=False):
    context = _list_filters(approvals=approvals)
    users, total = list_users(
        query=context["query"],
        role=context["role_filter"],
        status="PENDING" if approvals else context["status_filter"],
        page=context["page"],
        per_page=PAGE_SIZE,
    )
    page_count = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    context.update(users=users, total=total, page_count=page_count, page=min(context["page"], page_count))
    if request.args.get("partial") == "1":
        results = "approval_results" if approvals else "user_results"
        return render_template(f"components/{results}.html", **context)
    return render_template(f"admin/{endpoint}.html", **context)


def _list_redirect(endpoint, *, approvals=False):
    filters = _list_filters(approvals=approvals)
    _, total = list_users(
        query=filters["query"],
        role=filters["role_filter"],
        status="PENDING" if approvals else filters["status_filter"],
        page=1,
        per_page=1,
    )
    last_page = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(filters["page"], last_page)
    params = {"q": filters["query"], "role": filters["role_filter"], "status": filters["status_filter"]}
    if page > 1:
        params["page"] = page
    return redirect(url_for(endpoint, **{key: value for key, value in params.items() if value}))


def _error_text(error):
    return str(error) if str(error) != "duplicate" else "این کد قبلاً ثبت شده است."


def _next_or(endpoint, **values):
    """Return the caller's list URL when it round-tripped through the form."""
    return safe_next_url(request.form.get("next"), url_for(endpoint, **values))


@admin.route("/users")
@role_required("ADMIN")
def users_list():
    return _list_response("users")


@admin.route("/users/new", methods=["GET", "POST"])
@role_required("ADMIN")
def new_user():
    values = request.form if request.method == "POST" else {}
    error = None
    field_errors = {}
    if request.method == "POST":
        try:
            create_user(
                role=request.form.get("role", ""),
                code=request.form.get("code", ""),
                password=request.form.get("password", ""),
                first_name=request.form.get("first_name", ""),
                last_name=request.form.get("last_name", ""),
                status="ACTIVE",
            )
        except (UserServiceError, DuplicateUserCode) as service_error:
            error = _error_text(service_error)
            if getattr(service_error, "field", None):
                field_errors[service_error.field] = error
            elif error.startswith("کد فقط") or error.startswith("این کد قبلاً"):
                field_errors["code"] = error
            elif error.startswith("گذرواژه باید"):
                field_errors["password"] = error
            elif error.startswith("نام فقط"):
                field_errors["first_name"] = error
        if error is None:
            flash("حساب کاربری با موفقیت ایجاد شد.", "success")
            return redirect(_next_or("admin.users_list"))
    return render_template("admin/new_user.html", values=values, error=error, field_errors=field_errors)


@admin.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def edit_user(user_id):
    user = db.get_or_404(Users, user_id)
    if user.role == "ADMIN":
        return render_template("403.html"), 403
    profile_model = Students if user.role == "STUDENT" else Professors
    profile = profile_model.query.filter_by(user_id=user.id).one()
    values = request.form if request.method == "POST" else {
        "first_name": profile.first_name,
        "last_name": profile.last_name,
        "code": user.username,
        "status": user.status,
    }
    error = None
    field_errors = {}
    if request.method == "POST":
        try:
            if user.id == g.current_user.id and request.form.get("status") != user.status:
                raise UserServiceError("نمی‌توانید وضعیت حساب خودتان را تغییر دهید.")
            update_user(
                user,
                first_name=request.form.get("first_name", ""),
                last_name=request.form.get("last_name", ""),
                code=request.form.get("code", ""),
                status=request.form.get("status", ""),
            )
        except (UserServiceError, DuplicateUserCode, ValueError) as service_error:
            error = _error_text(service_error)
            if getattr(service_error, "field", None):
                field_errors[service_error.field] = error
            elif error.startswith("کد فقط") or error.startswith("این کد قبلاً"):
                field_errors["code"] = error
            elif error.startswith("نام فقط"):
                field_errors["first_name"] = error
        if error is None:
            flash("اطلاعات کاربر به‌روزرسانی شد.", "success")
            return redirect(_next_or("admin.users_list"))
    return render_template("admin/edit_user.html", user=user, values=values, error=error, field_errors=field_errors)


@admin.route("/users/<int:user_id>/password", methods=["POST"])
@role_required("ADMIN")
def change_password(user_id):
    user = db.get_or_404(Users, user_id)
    try:
        reset_password(user, request.form.get("password", ""))
    except UserServiceError as error:
        profile_model = Students if user.role == "STUDENT" else Professors
        profile = profile_model.query.filter_by(user_id=user.id).one()
        return render_template(
            "admin/edit_user.html",
            user=user,
            values={
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "code": user.username,
                "status": user.status,
            },
            error=None,
            field_errors={},
            password_error=str(error),
        )
    else:
        flash("گذرواژه با موفقیت تغییر کرد.", "success")
    target = safe_next_url(request.form.get("next"))
    params = {"next": target} if target else {}
    return redirect(url_for("admin.edit_user", user_id=user.id, **params))


@admin.route("/users/<int:user_id>/status", methods=["POST"])
@role_required("ADMIN")
def change_status(user_id):
    user = db.get_or_404(Users, user_id)
    status = request.form.get("status", "")
    try:
        set_status(user, status, acting_user_id=g.current_user.id)
    except UserServiceError as error:
        flash(str(error), "error")
    else:
        flash("وضعیت حساب کاربری تغییر کرد.", "success")
    return _list_redirect("admin.users_list")


@admin.route("/approvals")
@role_required("ADMIN")
def approvals():
    return _list_response("approvals", approvals=True)


@admin.route("/approvals/<int:user_id>/<action>", methods=["POST"])
@role_required("ADMIN")
def decide_approval(user_id, action):
    user = db.get_or_404(Users, user_id)
    if user.status != "PENDING" or action not in {"approve", "reject"}:
        flash("درخواست ثبت‌نام معتبر نیست.", "error")
    else:
        approve_user(user, approved=action == "approve")
        flash("درخواست با موفقیت بررسی شد.", "success")
    return _list_redirect("admin.approvals", approvals=True)


@admin.route("/approvals/bulk-approve", methods=["POST"])
@role_required("ADMIN")
def bulk_approve():
    ids = request.form.getlist("user_ids")
    if ids:
        db.session.query(Users).filter(
            Users.id.in_(ids), Users.status == "PENDING"
        ).update({Users.status: "ACTIVE"}, synchronize_session="fetch")
        db.session.commit()
    flash("درخواست‌های انتخاب‌شده تایید شدند.", "success")
    return _list_redirect("admin.approvals", approvals=True)