"""The no-reload question-set workspace: JSON contracts and no-script fallback."""

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import Professors, QuestionSets, Questions, Students, Users
from app.services import question_sets as question_set_service
from config import TestingConfig


@pytest.fixture(autouse=True)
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
    user = Users(
        username="admin",
        password_hash=generate_password_hash("admin123"),
        role="ADMIN",
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.commit()
    return user.id


def login(client, code, password="Demo@1234"):
    return client.post("/login", data={"code": code, "password": password})


def login_admin(client):
    response = client.post("/login", data={"code": "admin", "password": "admin123"})
    assert response.status_code == 302
    assert client.get("/admin").status_code == 200


def add_staff(role="STUDENT", code="40001", first="سارا", last="احمدی"):
    user = Users(
        username=code,
        password_hash=generate_password_hash("Demo@1234"),
        role=role,
        status="ACTIVE",
    )
    db.session.add(user)
    db.session.flush()
    model = Students if role == "STUDENT" else Professors
    identity = "student_number" if role == "STUDENT" else "personnel_code"
    profile = model(
        user_id=user.id,
        **{identity: code},
        first_name=first,
        last_name=last,
    )
    db.session.add(profile)
    db.session.commit()
    return profile


def add_set(*, title="پرسش‌نامه کارگاهی", version="نسخه ۱", questions=2, publish=False):
    question_set = question_set_service.create_question_set(
        title=title, version=version, description="توضیح"
    )
    for index in range(questions):
        question_set_service.add_question(
            question_set, text=f"سؤال شماره {index + 1} درباره تدریس"
        )
    if publish:
        question_set_service.publish_question_set(question_set)
    db.session.refresh(question_set)
    return question_set


def ordered_questions(question_set):
    return (
        db.session.query(Questions)
        .filter(Questions.question_set_id == question_set.id)
        .order_by(Questions.display_order.asc(), Questions.id.asc())
        .all()
    )


JSON_HEADERS = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}


def post_json(client, url, payload=None):
    return client.post(url, json=payload or {}, headers=JSON_HEADERS)


# ---------------------------------------------------------------------------
# Workspace page
# ---------------------------------------------------------------------------


def test_draft_workspace_exposes_editor_hooks_and_partial_fragment(client, admin):
    question_set = add_set(questions=2)
    first, second = ordered_questions(question_set)
    login_admin(client)

    html = client.get(f"/admin/question-sets/{question_set.id}").get_data(as_text=True)
    for token in (
        "js/question_set_editor.js",
        "data-question-workspace",
        'data-editable="true"',
        "data-question-total",
        "data-question-list",
        "data-empty-template",
        "data-add-submit",
        "data-add-text",
    ):
        assert token in html, token
    assert f'id="question-{first.id}"' in html
    assert f'id="question-{second.id}"' in html
    assert html.count("data-question-item") == 2
    assert html.count('data-editor-form="update"') == 2
    assert html.count("data-toggle-card") == 2
    assert html.count('data-move="up"') == 2
    assert html.count('data-move="down"') == 2
    assert html.count("data-question-text") == 2

    partial = client.get(f"/admin/question-sets/{question_set.id}?partial=1").get_data(
        as_text=True
    )
    assert "<html" not in partial
    assert "data-question-list" in partial
    assert partial.count("data-question-item") == 2
    assert f'id="question-{first.id}"' in partial


def test_empty_draft_workspace_renders_the_empty_state_and_template(client, admin):
    question_set = add_set(questions=0)
    login_admin(client)
    html = client.get(f"/admin/question-sets/{question_set.id}").get_data(as_text=True)
    assert "هنوز سؤالی اضافه نشده است" in html
    assert "<template data-empty-template>" in html
    assert html.count("data-question-item") == 0


def test_draft_workspace_has_no_save_all_bar_and_publishes_from_the_header(client, admin):
    question_set = add_set(questions=1)
    login_admin(client)

    html = client.get(f"/admin/question-sets/{question_set.id}").get_data(as_text=True)
    assert "data-editor-bar" not in html
    assert "data-save-all" not in html
    assert "data-unsaved-dialog" not in html
    assert "ذخیره تغییرات" not in html
    header = html.split('class="page-header"', 1)[1]
    assert 'class="page-header-actions"' in header
    assert f'action="/admin/question-sets/{question_set.id}/publish"' in header
    assert "انتشار" in header


def test_published_workspace_is_read_only(client, admin):
    question_set = add_set(questions=1, publish=True)
    question = ordered_questions(question_set)[0]
    login_admin(client)

    html = client.get(f"/admin/question-sets/{question_set.id}").get_data(as_text=True)
    assert 'data-editable="false"' in html
    assert "data-editor-bar" not in html
    assert "/publish" not in html
    assert "data-add-submit" not in html
    assert "data-question-text" not in html
    assert question.text in html
    assert question_set_service.STATUS_LABELS["PUBLISHED"] in html


