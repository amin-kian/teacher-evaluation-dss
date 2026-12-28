"""Breadcrumb, back-button and ``next`` URL helpers shared by every page header.

The trail and the back target are derived from the navigation registry
(``app.navigation``), so a template never hand-writes its own ancestors: it only
passes the page title (plus an optional extra trail) to ``page_header``. Every
``next`` value is validated as a same-origin relative path before it is used as
a redirect target or as a link, which keeps filters on a list page alive while
refusing open redirects.
"""

from urllib.parse import urlencode, urlsplit

from flask import g, has_request_context, request, url_for

from app.auth import ROLE_DASHBOARDS
from app.navigation import active_page

MAX_NEXT_LENGTH = 512
DASHBOARD_LABEL = "پیشخوان"
_FORBIDDEN_CHARS = (" ", "\t", "\r", "\n", "\\")


def safe_next_url(value, fallback=""):
    """Return ``value`` when it is a same-origin relative URL, else ``fallback``."""
    if not value:
        return fallback
    text = str(value).strip()
    if not text or len(text) > MAX_NEXT_LENGTH:
        return fallback
    if not text.startswith("/") or text.startswith("//"):
        return fallback
    if any(char in text for char in _FORBIDDEN_CHARS):
        return fallback
    parsed = urlsplit(text)
    if parsed.scheme or parsed.netloc:
        return fallback
    return text


def current_url(*, exclude=()):
    """The current path plus query string, without live-list or ``next`` params."""
    if not has_request_context():
        return ""
    skip = {"partial", "next", *exclude}
    params = [(key, value) for key, value in request.args.items(multi=True) if key not in skip]
    query = urlencode(params)
    return f"{request.path}?{query}" if query else request.path


def dashboard_url(role=None):
    """Dashboard URL of the signed-in user (or of ``role`` when given)."""
    user = getattr(g, "current_user", None)
    role = role or (user.role if user is not None else None)
    endpoint = ROLE_DASHBOARDS.get(role)
    return url_for(endpoint) if endpoint else url_for("main.home")


def _active_page():
    user = getattr(g, "current_user", None)
    if user is None or not has_request_context():
        return None, None
    return active_page(user.role)


def page_trail(title=None, trail=None):
    """Breadcrumb items ``(label, href)`` for the current page.

    The dashboard is the root, the registry page of the current request is the
    ancestor (linked unless it is the current page itself) and ``trail`` adds
    page-specific crumbs before the current title.
    """
    if not has_request_context():
        return []
    home = dashboard_url()
    if request.path == home:
        return []
    items = [(DASHBOARD_LABEL, home)]
    _group, page = _active_page()
    on_page = page is not None and page["url"] == request.path
    if page is not None and not on_page:
        items.append((page["label"], page["url"]))
    items.extend((label, href) for label, href in (trail or ()))
    if title:
        items.append((title, None))
    elif page is not None:
        items.append((page["label"], None))
    return items


def back_target(fallback=""):
    """Where the header back button of the current page points.

    A valid ``next`` parameter wins, then the registry page the request belongs
    to (e.g. the list behind a form), then ``fallback`` and finally the
    dashboard. The dashboard itself has no back button.
    """
    if not has_request_context():
        return fallback
    explicit = safe_next_url(request.values.get("next"), "")
    if explicit:
        return explicit
    home = dashboard_url()
    if request.path == home:
        return ""
    _group, page = _active_page()
    if page is not None and page["url"] != request.path:
        return page["url"]
    return fallback or home
