from datetime import datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, UniqueConstraint, event

from app.extensions import db
from app.utils.times import to_tehran, utc_now, utc_now_naive


class Users(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('ADMIN', 'PROFESSOR', 'STUDENT')", name="valid_user_role"
        ),
        CheckConstraint(
            "status IN ('PENDING', 'ACTIVE', 'REJECTED', 'DISABLED')",
            name="valid_user_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.Text, unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="PENDING")
    registered_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class Students(db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    student_number = db.Column(db.Text, unique=True, nullable=False)
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=False)
    search_key = db.Column(db.String(400), nullable=False, default="", index=True)


class Professors(db.Model):
    __tablename__ = "professors"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    personnel_code = db.Column(db.Text, unique=True, nullable=False)
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=False)
    search_key = db.Column(db.String(400), nullable=False, default="", index=True)


class Departments(db.Model):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("name", name="unique_department_name"),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    code = db.Column(db.Text, unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    search_key = db.Column(db.String(400), nullable=False, default="", index=True)


class Courses(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    course_code = db.Column(db.Text, unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    search_key = db.Column(db.String(400), nullable=False, default="", index=True)


class Semesters(db.Model):
    __tablename__ = "semesters"
    __table_args__ = (UniqueConstraint("title", name="unique_semester_title"),)

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    search_key = db.Column(db.String(400), nullable=False, default="", index=True)


class ClassOfferings(db.Model):
    __tablename__ = "class_offerings"
    __table_args__ = (
        UniqueConstraint(
            "course_id", "semester_id", "class_code", name="unique_class_offering"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    professor_id = db.Column(db.Integer, db.ForeignKey("professors.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    class_code = db.Column(db.Text, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Enrollments(db.Model):
    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint("student_id", "class_offering_id", name="unique_enrollment"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    class_offering_id = db.Column(
        db.Integer, db.ForeignKey("class_offerings.id"), nullable=False
    )
    status = db.Column(db.String(30), nullable=False)
    enrolled_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class QuestionSets(db.Model):
    __tablename__ = "question_sets"
    __table_args__ = (
        UniqueConstraint("title", "version", name="unique_question_set_version"),
        CheckConstraint(
            "status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')",
            name="valid_question_set_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    version = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(500), nullable=False, default="")
    status = db.Column(db.String(20), nullable=False, default="DRAFT")
    published_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now_naive)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=utc_now_naive, onupdate=utc_now_naive
    )
    search_key = db.Column(db.String(400), nullable=False, default="", index=True)


class Questions(db.Model):
    __tablename__ = "questions"

    id = db.Column(db.Integer, primary_key=True)
    question_set_id = db.Column(db.Integer, db.ForeignKey("question_sets.id"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    display_order = db.Column(db.Integer, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class AnswerOptions(db.Model):
    __tablename__ = "answer_options"
    __table_args__ = (CheckConstraint("score BETWEEN 1 AND 4", name="valid_answer_score"),)

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id"), nullable=False)
    text = db.Column(db.String(100), nullable=False)
    score = db.Column(db.Integer, nullable=False)
    display_order = db.Column(db.Integer, nullable=False)


class ClassEvaluations(db.Model):
    __tablename__ = "class_evaluations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'CLOSED')",
            name="valid_evaluation_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    class_offering_id = db.Column(
        db.Integer, db.ForeignKey("class_offerings.id"), unique=True, nullable=False
    )
    question_set_id = db.Column(db.Integer, db.ForeignKey("question_sets.id"), nullable=False)
    opens_at = db.Column(db.DateTime, nullable=False)
    closes_at = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="OPEN")
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now_naive)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=utc_now_naive, onupdate=utc_now_naive
    )


class EvaluationParticipation(db.Model):
    __tablename__ = "evaluation_participation"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "class_evaluation_id", name="unique_evaluation_participation"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    class_evaluation_id = db.Column(
        db.Integer, db.ForeignKey("class_evaluations.id"), nullable=False
    )


class EvaluationSubmissions(db.Model):
    """One anonymous answer sheet.

    The key is a random UUID stored as text and the table is declared
    ``WITHOUT ROWID``, so neither the primary key nor the physical row order
    reveals when a sheet was stored or in which order sheets arrived. The only
    time information kept is the Asia/Tehran calendar date.
    """

    __tablename__ = "evaluation_submissions"
    __table_args__ = {"sqlite_with_rowid": False}

    id = db.Column(
        db.Text, primary_key=True, nullable=False, default=lambda: uuid4().hex
    )
    class_evaluation_id = db.Column(
        db.Integer, db.ForeignKey("class_evaluations.id"), nullable=False
    )
    # The Tehran calendar date is the only time information kept; the service
    # always passes it explicitly, the default keeps the column honest for any
    # other caller instead of storing the server-local date.
    submitted_on = db.Column(
        db.Date, nullable=False, default=lambda: to_tehran(utc_now()).date()
    )


class Answers(db.Model):
    """One chosen option of one anonymous submission (UUID key, no rowid)."""

    __tablename__ = "answers"
    __table_args__ = (
        UniqueConstraint("submission_id", "question_id", name="unique_submission_answer"),
        {"sqlite_with_rowid": False},
    )

    id = db.Column(
        db.Text, primary_key=True, nullable=False, default=lambda: uuid4().hex
    )
    submission_id = db.Column(
        db.Text, db.ForeignKey("evaluation_submissions.id"), nullable=False
    )
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id"), nullable=False)
    answer_option_id = db.Column(db.Integer, db.ForeignKey("answer_options.id"), nullable=False)


class DecisionRules(db.Model):
    __tablename__ = "decision_rules"

    id = db.Column(db.Integer, primary_key=True)
    metric = db.Column(db.String(100), nullable=False)
    operator = db.Column(db.String(20), nullable=False)
    threshold = db.Column(db.Float, nullable=False)
    recommendation = db.Column(db.Text, nullable=False)
    priority = db.Column(db.Integer, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class RecommendationLogs(db.Model):
    __tablename__ = "recommendation_logs"

    id = db.Column(db.Integer, primary_key=True)
    professor_id = db.Column(db.Integer, db.ForeignKey("professors.id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    rule_id = db.Column(db.Integer, db.ForeignKey("decision_rules.id"), nullable=False)
    metric_value = db.Column(db.Float, nullable=False)
    recommendation_text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


def _ensure_search_key(mapper, connection, target):
    from app.utils.search import make_search_key

    if isinstance(target, Students):
        target.search_key = make_search_key(
            target.first_name, target.last_name, target.student_number
        )
    elif isinstance(target, Professors):
        target.search_key = make_search_key(
            target.first_name, target.last_name, target.personnel_code
        )
    elif isinstance(target, Departments):
        target.search_key = make_search_key(target.name, target.code)
    elif isinstance(target, Courses):
        target.search_key = make_search_key(target.name, target.course_code)
    elif isinstance(target, Semesters):
        target.search_key = make_search_key(target.title)
    elif isinstance(target, QuestionSets):
        target.search_key = make_search_key(
            target.title, target.version, target.description
        )


for _searchable_model in (
    Students,
    Professors,
    Departments,
    Courses,
    Semesters,
    QuestionSets,
):
    event.listen(_searchable_model, "before_insert", _ensure_search_key)
    event.listen(_searchable_model, "before_update", _ensure_search_key)