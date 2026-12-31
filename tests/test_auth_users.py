import re
from pathlib import Path

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app
from app.extensions import db
from app.models import Professors, Students, Users
from app.services.users import list_users
from config import TestingConfig


@pytest.fixture
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def admin(app):
    user = Users(username="admin", password_hash=generate_password_hash("admin123"), role="ADMIN", status="ACTIVE")
    db.session.add(user)
    db.session.commit()
    return user.id


def post_register(client, *, role="STUDENT", code="40012", password="secret1", **values):
    data = {
        "role": role,
        "first_name": "علی",
        "last_name": "رضایی",
        "code": code,
        "password": password,
        "confirm_password": password,
    }
    data.update(values)
    return client.post("/register", data=data, follow_redirects=True)


def login(client, code, password="secret1"):
    return client.post("/login", data={"code": code, "password": password}, follow_redirects=False)


def make_user(app, role="STUDENT", code="40012", status="ACTIVE", first="علی", last="رضایی", password="secret1"):
    with app.app_context():
        user = Users(username=code, password_hash=generate_password_hash(password), role=role, status=status)
        db.session.add(user)
        db.session.flush()
        model = Students if role == "STUDENT" else Professors
        identity = "student_number" if role == "STUDENT" else "personnel_code"
        profile = model(user_id=user.id, **{identity: code}, first_name=first, last_name=last, search_key=f"{first} {last} {code}".replace("\u200c", "").casefold())
        db.session.add(profile)
        db.session.commit()
        return user.id


@pytest.mark.parametrize(("role", "code", "model", "identity"), [
    ("STUDENT", "200200", Students, "student_number"),
    ("PROFESSOR", "300200", Professors, "personnel_code"),
])
def test_register_username_equals_code_and_creates_pending_profile_atomically(app, client, role, code, model, identity):
    response = post_register(client, role=role, code=code)
    assert "ثبت‌نام شما انجام شد و پس از تایید مدیر می‌توانید وارد شوید." in response.get_data(as_text=True)
    user = Users.query.one()
    profile = model.query.one()
    assert user.username == code
    assert user.status == "PENDING"
    assert getattr(profile, identity) == code
    assert profile.search_key == "علی رضایی " + code.lower()


def test_registration_form_does_not_have_username_field(client):
    response = client.get("/register").get_data(as_text=True)
    assert 'name="username"' not in response
    assert 'name="code"' in response


def test_duplicate_code_does_not_create_any_rows(client, app):
    post_register(client, code="700100")
    counts = (Users.query.count(), Students.query.count(), Professors.query.count())
    response = post_register(client, code="700100")
    assert "این کد قبلاً ثبت شده است" in response.get_data(as_text=True)
    assert (Users.query.count(), Students.query.count(), Professors.query.count()) == counts


@pytest.mark.parametrize("code", ["abc123", "123abc", "12-34", "12 34", "۱۲۳", "١٢٣", "12", "1" * 21])
def test_invalid_credential_codes_rejected_on_server(client, code):
    response = post_register(client, code=code)
    assert "کد فقط باید شامل اعداد انگلیسی" in response.get_data(as_text=True)
    assert Users.query.count() == 0


@pytest.mark.parametrize("password", ["رمزpass1", "pass۱۲۳", "pass١٢٣", "pass word", "pass+123", "short"])
def test_invalid_password_rejected_on_server(client, password):
    response = post_register(client, password=password)
    assert "گذرواژه باید 6 تا 64 نویسه" in response.get_data(as_text=True)
    assert Users.query.count() == 0


def test_allowed_password_symbols_and_numeric_code_accepted(client):
    response = post_register(client, code="123456", password="Abc123!@#$%^&*_-.?")
    assert "ثبت‌نام شما انجام شد" in response.get_data(as_text=True)


@pytest.mark.parametrize("name", ["علی2", "نام۱۲", "Ali7"])
def test_names_with_digits_are_rejected(client, name):
    response = post_register(client, first_name=name)
    assert "نام فقط می‌تواند شامل حروف" in response.get_data(as_text=True)
    assert Users.query.count() == 0


def test_last_name_validation_error_is_associated_with_last_name(client):
    response = post_register(client, last_name="رضایی2")
    html = response.get_data(as_text=True)
    assert 'id="last_name"' in html
    assert 'aria-invalid="true"' in html
    assert 'id="last_name-error"' in html
    assert Users.query.count() == 0


def test_duplicate_registration_code_is_associated_with_code(client):
    post_register(client, code="700200")
    response = post_register(client, code="700200")
    html = response.get_data(as_text=True)
    assert 'id="code"' in html
    assert 'aria-invalid="true"' in html
    assert 'id="code-error"' in html


