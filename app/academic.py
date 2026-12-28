import jdatetime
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
from app.models import (
    ClassOfferings,
    Courses,
    Departments,
    Enrollments,
    Professors,
    Semesters,
    Students,
    Users,
)
from app.services import classes as class_service
from app.services import courses as course_service
from app.services import departments as department_service
from app.services import enrollments as enrollment_service
from app.services import semesters as semester_service
from app.services.errors import ServiceError
from app.services.page_nav import safe_next_url
from app.services.users import search_active_professors, search_active_students


academic = Blueprint("academic", __name__, url_prefix="/admin")
PAGE_SIZE = 15


def _page_number():
    try:
        return max(int(request.args.get("page", "1")), 1)
    except (TypeError, ValueError):
        return 1


def _status_filter():
    value = (request.args.get("status") or "").upper()
    return value if value in {"ACTIVE", "INACTIVE"} else ""


def _page_count(total):
    return max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)


def _render_list(page_template, fragment_template, context):
    if request.args.get("partial") == "1":
        return render_template(fragment_template, **context)
    return render_template(page_template, **context)


def _list_redirect(endpoint, keys=("q", "status", "page")):
    params = {}
    for key in keys:
        value = request.args.get(key)
        if value and not (key == "page" and value == "1"):
            params[key] = value
    return redirect(url_for(endpoint, **params))


def _next_or(endpoint, **values):
    """Return the caller's list URL when it round-tripped through the form."""
    return safe_next_url(request.form.get("next"), url_for(endpoint, **values))


def _extract_date(form, prefix, short):
    def first(*names):
        for name in names:
            if name in form:
                return form.get(name, "")
        return ""

    year = first(f"{prefix}_year", f"{short}_year")
    month = first(f"{prefix}_month", f"{short}_month")
    day = first(f"{prefix}_day", f"{short}_day")
    if not year and not month and not day:
        combined = form.get(prefix) or form.get(short) or ""
        if combined:
            try:
                return semester_service.split_jalali_date(combined)
            except ValueError:
                return (combined, "", "")
    return year, month, day


def _form_date_values(form):
    start = _extract_date(form, "start_date", "start")
    end = _extract_date(form, "end_date", "end")
    return {
        "title": form.get("title", ""),
        "start_date_year": start[0],
        "start_date_month": start[1],
        "start_date_day": start[2],
        "end_date_year": end[0],
        "end_date_month": end[1],
        "end_date_day": end[2],
    }


def _semester_initial_values(semester=None):
    if semester is not None:
        start = semester_service.to_jalali_parts(semester.start_date)
        end = semester_service.to_jalali_parts(semester.end_date)
        return {
            "title": semester.title,
            "start_date_year": start[0],
            "start_date_month": start[1],
            "start_date_day": start[2],
            "end_date_year": end[0],
            "end_date_month": end[1],
            "end_date_day": end[2],
        }
    today = jdatetime.date.today()
    return {
        "title": "",
        "start_date_year": today.year,
        "start_date_month": 1,
        "start_date_day": 1,
        "end_date_year": today.year,
        "end_date_month": 6,
        "end_date_day": 31,
    }


def _semester_form_context(values, field_errors=None, error=None):
    return {
        "values": values,
        "field_errors": field_errors or {},
        "error": error,
        "month_names": semester_service.JALALI_MONTHS,
        "years": semester_service.JALALI_YEARS,
        "days": semester_service.JALALI_DAYS,
    }


def _person_lookup(model, value):
    try:
        return db.session.get(model, int(value))
    except (TypeError, ValueError):
        return None


def _course_form_context(values, course=None, field_errors=None, error=None):
    current_id = course.department_id if course is not None else None
    return {
        "values": values,
        "course": course,
        "departments": department_service.department_choices(include_id=current_id),
        "field_errors": field_errors or {},
        "error": error,
    }


def _class_form_context(values, offering=None, field_errors=None, error=None):
    include_course = offering.course_id if offering is not None else None
    include_professor = offering.professor_id if offering is not None else None
    include_semester = offering.semester_id if offering is not None else None
    selected_course = _person_lookup(Courses, values.get("course_id"))
    selected_professor = _person_lookup(Professors, values.get("professor_id"))
    return {
        "values": values,
        "offering": offering,
        "courses": course_service.course_choices(include_id=include_course),
        "professors": class_service.professor_choices_for_class(
            include_id=include_professor
        ),
        "semesters": semester_service.semester_choices_for_class(
            include_id=include_semester
        ),
        "selected_course": selected_course,
        "selected_professor": selected_professor,
        "field_errors": field_errors or {},
        "error": error,
    }


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------


