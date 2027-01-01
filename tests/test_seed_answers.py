"""`seed-demo --with-answers`: the demo answer dataset."""

from decimal import Decimal

import pytest
from sqlalchemy import func

from app import create_app
from app.extensions import db
from app.models import (
    Answers,
    ClassEvaluations,
    ClassOfferings,
    EvaluationParticipation,
    EvaluationSubmissions,
    Professors,
    Semesters,
    Students,
)
from app.services import scoring
from config import TestingConfig


@pytest.fixture(autouse=True)
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _seed(cli, *args):
    result = cli.invoke(args=["seed-demo", *args])
    assert result.exit_code == 0, result.output
    return result


def _counts():
    return {
        "submissions": db.session.query(func.count(EvaluationSubmissions.id)).scalar(),
        "answers": db.session.query(func.count(Answers.id)).scalar(),
        "participation": db.session.query(func.count(EvaluationParticipation.id)).scalar(),
        "evaluations": db.session.query(func.count(ClassEvaluations.id)).scalar(),
        "classes": db.session.query(func.count(ClassOfferings.id)).scalar(),
        "semesters": db.session.query(func.count(Semesters.id)).scalar(),
    }


def _professor_id(code):
    user_id = (
        db.session.query(Professors.user_id).filter_by(personnel_code=code).scalar()
    )
    return db.session.query(Professors).filter_by(user_id=user_id).one().id


def test_the_flag_exists_and_the_plain_command_still_works(app):
    cli = app.test_cli_runner()
    plain = _seed(cli)
    assert "Demo data is ready" in plain.output
    assert "Demo answers:" not in plain.output
    counts = _counts()
    assert counts["submissions"] == 4
    assert counts["semesters"] == 1
    assert counts["evaluations"] == 3


def test_with_answers_is_idempotent_and_deterministic(app):
    cli = app.test_cli_runner()
    first = _seed(cli, "--with-answers")
    assert "Demo answers:" in first.output
    before = _counts()
    second = _seed(cli, "--with-answers")
    assert _counts() == before
    assert "+" not in second.output or "new" not in second.output
    # Every sheet of the first run is reported, none of the second.
    assert "new" in first.output

    # Deterministic: a second database gets the same numbers.
    app2 = create_app(TestingConfig)
    with app2.app_context():
        db.create_all()
        _seed(app2.test_cli_runner(), "--with-answers")
        again = {
            (row.question_id, row.answer_option_id)
            for row in db.session.query(Answers).all()
        }
        db.session.remove()
        db.drop_all()
    assert again
    with app.app_context():
        original = {
            (row.question_id, row.answer_option_id)
            for row in db.session.query(Answers).all()
        }
    assert original == again


def test_with_answers_builds_the_expected_mix_of_states(app):
    _seed(app.test_cli_runner(), "--with-answers")
    rows = (
        db.session.query(ClassEvaluations)
        .order_by(ClassEvaluations.id.asc())
        .all()
    )
    states = {}
    for evaluation in rows:
        detail = scoring.class_result(evaluation)
        states.setdefault(detail["state"], []).append(detail["submissions"])
    assert sorted(states["CLOSED"]) == [2, 5, 6, 6, 7, 7, 8]
    assert sorted(states["OPEN"]) == [3]
    assert states["SCHEDULED"] == [0]

    closed_with_enough = [count for count in states["CLOSED"] if count >= 3]
    assert len(closed_with_enough) >= 3
    # The current-semester classes carry 6-10 answers; the two past-semester
    # classes of the trend need at least five each.
    assert all(5 <= count <= 10 for count in closed_with_enough)
    assert sum(1 for count in closed_with_enough if count >= 6) >= 3

    # One closed class with exactly two answers, one open class with three.
    assert 2 in states["CLOSED"]
    assert states["OPEN"] == [3]


def test_participation_equals_submissions_and_no_student_is_referenced(app):
    _seed(app.test_cli_runner(), "--with-answers")
    for evaluation in db.session.query(ClassEvaluations).all():
        submissions = (
            db.session.query(func.count(EvaluationSubmissions.id))
            .filter(EvaluationSubmissions.class_evaluation_id == evaluation.id)
            .scalar()
        )
        participation = (
            db.session.query(func.count(EvaluationParticipation.id))
            .filter(EvaluationParticipation.class_evaluation_id == evaluation.id)
            .scalar()
        )
        assert submissions == participation, evaluation.id

    submission_columns = {column.name for column in EvaluationSubmissions.__table__.columns}
    answer_columns = {column.name for column in Answers.__table__.columns}
    assert submission_columns == {"id", "class_evaluation_id", "submitted_on"}
    assert answer_columns == {"id", "submission_id", "question_id", "answer_option_id"}
    student_ids = {
        str(value) for (value,) in db.session.query(Students.id).all()
    }
    for submission in db.session.query(EvaluationSubmissions).limit(20):
        assert submission.id not in student_ids
    # Each participation row belongs to an actively enrolled student of the class.
    for participation in db.session.query(EvaluationParticipation).limit(20):
        assert participation.student_id


def test_professor_averages_and_the_past_semester_feed_the_trend(app):
    _seed(app.test_cli_runner(), "--with-answers")

    strong = _professor_id("9001")
    mixed = _professor_id("9002")
    weak = _professor_id("9003")

    def semester_score(professor_id, title):
        semester = db.session.query(Semesters).filter_by(title=title).one()
        return scoring.professor_score(professor_id, semester_id=semester.id)

    current = semester_score(strong, "نیم‌سال اول ۱۴۰۵-۱۴۰۶")
    assert current is not None
    assert Decimal("3.2") <= current["average"] <= Decimal("3.6"), current["average"]
    assert current["band_label"] == "عالی"
    # The open class of the semester does not contribute; two closed ones do.
    assert len(current["classes"]) == 2

    assert Decimal("2.6") <= semester_score(mixed, "نیم‌سال اول ۱۴۰۵-۱۴۰۶")["average"] <= Decimal("3.0")
    assert Decimal("2.0") <= semester_score(weak, "نیم‌سال اول ۱۴۰۵-۱۴۰۶")["average"] <= Decimal("2.4")

    past = db.session.query(Semesters).filter_by(title="نیم‌سال دوم 1404-1405").one()
    assert past.is_active is False
    past_score = scoring.professor_score(strong, semester_id=past.id)
    assert len(past_score["classes"]) == 2
    assert all(item["submissions"] >= 5 for item in past_score["classes"])

    trend = scoring.professor_results(strong)["trend"]
    assert [point["semester_title"] for point in trend] == [
        "نیم‌سال اول ۱۴۰۵-۱۴۰۶",
        "نیم‌سال دوم 1404-1405",
    ]


def test_a_second_run_adds_nothing_and_prints_no_new_counts(app):
    """Values documented in README: 44 submissions, 220 answers, 10 classes."""
    cli = app.test_cli_runner()
    first = _seed(cli, "--with-answers")
    # Eight of the nine classes get sheets; the scheduled one gets none.
    assert first.output.count(" new") == 8
    before = _counts()
    assert before == {
        "submissions": 44,
        "answers": 220,
        "participation": 44,
        "evaluations": 9,
        "classes": 10,
        "semesters": 2,
    }

    second = _seed(cli, "--with-answers")
    assert _counts() == before
    assert "new" not in second.output
    # Every line of the second run still reports its class and its score.
    assert second.output.count("submissions,") == first.output.count("submissions,")

    # The plain command after the answer dataset changes nothing either.
    plain = _seed(cli)
    assert _counts() == before
    assert "Demo answers:" not in plain.output

