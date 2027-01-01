import os
from datetime import timedelta

import click
from flask import Flask, g, render_template, request, session
from flask_wtf.csrf import CSRFError
from werkzeug.security import generate_password_hash

from app.extensions import csrf, db


DEV_SECRET_KEY = "development-only-change-me"
DEV_ADMIN_PASSWORD = "admin123"


def _env_flag(name):
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def create_app(config_object=None):
    app = Flask(__name__)
    app.config.from_object("config.Config")
    if config_object is not None:
        if isinstance(config_object, dict):
            app.config.update(config_object)
        else:
            app.config.from_object(config_object)

    environment = (
        os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development"
    ).strip().lower()
    production = environment == "production"

    # Resolve secrets from the runtime environment so changes after import work.
    env_secret = os.environ.get("SECRET_KEY", "").strip()
    env_admin_password = os.environ.get("ADMIN_PASSWORD", "").strip()
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = env_secret
    if not app.config.get("ADMIN_PASSWORD"):
        app.config["ADMIN_PASSWORD"] = env_admin_password

    if production:
        secret = app.config.get("SECRET_KEY")
        if not secret or secret == DEV_SECRET_KEY:
            raise RuntimeError(
                "SECRET_KEY is required when APP_ENV/FLASK_ENV=production; "
                "set it in the environment or .env."
            )
    else:
        if not app.config.get("SECRET_KEY"):
            if app.config.get("TESTING"):
                app.config["SECRET_KEY"] = "testing-secret-key"
            else:
                app.config["SECRET_KEY"] = DEV_SECRET_KEY
                app.logger.warning(
                    "SECRET_KEY is not set; using the insecure fixed development "
                    "fallback. Set SECRET_KEY in the environment (see .env.example)."
                )
        if not app.config.get("ADMIN_PASSWORD"):
            app.config["ADMIN_PASSWORD"] = DEV_ADMIN_PASSWORD if not app.config.get(
                "TESTING"
            ) else "admin123"

    # DEBUG is off unless explicitly enabled, and never in production.
    app.config["DEBUG"] = _env_flag("FLASK_DEBUG") and not production

    # Session cookie hardening: HttpOnly, SameSite=Lax, Secure in production,
    # 8-hour lifetime (login marks the session permanent).
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = production
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite:///"):
        os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)

    from app.services.login_throttle import LoginThrottle

    app.extensions["login_throttle"] = LoginThrottle()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'")
        return response

    # Import models before create_all is called, so all tables are registered.
    from app import models  # noqa: F401
    from app.auth import auth, full_name
    from app.models import Users
    from app.admin import admin
    from app.academic import academic
    from app.evaluation import evaluation
    from app.navigation import (
        active_item,
        badge_value,
        quick_actions,
        resolve_navigation,
        role_label,
    )
    from app.reports import reports
    from app.decisions import decisions
    from app.routes import main
    from app.services.page_nav import back_target, current_url, page_trail, safe_next_url
    from app.student import student

    app.register_blueprint(auth)
    app.register_blueprint(admin)
    app.register_blueprint(academic)
    app.register_blueprint(evaluation)
    app.register_blueprint(student)
    app.register_blueprint(reports)
    app.register_blueprint(decisions)
    app.register_blueprint(main)

    # Templates render breadcrumbs and the back button from the nav registry.
    app.jinja_env.globals.update(
        page_trail=page_trail,
        back_target=back_target,
        current_url=current_url,
        safe_next_url=safe_next_url,
    )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        return render_template("csrf_error.html"), 400

    @app.before_request
    def load_logged_in_user():
        g.current_user = None
        user_id = session.get("user_id")
        if user_id is None:
            return

        user = db.session.get(Users, user_id)
        if user is None or user.status != "ACTIVE":
            session.clear()
            return

        # The database is authoritative if a user's role has changed.
        session["role"] = user.role
        g.current_user = user

    def today_jalali():
        import jdatetime

        return jdatetime.date.today().strftime("%Y/%m/%d")

    @app.context_processor
    def inject_current_user():
        user = getattr(g, "current_user", None)
        nav_groups = resolve_navigation(user.role) if user else []
        return {
            "current_user": user,
            "current_user_name": full_name(user) if user else None,
            "pending_approvals_count": badge_value("pending_approvals")
            if user and user.role == "ADMIN"
            else 0,
            "nav_groups": nav_groups,
            "nav_quick_actions": quick_actions(nav_groups),
            "nav_active_item": active_item(nav_groups),
            "role_label": role_label(user.role) if user else None,
            "today_jalali": today_jalali(),
            # Guarded `next` parameter so forms and cancel links can round-trip
            # the list state they were opened from.
            "next_url": safe_next_url(request.values.get("next"), ""),
        }

    @app.template_filter("jalali")
    def jalali_date(value):
        if value is None:
            return "—"
        import jdatetime
        from datetime import datetime

        if isinstance(value, datetime):
            converted = jdatetime.datetime.fromgregorian(datetime=value)
            return converted.strftime("%Y/%m/%d")
        converted = jdatetime.date.fromgregorian(date=value)
        return converted.strftime("%Y/%m/%d")

    @app.template_filter("tehran")
    def tehran_datetime(value):
        """Render a stored (naive UTC) datetime as Tehran Jalali date and time."""
        from app.utils.times import format_tehran

        return format_tehran(value)

    @app.cli.command("init-db")
    @click.option("--reset", is_flag=True, help="Drop and recreate every table first.")
    def init_db_command(reset):
        """Create database tables and ensure the initial administrator exists."""
        if reset:
            db.drop_all()
        db.create_all()
        from app.models import Users

        admin = db.session.query(Users).filter_by(username="admin").first()
        admin_password = app.config.get("ADMIN_PASSWORD")
        if admin_password is None:
            raise click.ClickException(
                "ADMIN_PASSWORD is required to create the administrator in production."
            )
        if admin is None:
            db.session.add(
                Users(
                    username="admin",
                    password_hash=generate_password_hash(admin_password),
                    role="ADMIN",
                    status="ACTIVE",
                )
            )
            db.session.commit()
        from app.services.decisions import ensure_default_rules

        rules = ensure_default_rules()
        click.echo(
            f"Default decision rules: {rules['created']} created, "
            f"{rules['skipped']} already existed."
        )
        if admin_password == DEV_ADMIN_PASSWORD:
            click.echo("Database initialized. Default administrator: admin / admin123")
        else:
            click.echo(
                "Database initialized. Default administrator: admin "
                "(password from ADMIN_PASSWORD)"
            )

    @app.cli.command("seed-rules")
    def seed_rules_command():
        """Create the default decision rules; existing names are skipped."""
        from app.services.decisions import ensure_default_rules

        rules = ensure_default_rules()
        click.echo(
            f"Decision rules: {rules['created']} created, "
            f"{rules['skipped']} already existed."
        )

    @app.cli.command("seed-demo")
    @click.option(
        "--with-answers",
        is_flag=True,
        help="Also build closed and open demo evaluations with anonymous answers.",
    )
    def seed_demo_command(with_answers):
        """Create the development demo dataset (safe to run more than once)."""
        from app.services.seed import seed_demo_data

        result = seed_demo_data(with_answers=with_answers)
        for line in result["logins"]:
            click.echo(line)
        for line in result.get("summary", []):
            click.echo(line)
        click.echo("Demo data is ready. Demo user password: Demo@1234")

    return app