# ---------------------------------------------------------------------------
# JSON contracts
# ---------------------------------------------------------------------------


def test_add_question_json_returns_the_card_html_and_payload(client, admin):
    question_set = add_set(questions=1)
    login_admin(client)

    response = post_json(
        client,
        f"/admin/question-sets/{question_set.id}/questions",
        {"text": "متن سؤال تازه برای افزودن"},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert "errors" not in body
    created = (
        db.session.query(Questions).filter_by(text="متن سؤال تازه برای افزودن").one()
    )
    assert body["question"] == {
        "id": created.id,
        "text": "متن سؤال تازه برای افزودن",
        "is_active": True,
        "display_order": 2,
    }
    assert body["order"] == [question.id for question in ordered_questions(question_set)]
    assert body["order"][-1] == created.id
    card_html = body["html"]
    assert f'id="question-{created.id}"' in card_html
    assert f'data-question-id="{created.id}"' in card_html
    assert "data-question-item" in card_html
    assert 'data-editor-form="update"' in card_html
    assert "متن سؤال تازه برای افزودن" in card_html
    # The fixed four-option scale travels with the server-rendered card.
    assert card_html.count("<li>") == 4
    assert "ضعیف" in card_html and "عالی" in card_html


def test_add_question_json_rejects_blank_and_normalized_duplicates(client, admin):
    question_set = add_set(questions=1)
    login_admin(client)

    blank = post_json(
        client, f"/admin/question-sets/{question_set.id}/questions", {"text": "   "}
    )
    assert blank.status_code == 400
    assert blank.get_json() == {
        "ok": False,
        "errors": {"text": question_set_service.QUESTION_REQUIRED},
    }

    # Arabic letters, ASCII digits and a double space normalise to the wording
    # that is already stored in the set.
    duplicate = post_json(
        client,
        f"/admin/question-sets/{question_set.id}/questions",
        {"text": "سؤال شماره 1 درباره تدريس"},
    )
    assert duplicate.status_code == 400
    assert duplicate.get_json() == {
        "ok": False,
        "errors": {"text": question_set_service.DUPLICATE_QUESTION},
    }
    assert db.session.query(Questions).count() == 1


def test_question_mutations_json_contracts(client, admin):
    question_set = add_set(questions=2)
    first, second = ordered_questions(question_set)
    login_admin(client)

    edited = post_json(
        client,
        f"/admin/questions/{first.id}/edit",
        {"text": "متن ویرایش شده سؤال"},
    )
    assert edited.status_code == 200
    body = edited.get_json()
    assert body["ok"] is True
    assert body["question"]["text"] == "متن ویرایش شده سؤال"
    assert body["question"]["id"] == first.id
    db.session.refresh(first)
    assert first.text == "متن ویرایش شده سؤال"

    duplicate = post_json(
        client, f"/admin/questions/{first.id}/edit", {"text": second.text}
    )
    assert duplicate.status_code == 400
    assert (
        duplicate.get_json()["errors"]["text"] == question_set_service.DUPLICATE_QUESTION
    )

    blank = post_json(client, f"/admin/questions/{first.id}/edit", {"text": ""})
    assert blank.status_code == 400
    assert blank.get_json()["errors"]["text"] == question_set_service.QUESTION_REQUIRED

    # Moving up at the top of the list answers with the unchanged order.
    stayed = post_json(client, f"/admin/questions/{first.id}/move", {"direction": "up"})
    assert stayed.status_code == 200
    assert stayed.get_json()["order"] == [first.id, second.id]

    moved = post_json(client, f"/admin/questions/{second.id}/move", {"direction": "up"})
    assert moved.status_code == 200
    body = moved.get_json()
    assert body["ok"] is True
    assert body["order"] == [second.id, first.id]
    assert body["question"]["display_order"] == 1
    db.session.refresh(first)
    db.session.refresh(second)
    assert (first.display_order, second.display_order) == (2, 1)

    toggled = post_json(client, f"/admin/questions/{first.id}/toggle")
    assert toggled.status_code == 200
    body = toggled.get_json()
    assert body["ok"] is True
    assert body["question"]["is_active"] is False
    db.session.refresh(first)
    assert first.is_active is False

    deleted = post_json(client, f"/admin/questions/{first.id}/delete")
    assert deleted.status_code == 200
    body = deleted.get_json()
    assert body["ok"] is True
    assert body["question"] == {"id": first.id}
    assert body["order"] == [second.id]
    db.session.refresh(second)
    assert second.display_order == 1
    assert db.session.get(Questions, first.id) is None


def test_published_set_refuses_every_workspace_mutation_with_403(client, admin):
    question_set = add_set(questions=2, publish=True)
    first, second = ordered_questions(question_set)
    login_admin(client)

    locked = {"ok": False, "errors": {"status": question_set_service.LOCKED}}
    attempts = (
        post_json(
            client,
            f"/admin/question-sets/{question_set.id}/questions",
            {"text": "سؤال تازه"},
        ),
        post_json(client, f"/admin/questions/{first.id}/edit", {"text": "متن تازه"}),
        post_json(client, f"/admin/questions/{first.id}/toggle"),
        post_json(client, f"/admin/questions/{second.id}/move", {"direction": "up"}),
        post_json(client, f"/admin/questions/{first.id}/delete"),
    )
    for response in attempts:
        assert response.status_code == 403
        assert response.get_json() == locked
    assert db.session.query(Questions).count() == 2


# ---------------------------------------------------------------------------
# No-script fallback
# ---------------------------------------------------------------------------


def test_no_script_posts_redirect_to_the_card_anchor(client, admin):
    question_set = add_set(questions=1)
    first = ordered_questions(question_set)[0]
    login_admin(client)

    added = client.post(
        f"/admin/question-sets/{question_set.id}/questions",
        data={"text": "سؤال بدون جاوااسکریپت"},
    )
    assert added.status_code == 302
    created = db.session.query(Questions).filter_by(text="سؤال بدون جاوااسکریپت").one()
    assert added.headers["Location"].endswith(
        f"/admin/question-sets/{question_set.id}#question-{created.id}"
    )
    followed = client.get(added.headers["Location"]).get_data(as_text=True)
    assert "سؤال به مجموعه اضافه شد." in followed
    assert f'id="question-{created.id}"' in followed

    duplicate = client.post(
        f"/admin/question-sets/{question_set.id}/questions",
        data={"text": first.text},
    )
    assert duplicate.status_code == 302
    assert question_set_service.DUPLICATE_QUESTION in client.get(
        duplicate.headers["Location"]
    ).get_data(as_text=True)

    edited = client.post(
        f"/admin/questions/{first.id}/edit",
        data={"text": "متن تازه بدون اسکریپت"},
    )
    assert edited.status_code == 302
    assert edited.headers["Location"].endswith(f"#question-{first.id}")
    assert "متن سؤال به‌روزرسانی شد." in client.get(
        edited.headers["Location"]
    ).get_data(as_text=True)

    toggled = client.post(f"/admin/questions/{first.id}/toggle")
    assert toggled.status_code == 302
    assert toggled.headers["Location"].endswith(f"#question-{first.id}")
    assert "سؤال غیرفعال شد." in client.get(toggled.headers["Location"]).get_data(
        as_text=True
    )

    moved = client.post(
        f"/admin/questions/{first.id}/move", data={"direction": "down"}
    )
    assert moved.status_code == 302
    assert moved.headers["Location"].endswith(f"#question-{first.id}")

    deleted = client.post(f"/admin/questions/{created.id}/delete")
    assert deleted.status_code == 302
    assert "#" not in deleted.headers["Location"]
    assert "سؤال حذف شد." in client.get(deleted.headers["Location"]).get_data(
        as_text=True
    )


def test_no_script_mutation_on_a_published_set_flashes_the_lock(client, admin):
    question_set = add_set(questions=1, publish=True)
    question = ordered_questions(question_set)[0]
    login_admin(client)

    response = client.post(f"/admin/questions/{question.id}/toggle")
    assert response.status_code == 302
    html = client.get(response.headers["Location"]).get_data(as_text=True)
    assert question_set_service.LOCKED in html
    db.session.refresh(question)
    assert question.is_active is True


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


def test_workspace_mutations_require_an_administrator(app, client, admin):
    question_set = add_set(questions=1)
    question = ordered_questions(question_set)[0]
    add_staff(role="STUDENT", code="40001")

    anonymous = app.test_client()
    assert anonymous.get(f"/admin/question-sets/{question_set.id}").status_code == 302
    for url in (
        f"/admin/question-sets/{question_set.id}/questions",
        f"/admin/questions/{question.id}/edit",
        f"/admin/questions/{question.id}/toggle",
        f"/admin/questions/{question.id}/move",
        f"/admin/questions/{question.id}/delete",
    ):
        response = anonymous.post(url)
        assert response.status_code == 302, url
        assert "/login" in response.headers["Location"], url

    student_client = app.test_client()
    assert login(student_client, "40001").status_code == 302
    refused = student_client.post(
        f"/admin/questions/{question.id}/edit",
        json={"text": "متن تازه"},
        headers=JSON_HEADERS,
    )
    assert refused.status_code == 403
    assert "دسترسی غیرمجاز" in refused.get_data(as_text=True)
    assert db.session.get(Questions, question.id).text == question.text

    login_admin(client)
    assert client.get(f"/admin/question-sets/{question_set.id}").status_code == 200
    assert db.session.get(QuestionSets, question_set.id) is not None
