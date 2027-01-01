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


class DecisionRule(db.Model):
    """A reviewed recommendation rule. Rules are deactivated, never deleted."""

    __tablename__ = "decision_rules"
    __table_args__ = (
        UniqueConstraint("name", name="unique_decision_rule_name"),
        UniqueConstraint("scope", "priority", name="unique_decision_rule_priority"),
        CheckConstraint(
            "scope IN ('PROFESSOR', 'CLASS')", name="valid_decision_rule_scope"
        ),
        CheckConstraint(
            "operator IN ('LT', 'LTE', 'GT', 'GTE', 'BETWEEN')",
            name="valid_decision_rule_operator",
        ),
        CheckConstraint(
            "level IN ('CRITICAL', 'ATTENTION', 'NORMAL', 'EXCELLENT')",
            name="valid_decision_rule_level",
        ),
        CheckConstraint(
            "(scope = 'PROFESSOR' AND metric IN ('weighted_average', "
            "'participation_rate', 'eligible_responses', "
            "'delta_vs_previous_semester', 'lowest_question_average')) OR "
            "(scope = 'CLASS' AND metric IN ('average', 'participation_rate', "
            "'response_count', 'lowest_question_average'))",
            name="valid_decision_rule_metric",
        ),
        CheckConstraint("length(name) BETWEEN 3 AND 80", name="valid_decision_rule_name_length"),
        CheckConstraint(
            "length(recommendation_text) BETWEEN 5 AND 500",
            name="valid_decision_rule_text_length",
        ),
        CheckConstraint(
            "threshold_max IS NULL OR threshold_max > threshold_min",
            name="valid_decision_rule_thresholds",
        ),
        CheckConstraint(
            "(operator = 'BETWEEN' AND threshold_max IS NOT NULL) OR "
            "(operator != 'BETWEEN' AND threshold_max IS NULL)",
            name="valid_decision_rule_operator_threshold",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    scope = db.Column(db.String(20), nullable=False)
    metric = db.Column(db.String(40), nullable=False)
    operator = db.Column(db.String(10), nullable=False)
    threshold_min = db.Column(db.Numeric(10, 4), nullable=False)
    threshold_max = db.Column(db.Numeric(10, 4), nullable=True)
    level = db.Column(db.String(20), nullable=False)
    recommendation_text = db.Column(db.String(500), nullable=False)
    priority = db.Column(db.Integer, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now_naive)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=utc_now_naive, onupdate=utc_now_naive
    )


class DecisionRun(db.Model):
    """One recorded analysis of a semester; earlier runs stay untouched."""

    __tablename__ = "decision_runs"

    id = db.Column(db.Text, primary_key=True, nullable=False, default=lambda: uuid4().hex)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False)
    created_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now_naive)
    counts = db.Column(db.JSON, nullable=False, default=dict)


class RecommendationLog(db.Model):
    """One recommendation snapshot for a professor or a class evaluation.

    Every snapshot column is immutable after creation; only the review columns
    (``review_status``, ``review_note``, ``reviewed_by_admin_id``, ``reviewed_at``)
    may change, and only through the decision service. Nothing here identifies a
    student.
    """

    __tablename__ = "recommendation_logs"
    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('PROFESSOR', 'CLASS')", name="valid_log_subject_type"
        ),
        CheckConstraint(
            "level IN ('CRITICAL', 'ATTENTION', 'INSUFFICIENT_DATA', 'NORMAL', "
            "'EXCELLENT')",
            name="valid_log_level",
        ),
        CheckConstraint(
            "review_status IN ('PENDING', 'ACCEPTED', 'DISMISSED')",
            name="valid_log_review_status",
        ),
        CheckConstraint(
            "(subject_type = 'PROFESSOR' AND professor_id IS NOT NULL AND "
            "class_evaluation_id IS NULL) OR (subject_type = 'CLASS' AND "
            "class_evaluation_id IS NOT NULL AND professor_id IS NULL)",
            name="valid_log_one_subject",
        ),
        CheckConstraint(
            "review_note IS NULL OR length(review_note) <= 500",
            name="valid_log_review_note_length",
        ),
    )

    id = db.Column(db.Text, primary_key=True, nullable=False, default=lambda: uuid4().hex)
    run_id = db.Column(db.Text, db.ForeignKey("decision_runs.id"), nullable=False)
    subject_type = db.Column(db.String(20), nullable=False)
    professor_id = db.Column(db.Integer, db.ForeignKey("professors.id"), nullable=True)
    class_evaluation_id = db.Column(
        db.Integer, db.ForeignKey("class_evaluations.id"), nullable=True
    )
    level = db.Column(db.String(20), nullable=False)
    metrics_snapshot = db.Column(db.JSON, nullable=False, default=dict)
    matched_rules = db.Column(db.JSON, nullable=False, default=list)
    primary_recommendation = db.Column(db.Text, nullable=False)
    explanation = db.Column(db.Text, nullable=False)
    review_status = db.Column(db.String(20), nullable=False, default="PENDING")
    review_note = db.Column(db.String(500), nullable=True)
    reviewed_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=True
    )
    reviewed_at = db.Column(db.DateTime, nullable=True)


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