"""In-memory login throttling with an injectable clock.

After ``MAX_FAILURES`` failed logins for the same normalized username and client
IP inside ``WINDOW`` (15 minutes), further attempts are refused for ``LOCKOUT``
(15 minutes). A successful login resets the counter. The message is identical
whether or not the username exists, so the throttle cannot be used to enumerate
accounts. State lives in one process (documented limitation: single process).
"""

from datetime import timedelta
from threading import Lock

from app.utils.time import utcnow
from app.utils.times import as_utc

MAX_FAILURES = 5
WINDOW = timedelta(minutes=15)
LOCKOUT = timedelta(minutes=15)
BLOCKED_MESSAGE = (
    "تعداد تلاش‌های ناموفق ورود بیش از حد مجاز است؛ "
    "لطفاً 15 دقیقه بعد دوباره تلاش کنید."
)


class LoginThrottle:
    """Per-username+IP failure counter with a lockout window."""

    def __init__(
        self,
        *,
        clock=None,
        max_failures=MAX_FAILURES,
        window=WINDOW,
        lockout=LOCKOUT,
    ):
        self.clock = clock or utcnow
        self.max_failures = max_failures
        self.window = window
        self.lockout = lockout
        self._entries = {}
        self._lock = Lock()

    @staticmethod
    def _key(username, ip):
        return ((username or "").strip().lower(), ip or "unknown")

    def _now(self):
        return as_utc(self.clock())

    def is_blocked(self, username, ip):
        key = self._key(username, ip)
        now = self._now()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False
            locked_until = entry.get("locked_until")
            if locked_until is not None:
                if now < locked_until:
                    return True
                self._entries.pop(key, None)
                return False
            failures = [
                moment
                for moment in entry.get("failures", [])
                if now - moment <= self.window
            ]
            if failures:
                entry["failures"] = failures
            else:
                self._entries.pop(key, None)
            return False

    def record_failure(self, username, ip):
        """Record one failed login; the fifth failure inside the window locks."""
        key = self._key(username, ip)
        now = self._now()
        with self._lock:
            entry = self._entries.setdefault(
                key, {"failures": [], "locked_until": None}
            )
            failures = [
                moment
                for moment in entry["failures"]
                if now - moment <= self.window
            ]
            failures.append(now)
            if len(failures) >= self.max_failures:
                entry["failures"] = []
                entry["locked_until"] = now + self.lockout
            else:
                entry["failures"] = failures
                entry["locked_until"] = None
            self._entries[key] = entry

    def reset(self, username, ip):
        """Clear failures after a successful login."""
        key = self._key(username, ip)
        with self._lock:
            self._entries.pop(key, None)

    def clear(self):
        with self._lock:
            self._entries.clear()