@academic.route("/departments")
@role_required("ADMIN")
def departments_list():
    query = request.args.get("q", "").strip()
    status_filter = _status_filter()
    page = _page_number()
    rows, total = department_service.list_departments(
        query=query, status=status_filter, page=page, per_page=PAGE_SIZE
    )
    page_count = _page_count(total)
    context = {
        "rows": rows,
        "total": total,
        "query": query,
        "status_filter": status_filter,
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list(
        "admin/departments.html", "components/department_results.html", context
    )


@academic.route("/departments/new", methods=["GET", "POST"])
@role_required("ADMIN")
def department_new():
    values = request.form if request.method == "POST" else {"name": "", "code": ""}
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            department_service.create_department(
                name=request.form.get("name", ""),
                code=request.form.get("code", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "name"] = error
        else:
            flash("گروه آموزشی با موفقیت ایجاد شد.", "success")
            return redirect(_next_or("academic.departments_list"))
    return render_template(
        "admin/department_form.html",
        department=None,
        values=values,
        error=error,
        field_errors=field_errors,
    )


@academic.route("/departments/<int:department_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def department_edit(department_id):
    department = db.get_or_404(Departments, department_id)
    values = (
        request.form
        if request.method == "POST"
        else {"name": department.name, "code": department.code}
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            department_service.update_department(
                department,
                name=request.form.get("name", ""),
                code=request.form.get("code", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "name"] = error
        else:
            flash("گروه آموزشی به‌روزرسانی شد.", "success")
            return redirect(_next_or("academic.departments_list"))
    return render_template(
        "admin/department_form.html",
        department=department,
        values=values,
        error=error,
        field_errors=field_errors,
    )


@academic.route("/departments/<int:department_id>/status", methods=["POST"])
@academic.route("/departments/<int:department_id>/toggle", methods=["POST"])
@role_required("ADMIN")
def department_toggle(department_id):
    department = db.get_or_404(Departments, department_id)
    department_service.toggle_department(department)
    flash(
        "گروه آموزشی فعال شد." if department.is_active else "گروه آموزشی غیرفعال شد.",
        "success",
    )
    return _list_redirect("academic.departments_list")


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------


@academic.route("/courses")
@role_required("ADMIN")
def courses_list():
    query = request.args.get("q", "").strip()
    status_filter = _status_filter()
    department_raw = request.args.get("department", request.args.get("department_id", ""))
    try:
        department_filter = int(department_raw) if department_raw else None
    except (TypeError, ValueError):
        department_filter = None
    page = _page_number()
    rows, total = course_service.list_courses(
        query=query,
        department_id=department_filter,
        status=status_filter,
        page=page,
        per_page=PAGE_SIZE,
    )
    page_count = _page_count(total)
    context = {
        "rows": rows,
        "total": total,
        "query": query,
        "status_filter": status_filter,
        "department_filter": department_filter or "",
        "departments": department_service.all_departments(),
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list(
        "admin/courses.html", "components/course_results.html", context
    )


@academic.route("/courses/new", methods=["GET", "POST"])
@role_required("ADMIN")
def course_new():
    values = (
        request.form
        if request.method == "POST"
        else {"department_id": "", "name": "", "course_code": ""}
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            course_service.create_course(
                department_id=request.form.get("department_id", ""),
                name=request.form.get("name", ""),
                course_code=request.form.get("course_code", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "name"] = error
        else:
            flash("درس با موفقیت ایجاد شد.", "success")
            return redirect(_next_or("academic.courses_list"))
    return render_template(
        "admin/course_form.html",
        **_course_form_context(values, field_errors=field_errors, error=error),
    )


@academic.route("/courses/<int:course_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def course_edit(course_id):
    course = db.get_or_404(Courses, course_id)
    values = (
        request.form
        if request.method == "POST"
        else {
            "department_id": course.department_id,
            "name": course.name,
            "course_code": course.course_code,
        }
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            course_service.update_course(
                course,
                department_id=request.form.get("department_id", ""),
                name=request.form.get("name", ""),
                course_code=request.form.get("course_code", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "name"] = error
        else:
            flash("درس به‌روزرسانی شد.", "success")
            return redirect(_next_or("academic.courses_list"))
    return render_template(
        "admin/course_form.html",
        **_course_form_context(
            values, course=course, field_errors=field_errors, error=error
        ),
    )


@academic.route("/courses/<int:course_id>/status", methods=["POST"])
@academic.route("/courses/<int:course_id>/toggle", methods=["POST"])
@role_required("ADMIN")
def course_toggle(course_id):
    course = db.get_or_404(Courses, course_id)
    course_service.toggle_course(course)
    flash("درس فعال شد." if course.is_active else "درس غیرفعال شد.", "success")
    return _list_redirect(
        "academic.courses_list", keys=("q", "department", "status", "page")
    )


# ---------------------------------------------------------------------------
# Semesters
# ---------------------------------------------------------------------------


@academic.route("/semesters")
@role_required("ADMIN")
def semesters_list():
    query = request.args.get("q", "").strip()
    status_filter = _status_filter()
    page = _page_number()
    rows, total = semester_service.list_semesters(
        query=query, status=status_filter, page=page, per_page=PAGE_SIZE
    )
    page_count = _page_count(total)
    context = {
        "rows": rows,
        "total": total,
        "query": query,
        "status_filter": status_filter,
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list(
        "admin/semesters.html", "components/semester_results.html", context
    )


@academic.route("/semesters/new", methods=["GET", "POST"])
@role_required("ADMIN")
def semester_new():
    values = (
        _form_date_values(request.form)
        if request.method == "POST"
        else _semester_initial_values()
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        start = _extract_date(request.form, "start_date", "start")
        end = _extract_date(request.form, "end_date", "end")
        active_value = request.form.get("is_active")
        is_active = active_value in {"1", "true", "on", "ACTIVE", "True", "yes"}
        try:
            semester_service.create_semester_from_jalali(
                title=request.form.get("title", ""),
                start_year=start[0],
                start_month=start[1],
                start_day=start[2],
                end_year=end[0],
                end_month=end[1],
                end_day=end[2],
                is_active=is_active,
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "title"] = error
        else:
            flash("نیم‌سال با موفقیت ایجاد شد.", "success")
            return redirect(_next_or("academic.semesters_list"))
    return render_template(
        "admin/semester_form.html",
        semester=None,
        **_semester_form_context(values, field_errors, error),
    )


@academic.route("/semesters/<int:semester_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def semester_edit(semester_id):
    semester = db.get_or_404(Semesters, semester_id)
    values = (
        _form_date_values(request.form)
        if request.method == "POST"
        else _semester_initial_values(semester)
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        start = _extract_date(request.form, "start_date", "start")
        end = _extract_date(request.form, "end_date", "end")
        active_value = request.form.get("is_active")
        is_active = None
        if active_value is not None:
            is_active = active_value in {"1", "true", "on", "ACTIVE", "True", "yes"}
        try:
            semester_service.update_semester_from_jalali(
                semester,
                title=request.form.get("title", ""),
                start_year=start[0],
                start_month=start[1],
                start_day=start[2],
                end_year=end[0],
                end_month=end[1],
                end_day=end[2],
                is_active=is_active,
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "title"] = error
        else:
            flash("نیم‌سال به‌روزرسانی شد.", "success")
            return redirect(_next_or("academic.semesters_list"))
    return render_template(
        "admin/semester_form.html",
        semester=semester,
        **_semester_form_context(values, field_errors, error),
    )


@academic.route("/semesters/<int:semester_id>/status", methods=["POST"])
@academic.route("/semesters/<int:semester_id>/toggle", methods=["POST"])
@role_required("ADMIN")
def semester_toggle(semester_id):
    semester = db.get_or_404(Semesters, semester_id)
    semester_service.toggle_semester(semester)
    if semester.is_active:
        flash("نیم‌سال فعال شد و نیم‌سال فعال قبلی در صورت وجود غیرفعال شد.", "success")
    else:
        flash("نیم‌سال غیرفعال شد.", "success")
    return _list_redirect("academic.semesters_list")


# ---------------------------------------------------------------------------
# Classes
# ---------------------------------------------------------------------------


def _resolve_semester_filter():
    raw = request.args.get("semester")
    if raw is None:
        raw = request.args.get("semester_id")
    active = semester_service.active_semester()
    if raw is None or raw == "":
        return str(active.id) if active else "all"
    if raw == "all":
        return "all"
    try:
        semester = db.session.get(Semesters, int(raw))
    except (TypeError, ValueError):
        return "all"
    return str(semester.id) if semester is not None else "all"


@academic.route("/classes")
@role_required("ADMIN")
def classes_list():
    query = request.args.get("q", "").strip()
    status_filter = _status_filter()
    department_raw = request.args.get("department", request.args.get("department_id", ""))
    try:
        department_filter = int(department_raw) if department_raw else None
    except (TypeError, ValueError):
        department_filter = None
    semester_filter = _resolve_semester_filter()
    semester_id = None if semester_filter == "all" else int(semester_filter)
    page = _page_number()
    rows, total = class_service.list_classes(
        query=query,
        semester_id=semester_id,
        department_id=department_filter,
        status=status_filter,
        page=page,
        per_page=PAGE_SIZE,
    )
    page_count = _page_count(total)
    context = {
        "rows": rows,
        "total": total,
        "query": query,
        "status_filter": status_filter,
        "department_filter": department_filter or "",
        "semester_filter": semester_filter,
        "semesters": semester_service.all_semesters(),
        "departments": department_service.all_departments(),
        "page": min(page, page_count),
        "page_count": page_count,
    }
    return _render_list("admin/classes.html", "components/class_results.html", context)


@academic.route("/classes/new", methods=["GET", "POST"])
@role_required("ADMIN")
def class_new():
    values = (
        request.form
        if request.method == "POST"
        else {"course_id": "", "professor_id": "", "semester_id": "", "class_code": ""}
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            class_service.create_class(
                course_id=request.form.get("course_id", ""),
                professor_id=request.form.get("professor_id", ""),
                semester_id=request.form.get("semester_id", ""),
                class_code=request.form.get("class_code", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "course_id"] = error
        else:
            flash("کلاس با موفقیت ایجاد شد.", "success")
            return redirect(_next_or("academic.classes_list"))
    return render_template(
        "admin/class_form.html",
        **_class_form_context(values, field_errors=field_errors, error=error),
    )


@academic.route("/classes/<int:class_id>/edit", methods=["GET", "POST"])
@role_required("ADMIN")
def class_edit(class_id):
    offering = db.get_or_404(ClassOfferings, class_id)
    values = (
        request.form
        if request.method == "POST"
        else {
            "course_id": offering.course_id,
            "professor_id": offering.professor_id,
            "semester_id": offering.semester_id,
            "class_code": offering.class_code,
        }
    )
    field_errors = {}
    error = None
    if request.method == "POST":
        try:
            class_service.update_class(
                offering,
                course_id=request.form.get("course_id", ""),
                professor_id=request.form.get("professor_id", ""),
                semester_id=request.form.get("semester_id", ""),
                class_code=request.form.get("class_code", ""),
            )
        except ServiceError as exc:
            error = str(exc)
            field_errors[exc.field or "course_id"] = error
        else:
            flash("کلاس به‌روزرسانی شد.", "success")
            return redirect(
                _next_or("academic.class_detail", class_id=offering.id)
            )
    return render_template(
        "admin/class_form.html",
        **_class_form_context(
            values, offering=offering, field_errors=field_errors, error=error
        ),
    )


@academic.route("/classes/<int:class_id>/status", methods=["POST"])
@academic.route("/classes/<int:class_id>/toggle", methods=["POST"])
@role_required("ADMIN")
def class_toggle(class_id):
    offering = db.get_or_404(ClassOfferings, class_id)
    class_service.toggle_class(offering)
    flash("کلاس فعال شد." if offering.is_active else "کلاس غیرفعال شد.", "success")
    return _list_redirect(
        "academic.classes_list",
        keys=("q", "semester", "department", "status", "page"),
    )


def _class_detail_redirect(class_id):
    params = {}
    for key in ("q", "status", "page"):
        value = request.args.get(key)
        if value and not (key == "page" and value == "1"):
            params[key] = value
    return redirect(url_for("academic.class_detail", class_id=class_id, **params))


@academic.route("/classes/<int:class_id>")
@role_required("ADMIN")
def class_detail(class_id):
    summary = class_service.get_class_summary(class_id)
    if summary is None:
        abort(404)
    (
        offering,
        course,
        department,
        professor,
        semester,
        professor_status,
        active_count,
    ) = summary
    query = request.args.get("q", "").strip()
    status_filter = (request.args.get("status") or "").upper()
    if status_filter not in {
        enrollment_service.ACTIVE,
        enrollment_service.DROPPED,
    }:
        status_filter = ""
    page = _page_number()
    rows, total = enrollment_service.list_roster(
        class_id,
        query=query,
        status=status_filter,
        page=page,
        per_page=PAGE_SIZE,
    )
    page_count = _page_count(total)
    context = {
        "offering": offering,
        "course": course,
        "department": department,
        "professor": professor,
        "semester": semester,
        "professor_status": professor_status,
        "active_count": active_count,
        "rows": rows,
        "total": total,
        "query": query,
        "status_filter": status_filter,
        "page": min(page, page_count),
        "page_count": page_count,
    }
    if request.args.get("partial") == "1":
        return render_template("components/roster_results.html", **context)
    return render_template("admin/class_detail.html", **context)


@academic.route("/classes/<int:class_id>/enrollments/add", methods=["POST"])
@academic.route("/classes/<int:class_id>/enroll", methods=["POST"])
@academic.route("/classes/<int:class_id>/enrollments", methods=["POST"])
@role_required("ADMIN")
def enrollment_add(class_id):
    db.get_or_404(ClassOfferings, class_id)
    try:
        _, outcome = enrollment_service.add_student(
            class_offering_id=class_id,
            student_id=request.form.get("student_id", ""),
        )
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(
            "دانشجو با موفقیت به کلاس افزوده شد."
            if outcome == "added"
            else "دانشجو مجدداً به کلاس افزوده شد.",
            "success",
        )
    return _class_detail_redirect(class_id)


@academic.route("/classes/<int:class_id>/bulk-enroll", methods=["POST"])
@academic.route("/classes/<int:class_id>/enrollments/bulk", methods=["POST"])
@role_required("ADMIN")
def enrollment_bulk(class_id):
    db.get_or_404(ClassOfferings, class_id)
    raw_text = request.form.get(
        "codes",
        request.form.get("student_codes", request.form.get("student_numbers", "")),
    )
    if not enrollment_service.parse_bulk_codes(raw_text):
        flash("هیچ شماره دانشجویی وارد نشده است.", "error")
        return _class_detail_redirect(class_id)
    try:
        summary = enrollment_service.bulk_add_students(
            class_offering_id=class_id, raw_text=raw_text
        )
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(
            enrollment_service.format_bulk_summary(summary),
            "success" if summary["added"] or summary["already_enrolled"] else "info",
        )
    return _class_detail_redirect(class_id)


@academic.route(
    "/classes/<int:class_id>/enrollments/<int:enrollment_id>/remove",
    methods=["POST"],
)
@academic.route("/enrollments/<int:enrollment_id>/drop", methods=["POST"])
@academic.route(
    "/classes/<int:class_id>/enrollments/<int:enrollment_id>/drop",
    methods=["POST"],
)
@role_required("ADMIN")
def enrollment_drop(class_id=None, enrollment_id=None):
    enrollment = db.get_or_404(Enrollments, enrollment_id)
    if class_id is not None and enrollment.class_offering_id != class_id:
        abort(404)
    enrollment_service.drop_enrollment(enrollment)
    flash("دانشجو از کلاس حذف شد و وضعیت او «حذف‌شده» شد.", "success")
    return _class_detail_redirect(enrollment.class_offering_id)


@academic.route("/enrollments/<int:enrollment_id>/restore", methods=["POST"])
@academic.route(
    "/classes/<int:class_id>/enrollments/<int:enrollment_id>/restore",
    methods=["POST"],
)
@role_required("ADMIN")
def enrollment_restore(class_id=None, enrollment_id=None):
    enrollment = db.get_or_404(Enrollments, enrollment_id)
    if class_id is not None and enrollment.class_offering_id != class_id:
        abort(404)
    enrollment_service.restore_enrollment(enrollment)
    flash("دانشجو به کلاس بازگردانده شد.", "success")
    return _class_detail_redirect(enrollment.class_offering_id)


# ---------------------------------------------------------------------------
# Search-select JSON endpoints
# ---------------------------------------------------------------------------


def _person_payload(profile, code):
    full_name = f"{profile.first_name} {profile.last_name}"
    return {
        "id": profile.id,
        "code": code,
        "first_name": profile.first_name,
        "last_name": profile.last_name,
        "name": full_name,
        "full_name": full_name,
        "label": full_name,
        "display": f"{full_name} — {code}",
    }


@academic.route("/api/professors")
@role_required("ADMIN")
def api_professors():
    rows = search_active_professors(request.args.get("q", ""), limit=20)
    return jsonify(
        [_person_payload(professor, professor.personnel_code) for professor, _ in rows]
    )


@academic.route("/api/students")
@role_required("ADMIN")
def api_students():
    rows = search_active_students(request.args.get("q", ""), limit=20)
    return jsonify(
        [_person_payload(student, student.student_number) for student, _ in rows]
    )


@academic.route("/api/courses")
@role_required("ADMIN")
def api_courses():
    rows = course_service.search_active_courses(request.args.get("q", ""), limit=20)
    return jsonify(
        [
            {
                "id": course.id,
                "code": course.course_code,
                "name": course.name,
                "full_name": course.name,
                "label": course.name,
                "display": f"{course.name} — {course.course_code}",
            }
            for course in rows
        ]
    )