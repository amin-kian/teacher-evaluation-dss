from datetime import timedelta
import os


class Config:
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "sqlite:///teacher_evaluation.db"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # SECRET_KEY and ADMIN_PASSWORD are resolved in create_app() at runtime:
    # production refuses to start without them; development logs a warning and
    # uses a fixed, documented fallback.
    SECRET_KEY = None
    ADMIN_PASSWORD = None
    DEBUG = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    WTF_CSRF_ENABLED = True


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    SECRET_KEY = "testing-secret-key"
    ADMIN_PASSWORD = "admin123"
