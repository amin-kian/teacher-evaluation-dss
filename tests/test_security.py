from datetime import datetime, timedelta, timezone
import logging

import pytest
from flask import Flask
from werkzeug.security import generate_password_hash

from app import DEV_SECRET_KEY, create_app
from app.extensions import db
from app.models import Users
from app.services.login_throttle import BLOCKED_MESSAGE, LoginThrottle
from app.utils.time import utcnow, utcnow_naive


def _auth_app(**overrides):
    config = {
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "WTF_CSRF_ENABLED": False,
    }
    config.update(overrides)
    app = create_app(config)
    return app


def _make_admin(app, password="admin123"):
    with app.app_context():
        db.create_all()
        db.session.add(
            Users(
                username="admin",
                password_hash=generate_password_hash(password),
                role="ADMIN",
                status="ACTIVE",
            )
        )
        db.session.commit()


def test_utc_helpers_are_aware_and_naive_utc():
    aware = utcnow()
    naive = utcnow_naive()
    assert aware.tzinfo is timezone.utc
    assert naive.tzinfo is None
    assert abs((aware.replace(tzinfo=None) - naive).total_seconds()) < 2


def test_development_fallback_secret_logs_visible_warning(monkeypatch, caplog):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("FLASK_ENV", raising=False)
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    with caplog.at_level(logging.WARNING, logger="app"):
        app = create_app(
            {
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": False,
            }
        )
    assert app.config["SECRET_KEY"] == DEV_SECRET_KEY
    assert "SECRET_KEY is not set" in caplog.text
    assert app.config["DEBUG"] is False
    assert app.config["ADMIN_PASSWORD"] == "admin123"


def test_secret_key_reads_environment_at_create_time(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "env-secret-value")
    monkeypatch.setenv("ADMIN_PASSWORD", "env-admin-value")
    monkeypatch.delenv("APP_ENV", raising=False)
    app = _auth_app()
    assert app.config["SECRET_KEY"] == "env-secret-value"
    assert app.config["ADMIN_PASSWORD"] == "env-admin-value"


@pytest.mark.parametrize("variable", ["APP_ENV", "FLASK_ENV"])
def test_production_refuses_missing_secret_key(monkeypatch, variable):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv(variable, "production")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})


def test_production_refuses_development_placeholder_secret(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", DEV_SECRET_KEY)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})


def test_debug_off_by_default_and_production_never_debug(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "real-production-secret")
    monkeypatch.setenv("FLASK_DEBUG", "1")
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    assert app.config["DEBUG"] is False
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("FLASK_DEBUG", "1")
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    assert app.config["DEBUG"] is True


def test_security_headers_on_login_and_other_pages():
    app = _auth_app()
    client = app.test_client()
    for path in ("/login", "/register", "/does-not-exist"):
        response = client.get(path)
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "same-origin"
        assert response.headers["Content-Security-Policy"] == "default-src 'self'"


def test_session_cookie_flags_and_lifetime_in_development(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    app = _auth_app()
    _make_admin(app)
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_SECURE"] is False
    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(hours=8)
    client = app.test_client()
    response = client.post(
        "/login", data={"code": "admin", "password": "admin123"}
    )
    assert response.status_code == 302
    cookie = response.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    assert "Secure" not in cookie
    with client.session_transaction() as session:
        assert session.permanent is True


def test_production_cookie_is_secure(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "real-production-secret")
    monkeypatch.setenv("ADMIN_PASSWORD", "production-admin-pass")
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "WTF_CSRF_ENABLED": False,
        }
    )
    _make_admin(app, password="production-admin-pass")
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    client = app.test_client()
    response = client.post(
        "/login", data={"code": "admin", "password": "production-admin-pass"}
    )
    cookie = response.headers.get("Set-Cookie", "")
    assert "Secure" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


class FakeClock:
    def __init__(self):
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