@pytest.mark.parametrize(("status", "message"), [
    ("PENDING", "حساب شما هنوز توسط مدیر تایید نشده است."),
    ("REJECTED", "ثبت‌نام شما رد شده است. با مدیر تماس بگیرید."),
    ("DISABLED", "حساب شما غیرفعال شده است."),
])
def test_correct_password_reports_account_status_but_wrong_password_is_generic(app, client, status, message):
    make_user(app, status=status)
    wrong = login(client, "40012", "wrongpass")
    correct = login(client, "40012")
    assert "نام کاربری یا گذرواژه نادرست است." in wrong.get_data(as_text=True)
    assert "حساب شما هنوز" not in wrong.get_data(as_text=True)
    assert message in correct.get_data(as_text=True)


def test_approving_user_activates_login(client, admin, app):
    response = post_register(client, code="800001")
    assert response.status_code == 200
    client.post("/login", data={"code": "admin", "password": "admin123"})
    user = Users.query.filter_by(username="800001").one()
    response = client.post(f"/admin/approvals/{user.id}/approve", follow_redirects=True)
    assert user.status == "ACTIVE"
    assert login(client, "800001").status_code == 302


def test_bulk_approval_activates_only_selected_pending_accounts(client, admin, app):
    first = post_register(client, code="810101")
    second = post_register(client, code="810102")
    assert first.status_code == second.status_code == 200
    third_id = make_user(app, code="810103", status="ACTIVE")
    client.post("/login", data={"code": "admin", "password": "admin123"})
    first_id = Users.query.filter_by(username="810101").one().id
    client.post("/admin/approvals/bulk-approve", data={"user_ids": [str(first_id)]})
    assert db.session.get(Users, first_id).status == "ACTIVE"
    assert Users.query.filter_by(username="810102").one().status == "PENDING"
    assert db.session.get(Users, third_id).status == "ACTIVE"


def test_approval_rejection_and_search_pagination(client, admin, app):
    ids = []
    for index in range(16):
        post_register(client, code=f"820{index:03}")
        ids.append(Users.query.filter_by(username=f"820{index:03}").one().id)
    client.post("/login", data={"code": "admin", "password": "admin123"})
    page = client.get("/admin/approvals?q=علی")
    html = page.get_data(as_text=True)
    assert "page=2" in html and "q=%D8%B9%D9%84%DB%8C" in html
    response = client.post(f"/admin/approvals/{ids[0]}/reject")
    assert response.status_code == 302
    assert db.session.get(Users, ids[0]).status == "REJECTED"
    assert Users.query.filter_by(status="PENDING").count() == 15


def test_session_of_user_disabled_mid_session_is_dropped(app, client):
    user_id = make_user(app)
    login(client, "40012")
    assert client.get("/student").status_code == 200
    user = db.session.get(Users, user_id)
    user.status = "DISABLED"
    db.session.commit()
    response = client.get("/student")
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert "user_id" not in session


def test_approvals_restricted_to_admin(app, client):
    make_user(app)
    response = client.get("/admin/approvals")
    assert response.status_code == 302
    make_user(app, code="40013")
    login(client, "40013")
    assert client.get("/admin/approvals").status_code == 403


def test_admin_direct_create_is_active_and_code_becomes_username(client, admin):
    login(client, "admin", "admin123")
    response = client.post("/admin/users/new", data={"role": "PROFESSOR", "code": "900300", "password": "pass123", "first_name": "سارا", "last_name": "استاد"})
    assert response.status_code == 302
    user = Users.query.filter_by(username="900300").one()
    assert user.status == "ACTIVE"
    assert Professors.query.filter_by(user_id=user.id).one().personnel_code == user.username


def test_admin_create_associates_last_name_validation_with_last_name(client, admin):
    login(client, "admin", "admin123")
    response = client.post(
        "/admin/users/new",
        data={
            "role": "STUDENT",
            "code": "901001",
            "password": "pass123",
            "first_name": "سارا",
            "last_name": "نام2",
        },
    )
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="last_name"' in html
    assert 'aria-invalid="true"' in html
    assert 'id="last_name-error"' in html
    assert Users.query.filter_by(username="901001").count() == 0


