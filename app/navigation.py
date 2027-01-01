"""Single source of truth for role-based navigation.

The sidebar, the mobile drawer, the student/professor top navbar and the
dashboard hub cards are all rendered from the registry defined here, so a new
section only needs to be registered once.

Every item is either a ``kind="page"`` entry (a browsable destination that is
listed in the navigation chrome) or a ``kind="action"`` entry (a task such as
"add user" that is offered as a quick action on the dashboard and points at the
page it belongs to through ``parent``). Action entries never show up in the
navigation lists, but they still resolve the active menu entry, so opening a
form keeps its list highlighted.
"""

from dataclasses import dataclass, field

from flask import current_app, g, has_request_context, request, url_for

from app.services.evaluations import student_pending_for_user
from app.services.users import pending_count

ADMIN = "ADMIN"
PROFESSOR = "PROFESSOR"
STUDENT = "STUDENT"

ROLE_LABELS = {
    ADMIN: "مدیر سیستم",
    PROFESSOR: "استاد",
    STUDENT: "دانشجو",
}

ADMIN_ONLY = frozenset({ADMIN})
CLASS_ROLES = frozenset({STUDENT, PROFESSOR})


PAGE = "page"
ACTION = "action"
KINDS = (PAGE, ACTION)


@dataclass(frozen=True)
class NavItem:
    key: str
    label: str
    description: str
    icon: str
    endpoint: str
    roles: frozenset
    badge: str | None = None
    kind: str = PAGE
    parent: str | None = None


@dataclass(frozen=True)
class NavGroup:
    key: str
    label: str
    items: tuple = field(default_factory=tuple)
    roles: frozenset = ADMIN_ONLY


def _item(key, label, description, icon, endpoint, roles, **kwargs):
    return NavItem(
        key=key,
        label=label,
        description=description,
        icon=icon,
        endpoint=endpoint,
        roles=roles,
        **kwargs,
    )


