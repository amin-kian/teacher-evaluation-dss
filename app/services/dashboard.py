"""Small query helpers behind the dashboard hub tiles.

Every tile value comes from a single function here, so later prompts can add
tiles without touching the dashboard template or the route.
"""

from flask import url_for

from app.extensions import db
from app.models import (
    ClassOfferings,
    Enrollments,
    Professors,
    Students,
    Users,
)
from app.services import evaluations as evaluation_service
from app.services import question_sets as question_set_service
from app.services.semesters import active_semester
from app.services.users import pending_count


ACTIVE = "ACTIVE"


def active_users_count():
    """Number of accounts that can currently sign in (all roles)."""
    return db.session.query(Users.id).filter(Users.status == ACTIVE).count()


def pending_registrations_count():
    """Registrations waiting for administrator approval."""
    return pending_count()


def classes_in_active_semester_count():
    """Class offerings defined for the active semester (0 when none is active)."""
    semester = active_semester()
    if semester is None:
        return 0
    return (
        db.session.query(ClassOfferings.id)
        .filter(ClassOfferings.semester_id == semester.id)
        .count()
    )


def active_semester_title():
    """Title of the active semester, or None when no semester is active."""
    semester = active_semester()
    return semester.title if semester else None


def student_class_count(student_id):
    """Active enrollments of a student in the active semester."""
    semester = active_semester()
    if semester is None:
        return 0
    return (
        db.session.query(Enrollments.id)
        .join(ClassOfferings, Enrollments.class_offering_id == ClassOfferings.id)
        .filter(
            Enrollments.student_id == student_id,
            Enrollments.status == ACTIVE,
            ClassOfferings.semester_id == semester.id,
        )
        .count()
    )


def professor_class_count(professor_id):
    """Classes a professor teaches in the active semester."""
    semester = active_semester()
    if semester is None:
        return 0
    return (
        db.session.query(ClassOfferings.id)
        .filter(
            ClassOfferings.professor_id == professor_id,
            ClassOfferings.semester_id == semester.id,
        )
        .count()
    )


def professor_active_semester_score(professor_id):
    """Overall weighted score of the active semester (``None`` when hidden)."""
    from app.services import scoring

    semester = active_semester()
    if semester is None:
        return None
    score = scoring.professor_score(professor_id, semester_id=semester.id)
    return score["average"] if score else None


def _score_text(score):
    """Two-decimal score for a tile, or «—» while the rule hides every number."""
    return "—" if score is None else str(score)


def _tile(key, label, value, icon, url=None, accent=False):
    return {
        "key": key,
        "label": label,
        "value": value,
        "icon": icon,
        "url": url,
        "accent": accent,
    }


def admin_tiles():
    """Tiles for the administrator hub: users, approvals, active semester."""
    pending = pending_registrations_count()
    tiles = [
        _tile(
            "active_users",
            "کاربران فعال",
            active_users_count(),
            "users",
            url_for("admin.users_list", status="ACTIVE"),
        ),
        _tile(
            "pending_approvals",
            "ثبت‌نام‌های در انتظار تایید",
            pending,
            "user-check",
            url_for("admin.approvals") if pending else None,
            accent=pending > 0,
        ),
        _tile(
            "active_semester_classes",
            "کلاس‌های نیم‌سال فعال",
            classes_in_active_semester_count(),
            "presentation",
            url_for("academic.classes_list"),
        ),
        _tile(
            "open_evaluations",
            "ارزشیابی‌های باز",
            evaluation_service.open_evaluations_count(),
            "eye",
            url_for("evaluation.evaluations_list", state="OPEN"),
        ),
        _tile(
            "scheduled_evaluations",
            "ارزشیابی‌های زمان‌بندی‌شده",
            evaluation_service.scheduled_evaluations_count(),
            "calendar",
            url_for("evaluation.evaluations_list", state="SCHEDULED"),
        ),
        _tile(
            "published_question_sets",
            "پرسش‌نامه‌های منتشرشده",
            question_set_service.published_count(),
            "list-checks",
            url_for("evaluation.question_sets_list"),
        ),
    ]
    from app.services import scoring

    semester = active_semester()
    overview = (
        scoring.semester_overview(semester_id=semester.id) if semester else None
    )
    average = (
        str(overview["average"])
        if overview and overview["visible"] and overview["average"] is not None
        else "—"
    )
    participation = (
        f"{overview['participation_rate']}%"
        if overview and overview["total_classes"]
        else "—"
    )
    tiles.append(
        _tile(
            "semester_average",
            "میانگین کل نیم‌سال فعال",
            average,
            "circle-check",
            url_for("reports.overview"),
        )
    )
    tiles.append(
        _tile(
            "participation_rate",
            "نرخ مشارکت",
            participation,
            "list-checks",
            url_for("reports.overview"),
        )
    )
    from app.services import decisions as decision_service

    pending_recommendations = decision_service.pending_review_count_active()
    tiles.append(
        _tile(
            "pending_recommendations",
            "پیشنهادهای در انتظار بررسی",
            "—" if pending_recommendations is None else pending_recommendations,
            "clipboard-list",
            url_for("decisions.index", review_status="PENDING"),
            accent=bool(pending_recommendations),
        )
    )
    title = active_semester_title()
    if title:
        tiles.append(
            _tile(
                "active_semester",
                "نیم‌سال فعال",
                title,
                "calendar",
                url_for("academic.semesters_list"),
            )
        )
    return tiles


def dashboard_context(user):
    """Everything the hub template needs besides the navigation registry."""
    if user.role == "ADMIN":
        return {
            "tiles": admin_tiles(),
            "semester_warning": active_semester_title() is None,
            "my_classes_count": None,
        }
    if user.role == "STUDENT":
        profile = db.session.query(Students).filter_by(user_id=user.id).first()
        count = student_class_count(profile.id) if profile else 0
        pending = evaluation_service.student_pending_count(profile.id) if profile else 0
        return {
            "tiles": [
                _tile(
                    "my_classes",
                    "کلاس‌های من در نیم‌سال فعال",
                    count,
                    "graduation-cap",
                    url_for("main.student_my_classes"),
                ),
                _tile(
                    "pending_evaluations",
                    "ارزشیابی‌های باقی‌مانده",
                    pending,
                    "list-checks",
                    url_for("student.evaluations_list"),
                    accent=pending > 0,
                ),
            ],
            "semester_warning": False,
            "my_classes_count": count,
        }
    profile = db.session.query(Professors).filter_by(user_id=user.id).first()
    count = professor_class_count(profile.id) if profile else 0
    score = professor_active_semester_score(profile.id) if profile else None
    return {
        "tiles": [
            _tile(
                "my_classes",
                "کلاس‌های من در نیم‌سال فعال",
                count,
                "presentation",
                url_for("main.professor_my_classes"),
            ),
            _tile(
                "my_score",
                "امتیاز ارزشیابی نیم‌سال فعال",
                _score_text(score),
                "circle-check",
                url_for("main.professor_results"),
            ),
        ],
        "semester_warning": False,
        "my_classes_count": count,
    }