def test_edit_updates_name_code_and_username(client, admin, app):
    user_id = make_user(app)
    login(client, "admin", "admin123")
    response = client.post(f"/admin/users/{user_id}/edit", data={"first_name": "مینا", "last_name": "کریمی", "code": "40013", "status": "ACTIVE"})
    user = db.session.get(Users, user_id)
    profile = Students.query.filter_by(user_id=user_id).one()
    assert response.status_code == 302
    assert (user.username, profile.student_number, profile.first_name) == ("40013", "40013", "مینا")


def test_edit_duplicate_code_rolls_back_everything(client, admin, app):
    one = make_user(app, code="910101")
    make_user(app, code="910102", first="سارا")
    login(client, "admin", "admin123")
    response = client.post(f"/admin/users/{one}/edit", data={"first_name": "تغییر", "last_name": "نام", "code": "910102", "status": "ACTIVE"})
    assert "این کد قبلاً ثبت شده است" in response.get_data(as_text=True)
    user = db.session.get(Users, one)
    profile = Students.query.filter_by(user_id=one).one()
    assert user.username == profile.student_number == "910101"
    assert profile.first_name == "علی"


def test_admin_cannot_change_own_status(client, admin):
    login(client, "admin", "admin123")
    response = client.post(f"/admin/users/{admin}/status", data={"status": "DISABLED"}, follow_redirects=True)
    assert "نمی‌توانید وضعیت حساب خودتان را تغییر دهید" in response.get_data(as_text=True)
    assert db.session.get(Users, admin).status == "ACTIVE"


def test_admin_password_reset_works_and_old_password_stops_working(client, admin, app):
    user_id = make_user(app, code="920101")
    login(client, "admin", "admin123")
    client.post(f"/admin/users/{user_id}/password", data={"password": "New!pass8"})
    anonymous = app.test_client()
    assert "نام کاربری یا گذرواژه نادرست است." in login(anonymous, "920101", "secret1").get_data(as_text=True)
    assert login(anonymous, "920101", "New!pass8").status_code == 302


def test_search_tokens_variants_and_partial_code(app):
    make_user(app, code="40012", first="علی", last="کریمی")
    def ids(query):
        return [user.username for user, _ in list_users(query=query)[0]]
    assert ids("علی کریمی") == ids("کریمی علی") == ["40012"]
    assert ids("400") == ["40012"]
    assert ids("علي كريمي") == ["40012"]
    assert ids("۴۰۰۱۲") == ["40012"]
    assert ids("چیزی بی‌ربط") == []


def test_list_filters_and_pagination_preserve_query(client, admin, app):
    for index in range(17):
        make_user(app, code=f"930{index:03}", first="علی", last="نام")
    login(client, "admin", "admin123")
    response = client.get("/admin/users?q=علی&role=STUDENT&status=ACTIVE")
    html = response.get_data(as_text=True)
    assert "۱۷ کاربر" in html or "17 کاربر" in html
    assert "q=%D8%B9%D9%84%DB%8C" in html
    assert "role=STUDENT" in html and "status=ACTIVE" in html


def test_init_db_reset_drops_and_recreates_tables(app):
    with app.app_context():
        db.create_all()
        db.session.add(Users(username="old-user", password_hash="hashed", role="STUDENT", status="ACTIVE"))
        db.session.commit()
    result = app.test_cli_runner().invoke(args=["init-db", "--reset"])
    assert result.exit_code == 0, result.output
    with app.app_context():
        assert Users.query.filter_by(username="old-user").count() == 0
        assert Users.query.filter_by(username="admin").one().status == "ACTIVE"


def test_credential_fields_rendered_attributes_hints_and_password_toggle(client, admin, app):
    user_id = make_user(app)
    login_html = client.get("/login").get_data(as_text=True)
    assert 'data-allow="username"' in login_html
    assert 'data-hint="on-error"' in login_html
    assert 'data-allow="password"' in login_html
    assert 'data-toggle-password="password"' in login_html
    assert "صفحه‌کلید را روی انگلیسی بگذارید" not in login_html

    register_html = client.get("/register").get_data(as_text=True)
    assert register_html.count('data-allow="password"') == 2
    assert register_html.count('data-hint="permanent"') == 3
    assert 'data-allow="digits"' in register_html
    assert 'inputmode="numeric"' in register_html
    assert 'data-toggle-password="password"' in register_html
    assert 'data-toggle-password="confirm_password"' in register_html
    assert register_html.count("صفحه‌کلید را روی انگلیسی بگذارید") == 3

    login(client, "admin", "admin123")
    for url in ("/admin/users/new", f"/admin/users/{user_id}/edit"):
        html = client.get(url).get_data(as_text=True)
        assert 'data-allow="digits"' in html
        assert 'data-allow="password"' in html
        assert 'data-toggle-password="password"' in html
        assert "صفحه‌کلید را روی انگلیسی بگذارید" in html