NAV_GROUPS = (
    NavGroup(
        key="users",
        label="کاربران",
        roles=ADMIN_ONLY,
        items=(
            _item(
                "users",
                "لیست کاربران",
                "جست‌وجو، فیلتر و ویرایش حساب‌های سامانه",
                "users",
                "admin.users_list",
                ADMIN_ONLY,
            ),
            _item(
                "approvals",
                "تایید ثبت‌نام‌ها",
                "بررسی درخواست‌های ثبت‌نام در انتظار تایید",
                "user-check",
                "admin.approvals",
                ADMIN_ONLY,
                badge="pending_approvals",
            ),
            _item(
                "user-new",
                "افزودن کاربر",
                "ایجاد حساب فعال برای دانشجو یا استاد",
                "user-plus",
                "admin.new_user",
                ADMIN_ONLY,
                kind=ACTION,
                parent="users",
            ),
        ),
    ),
    NavGroup(
        key="academic",
        label="ساختار آموزشی",
        roles=ADMIN_ONLY,
        items=(
            _item(
                "departments",
                "گروه‌های آموزشی",
                "تعریف و فعال‌سازی گروه‌های آموزشی",
                "building",
                "academic.departments_list",
                ADMIN_ONLY,
            ),
            _item(
                "courses",
                "درس‌ها",
                "مدیریت درس‌های هر گروه آموزشی",
                "book-open",
                "academic.courses_list",
                ADMIN_ONLY,
            ),
            _item(
                "semesters",
                "نیم‌سال‌ها",
                "تعریف نیم‌سال و تعیین نیم‌سال فعال",
                "calendar",
                "academic.semesters_list",
                ADMIN_ONLY,
            ),
            _item(
                "classes",
                "کلاس‌ها",
                "کلاس‌های ارائه‌شده و فهرست دانشجویان",
                "presentation",
                "academic.classes_list",
                ADMIN_ONLY,
            ),
            _item(
                "class-new",
                "کلاس جدید",
                "تعریف کلاس تازه برای نیم‌سال فعال",
                "plus",
                "academic.class_new",
                ADMIN_ONLY,
                kind=ACTION,
                parent="classes",
            ),
        ),
    ),
    NavGroup(
        key="evaluation",
        label="ارزشیابی",
        roles=ADMIN_ONLY,
        items=(
            _item(
                "question-sets",
                "مجموعه سؤالات",
                "ساخت و انتشار پرسش‌نامه‌های ارزشیابی",
                "clipboard-list",
                "evaluation.question_sets_list",
                ADMIN_ONLY,
            ),
            _item(
                "evaluations",
                "ارزشیابی‌ها",
                "زمان‌بندی ارزشیابی کلاس‌ها و مشاهده نتایج",
                "list-checks",
                "evaluation.evaluations_list",
                ADMIN_ONLY,
            ),
            _item(
                "question-set-new",
                "مجموعه سؤال جدید",
                "ایجاد مجموعه سؤال و افزودن پرسش‌ها",
                "plus",
                "evaluation.question_set_new",
                ADMIN_ONLY,
                kind=ACTION,
                parent="question-sets",
            ),
            _item(
                "evaluation-new",
                "ارزشیابی جدید",
                "زمان‌بندی ارزشیابی تازه برای یک کلاس",
                "plus",
                "evaluation.evaluation_new",
                ADMIN_ONLY,
                kind=ACTION,
                parent="evaluations",
            ),
        ),
    ),
    NavGroup(
        key="reports",
        label="گزارش‌ها",
        roles=ADMIN_ONLY,
        items=(
            _item(
                "report-overview",
                "نمای کلی گزارش‌ها",
                "میانگین، مشارکت و توزیع پاسخ‌های ارزشیابی‌ها",
                "clipboard-list",
                "reports.overview",
                ADMIN_ONLY,
            ),
            _item(
                "report-professors",
                "مقایسه اساتید",
                "رتبه‌بندی استادان بر پایهٔ امتیاز وزنی",
                "users",
                "reports.professors",
                ADMIN_ONLY,
            ),
            _item(
                "report-classes",
                "گزارش کلاس‌ها",
                "میانگین یا دلیل پنهان‌بودن هر ارزشیابی کلاس",
                "list-checks",
                "reports.classes",
                ADMIN_ONLY,
            ),
        ),
    ),
    NavGroup(
        key="decisions",
        label="تصمیم‌یار",
        roles=ADMIN_ONLY,
        items=(
            _item(
                "decision-logs",
                "پیشنهادها",
                "پیشنهادهای تصمیم‌یار برای بازبینی مدیر",
                "clipboard-list",
                "decisions.index",
                ADMIN_ONLY,
            ),
            _item(
                "decision-rules",
                "قوانین تصمیم",
                "قواعد سطح تصمیم‌یار و پیش‌نمایش زندهٔ آن‌ها",
                "list-checks",
                "decisions.rules",
                ADMIN_ONLY,
            ),
        ),
    ),
    NavGroup(
        key="classes",
        label="کلاس‌ها",
        roles=CLASS_ROLES,
        items=(
            _item(
                "student-classes",
                "کلاس‌های من",
                "کلاس‌هایی که در آن‌ها ثبت‌نام فعال دارید",
                "graduation-cap",
                "main.student_my_classes",
                frozenset({STUDENT}),
            ),
            _item(
                "professor-classes",
                "کلاس‌های من",
                "کلاس‌هایی که در نیم‌سال جاری تدریس می‌کنید",
                "presentation",
                "main.professor_my_classes",
                frozenset({PROFESSOR}),
            ),
        ),
    ),
    NavGroup(
        key="professor-evaluation",
        label="ارزشیابی",
        roles=frozenset({PROFESSOR}),
        items=(
            _item(
                "professor-results",
                "نتایج ارزشیابی",
                "امتیاز وزنی نیم‌سال، نتیجهٔ هر کلاس و روند نیم‌سال‌ها",
                "list-checks",
                "main.professor_results",
                frozenset({PROFESSOR}),
            ),
        ),
    ),
    NavGroup(
        key="student-evaluation",
        label="ارزشیابی",
        roles=frozenset({STUDENT}),
        items=(
            _item(
                "student-evaluations",
                "ارزشیابی‌های من",
                "ارزشیابی کلاس‌هایی که در آن‌ها ثبت‌نام فعال دارید",
                "list-checks",
                "student.evaluations_list",
                frozenset({STUDENT}),
                badge="student_pending_evaluations",
            ),
        ),
    ),
)