def test_login_throttle_blocks_after_five_failures_with_injectable_clock():
    clock = FakeClock()
    throttle = LoginThrottle(clock=clock)
    for _ in range(4):
        throttle.record_failure("9001", "127.0.0.1")
        assert throttle.is_blocked("9001", "127.0.0.1") is False
    throttle.record_failure("9001", "127.0.0.1")
    assert throttle.is_blocked("9001", "127.0.0.1") is True
    # Other username/IP combinations are unaffected.
    assert throttle.is_blocked("9002", "127.0.0.1") is False
    assert throttle.is_blocked("9001", "10.0.0.5") is False


def test_login_throttle_resets_on_success_and_expires_after_15_minutes():
    clock = FakeClock()
    throttle = LoginThrottle(clock=clock)
    for _ in range(4):
        throttle.record_failure("9001", "127.0.0.1")
    throttle.reset("9001", "127.0.0.1")
    throttle.record_failure("9001", "127.0.0.1")
    assert throttle.is_blocked("9001", "127.0.0.1") is False
    for _ in range(4):
        throttle.record_failure("9001", "127.0.0.1")
    assert throttle.is_blocked("9001", "127.0.0.1") is True
    clock.advance(minutes=14, seconds=59)
    assert throttle.is_blocked("9001", "127.0.0.1") is True
    clock.advance(seconds=2)
    assert throttle.is_blocked("9001", "127.0.0.1") is False
    throttle.record_failure("9001", "127.0.0.1")
    assert throttle.is_blocked("9001", "127.0.0.1") is False


def test_login_throttle_failure_window_expires():
    clock = FakeClock()
    throttle = LoginThrottle(clock=clock)
    for _ in range(5):
        throttle.record_failure("9001", "127.0.0.1")
        clock.advance(minutes=4)
    # The failures were spread over more than 15 minutes, so no lock yet.
    clock.advance(minutes=16)
    for _ in range(4):
        throttle.record_failure("9001", "127.0.0.1")
    assert throttle.is_blocked("9001", "127.0.0.1") is False


def test_login_route_blocks_after_five_failures_for_known_and_unknown_user():
    app = _auth_app()
    _make_admin(app)
    client = app.test_client()
    for _ in range(5):
        response = client.post(
            "/login", data={"code": "admin", "password": "wrong-password"}
        )
        assert response.status_code == 200
    blocked = client.post(
        "/login", data={"code": "admin", "password": "admin123"}
    )
    assert blocked.status_code == 200
    assert BLOCKED_MESSAGE in blocked.get_data(as_text=True)

    # Same blocked message for an unknown username after five failures.
    for _ in range(5):
        client.post(
            "/login", data={"code": "99999", "password": "wrong-password"}
        )
    unknown_blocked = client.post(
        "/login", data={"code": "99999", "password": "wrong-password"}
    )
    assert unknown_blocked.status_code == 200
    assert BLOCKED_MESSAGE in unknown_blocked.get_data(as_text=True)
    assert "نام کاربری یا گذرواژه نادرست است." not in unknown_blocked.get_data(
        as_text=True
    )


def test_successful_login_resets_throttle_counter():
    app = _auth_app()
    _make_admin(app)
    client = app.test_client()
    for _ in range(4):
        client.post("/login", data={"code": "admin", "password": "wrong"})
    response = client.post(
        "/login", data={"code": "admin", "password": "admin123"}
    )
    assert response.status_code == 302
    client.post("/logout")
    for _ in range(4):
        response = client.post(
            "/login", data={"code": "admin", "password": "wrong"}
        )
    assert response.status_code == 200
    good = client.post("/login", data={"code": "admin", "password": "admin123"})
    assert good.status_code == 302


def test_passwords_are_salted_hashes_and_custom_admin_password_not_echoed():
    app = _auth_app(ADMIN_PASSWORD="Very$ecret-Admin-Pass")
    _make_admin(app, password="Very$ecret-Admin-Pass")
    with app.app_context():
        user = db.session.query(Users).filter_by(username="admin").one()
        assert user.password_hash != "Very$ecret-Admin-Pass"
        assert user.password_hash.startswith(("scrypt:", "pbkdf2:"))
    runner = app.test_cli_runner()
    result = runner.invoke(args=["init-db", "--reset"])
    assert result.exit_code == 0
    assert "Very$ecret-Admin-Pass" not in result.output
    assert "admin / admin123" not in result.output