@pytest.mark.parametrize("code", ["001", "000123", "1" * 20])
def test_boundary_and_leading_zero_codes_preserved_and_login_works(client, admin, app, code):
    response = post_register(client, code=code)
    assert "ثبت‌نام شما انجام شد" in response.get_data(as_text=True)
    user = Users.query.filter_by(username=code).one()
    student = Students.query.filter_by(user_id=user.id).one()
    assert user.username == student.student_number == code
    user.status = "ACTIVE"
    db.session.commit()
    assert login(client, code).status_code == 302
    if code.startswith("0"):
        anonymous = app.test_client()
        stripped = login(anonymous, code.lstrip("0"))
        assert stripped.status_code == 200
        assert "نام کاربری یا گذرواژه نادرست است." in stripped.get_data(as_text=True)

    # Also verify admin edit preserves leading zeros
    admin_client = app.test_client()
    login(admin_client, "admin", "admin123")
    edit_resp = admin_client.get(f"/admin/users/{user.id}/edit")
    assert edit_resp.status_code == 200
    assert f'value="{code}"' in edit_resp.get_data(as_text=True)


def test_admin_literal_username_remains_valid_for_login(client, admin):
    response = login(client, "admin", "admin123")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin")


def test_live_list_partials_match_full_pages_and_preserve_filters_and_no_submit_button(client, admin, app):
    s1 = make_user(app, role="STUDENT", code="00101", status="PENDING", first="زهرا", last="احمدی")
    make_user(app, role="PROFESSOR", code="00102", status="PENDING", first="زهرا", last="محمدی")
    for index in range(16):
        make_user(app, role="STUDENT", code=f"500{index:03}", status="PENDING", first="امیر", last="حسینی")
    login(client, "admin", "admin123")

    for url in ("/admin/users", "/admin/approvals"):
        html = client.get(url).get_data(as_text=True)
        assert 'type="submit"' not in html.split("<form class=\"filters", 1)[1].split("</form>", 1)[0]
        assert 'data-live-form' in html
        assert 'data-live-results' in html

    full_users = client.get("/admin/users?q=زهرا&role=STUDENT&status=PENDING").get_data(as_text=True)
    part_users = client.get("/admin/users?q=زهرا&role=STUDENT&status=PENDING&partial=1").get_data(as_text=True)
    assert "<html" not in part_users
    assert "00101" in full_users and "00101" in part_users
    assert "00102" not in part_users

    full_approvals = client.get("/admin/approvals?q=زهرا&role=PROFESSOR").get_data(as_text=True)
    part_approvals = client.get("/admin/approvals?q=زهرا&role=PROFESSOR&partial=1").get_data(as_text=True)
    assert "<html" not in part_approvals
    assert "00102" in full_approvals and "00102" in part_approvals
    assert "00101" not in part_approvals

    paged_approvals = client.get("/admin/approvals?q=امیر&role=STUDENT").get_data(as_text=True)
    assert "page=2" in paged_approvals and "role=STUDENT" in paged_approvals and "q=%D8%A7%D9%85%DB%8C%D8%B1" in paged_approvals

    redirect_resp = client.post(f"/admin/approvals/{s1}/approve?q=امیر&role=STUDENT")
    assert redirect_resp.status_code == 302
    assert "q=%D8%A7%D9%85%DB%8C%D8%B1" in redirect_resp.headers["Location"]
    assert "role=STUDENT" in redirect_resp.headers["Location"]


def test_action_redirect_clamps_page_after_filtered_results_shrink(client, admin, app):
    ids = []
    for index in range(16):
        ids.append(make_user(app, role="STUDENT", code=f"940{index:03}", status="PENDING", first="سمیه", last="نوری"))
    login(client, "admin", "admin123")
    response = client.post(f"/admin/approvals/{ids[-1]}/approve?q=سمیه&role=STUDENT&page=2")
    assert response.status_code == 302
    location = response.headers["Location"]
    assert "q=%D8%B3%D9%85%DB%8C%D9%87" in location
    assert "role=STUDENT" in location
    assert "page=2" not in location


def test_csrf_enforced_outside_testing_config():
    class CsrfConfig:
        TESTING = False
        SECRET_KEY = "csrf-test-secret"
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        WTF_CSRF_ENABLED = True

    app = create_app(CsrfConfig)
    with app.app_context():
        db.create_all()
        response = app.test_client().post("/login", data={"code": "admin", "password": "admin123"})
        assert response.status_code == 400
        db.drop_all()