def student_open_evaluations():
    """Nav badge: open, still unanswered evaluations of the signed-in student."""
    user = getattr(g, "current_user", None)
    return student_pending_for_user(user.id) if user is not None else 0


BADGE_PROVIDERS = {
    "pending_approvals": pending_count,
    "student_pending_evaluations": student_open_evaluations,
}


def badge_value(name):
    """Resolve a nav badge; 0 when the badge has no provider."""
    provider = BADGE_PROVIDERS.get(name)
    return provider() if provider is not None else 0


def _endpoint_exists(endpoint):
    return endpoint in current_app.view_functions


def _build_groups(role, with_badges=True):
    groups = []
    for group in NAV_GROUPS:
        if role not in group.roles:
            continue
        items = []
        for item in group.items:
            if role not in item.roles or not _endpoint_exists(item.endpoint):
                continue
            url = url_for(item.endpoint)
            badge = badge_value(item.badge) if item.badge and with_badges else 0
            items.append(
                {
                    "key": item.key,
                    "label": item.label,
                    "description": item.description,
                    "icon": item.icon,
                    "url": url,
                    "badge": badge or None,
                    "kind": item.kind,
                    "parent": item.parent,
                    "active": False,
                }
            )
        if items:
            groups.append(
                {
                    "key": group.key,
                    "label": group.label,
                    "entries": items,
                    "has_active": False,
                }
            )
    return groups


def _parent_page(groups, item):
    """The page entry an action entry belongs to (or the item itself)."""
    if item["kind"] != ACTION or not item["parent"]:
        return None
    for group in groups:
        for entry in group["entries"]:
            if entry["key"] == item["parent"]:
                return group, entry
    return None


def _find_active(groups, path):
    """Return ``(group, entry)`` owning ``path``.

    An exact path match wins, otherwise the longest matching URL prefix does.
    Action entries resolve to their parent page, so a form keeps its list page
    highlighted instead of pointing at a navigation entry that is never drawn.
    """
    best_url = ""
    best = None
    for group in groups:
        for item in group["entries"]:
            url = item["url"]
            if path == url:
                return _parent_page(groups, item) or (group, item)
            if path.startswith(url.rstrip("/") + "/") and len(url) > len(best_url):
                best_url = url
                best = (group, item)
    if best is None:
        return None, None
    group, item = best
    return _parent_page(groups, item) or (group, item)


def active_page(role, path=None):
    """Return ``(group, entry)`` for the current page, or ``(None, None)``.

    Breadcrumbs and the header back button use this to find the page a request
    belongs to without resolving badges (and therefore without extra queries).
    """
    if not role:
        return None, None
    if path is None:
        if not has_request_context():
            return None, None
        path = request.path
    return _find_active(_build_groups(role, with_badges=False), path)


def resolve_navigation(role, path=None):
    """Return role-filtered, resolved navigation groups for the current request.

    Items whose endpoint is missing are skipped, and the item matching the
    current path is flagged ``active`` (its group gets ``has_active``).
    """
    if not role:
        return []
    if path is None:
        if not has_request_context():
            return []
        path = request.path
    groups = _build_groups(role)
    group, active = _find_active(groups, path)
    if active is not None:
        active["active"] = True
        if group is not None:
            group["has_active"] = True
    return groups


def active_item(groups):
    for group in groups:
        for item in group["entries"]:
            if item["active"]:
                return item
    return None


def quick_actions(groups):
    """Task entries (``kind="action"``) offered as dashboard shortcuts."""
    return [item for group in groups for item in group["entries"] if item["kind"] == ACTION]


def page_entries(group):
    """Browsable entries of a group; action entries are not navigation targets."""
    return [item for item in group["entries"] if item["kind"] == PAGE]


def role_label(role):
    return ROLE_LABELS.get(role)
