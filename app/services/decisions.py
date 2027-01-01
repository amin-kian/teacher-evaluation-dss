"""Decision support: rules, metric evaluation and recorded recommendation runs.

The system only *recommends*: nothing is applied to a professor, a class or an
evaluation. A run stores immutable snapshots (metrics, matched rules, primary
recommendation and explanation) that an administrator reviews later; editing
or deactivating a rule never changes an existing snapshot. Every metric value
comes from :mod:`app.services.scoring` (``decision_metrics``), and the review
fields are the only columns a review may change.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import func

from app.extensions import db
from app.models import (
    ClassEvaluations,
    DecisionRule,
    DecisionRun,
    Professors,
    RecommendationLog,
    Semesters,
    Users,
)
from app.services import scoring
from app.services import semesters as semester_service
from app.services.errors import ServiceError
from app.utils.search import normalize_label, normalize_search, normalize_text
from app.utils.times import utc_now_naive

SCOPE_PROFESSOR = "PROFESSOR"
SCOPE_CLASS = "CLASS"
SCOPES = (SCOPE_PROFESSOR, SCOPE_CLASS)
SCOPE_LABELS = {SCOPE_PROFESSOR: "استاد", SCOPE_CLASS: "کلاس"}

OPERATOR_LT = "LT"
OPERATOR_LTE = "LTE"
OPERATOR_GT = "GT"
OPERATOR_GTE = "GTE"
OPERATOR_BETWEEN = "BETWEEN"
OPERATORS = (OPERATOR_LT, OPERATOR_LTE, OPERATOR_GT, OPERATOR_GTE, OPERATOR_BETWEEN)
OPERATOR_LABELS = {
    OPERATOR_LT: "کمتر از",
    OPERATOR_LTE: "کمتر یا مساوی",
    OPERATOR_GT: "بیشتر از",
    OPERATOR_GTE: "بیشتر یا مساوی",
    OPERATOR_BETWEEN: "بین",
}
OPERATOR_SIGNS = {
    OPERATOR_LT: "<",
    OPERATOR_LTE: "≤",
    OPERATOR_GT: ">",
    OPERATOR_GTE: "≥",
    OPERATOR_BETWEEN: "بین",
}
OPERATOR_OPTIONS = [(key, OPERATOR_LABELS[key]) for key in OPERATORS]

RULE_LEVELS = ("CRITICAL", "ATTENTION", "NORMAL", "EXCELLENT")
LEVEL_CRITICAL = "CRITICAL"
LEVEL_ATTENTION = "ATTENTION"
LEVEL_INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
LEVEL_NORMAL = "NORMAL"
LEVEL_EXCELLENT = "EXCELLENT"
LOG_LEVELS = (
    LEVEL_CRITICAL,
    LEVEL_ATTENTION,
    LEVEL_INSUFFICIENT_DATA,
    LEVEL_NORMAL,
    LEVEL_EXCELLENT,
)
LEVEL_LABELS = {
    LEVEL_CRITICAL: "بحرانی",
    LEVEL_ATTENTION: "نیازمند توجه",
    LEVEL_INSUFFICIENT_DATA: "داده ناکافی",
    LEVEL_NORMAL: "عادی",
    LEVEL_EXCELLENT: "عالی",
}
LEVEL_BADGES = {
    LEVEL_CRITICAL: "REJECTED",
    LEVEL_ATTENTION: "PENDING",
    LEVEL_INSUFFICIENT_DATA: "PENDING",
    LEVEL_NORMAL: "ACTIVE",
    LEVEL_EXCELLENT: "ACTIVE",
}
LEVEL_ORDER = {level: index for index, level in enumerate(LOG_LEVELS)}

REVIEW_PENDING = "PENDING"
REVIEW_ACCEPTED = "ACCEPTED"
REVIEW_DISMISSED = "DISMISSED"
REVIEW_STATUSES = (REVIEW_PENDING, REVIEW_ACCEPTED, REVIEW_DISMISSED)
REVIEW_LABELS = {
    REVIEW_PENDING: "در انتظار بررسی",
    REVIEW_ACCEPTED: "پذیرفته شد",
    REVIEW_DISMISSED: "رد شد",
}
REVIEW_BADGES = {
    REVIEW_PENDING: "PENDING",
    REVIEW_ACCEPTED: "ACTIVE",
    REVIEW_DISMISSED: "REJECTED",
}

NO_MATCH_RECOMMENDATION = "نیاز به اقدام خاصی نیست"
NO_MATCH_EXPLANATION = (
    "هیچ قانون فعالی با داده‌های فعلی مطابقت ندارد؛ نیاز به اقدام خاصی نیست."
)
INSUFFICIENT_RECOMMENDATION = (
    "داده کافی برای تصمیم‌گیری وجود ندارد؛ پس از افزایش پاسخ‌ها دوباره بررسی شود."
)

UNIT_SCORE = "score"
UNIT_PERCENT = "percent"
UNIT_COUNT = "count"
UNIT_LABELS = {
    UNIT_SCORE: "امتیاز",
    UNIT_PERCENT: "درصد",
    UNIT_COUNT: "پاسخ",
}
UNIT_HINTS = {
    UNIT_SCORE: "امتیاز (مقیاس 1 تا 4)",
    UNIT_PERCENT: "درصد (0 تا 100)",
    UNIT_COUNT: "تعداد پاسخ",
}

# The fixed metric list: label, unit and valid range of every metric, used by
# validation, condition text and the live simulation.
METRIC_DEFS = {
    SCOPE_PROFESSOR: {
        "weighted_average": {
            "label": "میانگین وزنی",
            "unit": UNIT_SCORE,
            "min": Decimal("1"),
            "max": Decimal("4"),
            "integer": False,
        },
        "participation_rate": {
            "label": "نرخ مشارکت",
            "unit": UNIT_PERCENT,
            "min": Decimal("0"),
            "max": Decimal("100"),
            "integer": False,
        },
        "eligible_responses": {
            "label": "پاسخ‌های واجد شرایط",
            "unit": UNIT_COUNT,
            "min": Decimal("0"),
            "max": None,
            "integer": True,
        },
        "delta_vs_previous_semester": {
            "label": "تغییر نسبت به نیم‌سال قبل",
            "unit": UNIT_SCORE,
            "min": Decimal("-3"),
            "max": Decimal("3"),
            "integer": False,
        },
        "lowest_question_average": {
            "label": "کمترین میانگین پرسش",
            "unit": UNIT_SCORE,
            "min": Decimal("1"),
            "max": Decimal("4"),
            "integer": False,
        },
    },
    SCOPE_CLASS: {
        "average": {
            "label": "میانگین کلاس",
            "unit": UNIT_SCORE,
            "min": Decimal("1"),
            "max": Decimal("4"),
            "integer": False,
        },
        "participation_rate": {
            "label": "نرخ مشارکت",
            "unit": UNIT_PERCENT,
            "min": Decimal("0"),
            "max": Decimal("100"),
            "integer": False,
        },
        "response_count": {
            "label": "تعداد پاسخ‌ها",
            "unit": UNIT_COUNT,
            "min": Decimal("0"),
            "max": None,
            "integer": True,
        },
        "lowest_question_average": {
            "label": "کمترین میانگین پرسش",
            "unit": UNIT_SCORE,
            "min": Decimal("1"),
            "max": Decimal("4"),
            "integer": False,
        },
    },
}

METRIC_LABELS = {}
for _scope_defs in METRIC_DEFS.values():
    for _key, _def in _scope_defs.items():
        METRIC_LABELS.setdefault(_key, _def["label"])

NAME_MIN = 3
NAME_MAX = 80
TEXT_MIN = 5
TEXT_MAX = 500
NOTE_MAX = 500

DEFAULT_RULES = (
    {
        "name": "میانگین بسیار پایین",
        "scope": SCOPE_PROFESSOR,
        "metric": "weighted_average",
        "operator": OPERATOR_LT,
        "threshold_min": Decimal("1.75"),
        "threshold_max": None,
        "level": LEVEL_CRITICAL,
        "recommendation_text": (
            "پیشنهاد می‌شود جلسه بررسی فوری با استاد برگزار و برنامه بهبود تدوین شود."
        ),
        "priority": 10,
    },
    {
        "name": "میانگین پایین‌تر از حد انتظار",
        "scope": SCOPE_PROFESSOR,
        "metric": "weighted_average",
        "operator": OPERATOR_LT,
        "threshold_min": Decimal("2.5"),
        "threshold_max": None,
        "level": LEVEL_ATTENTION,
        "recommendation_text": (
            "پیشنهاد می‌شود نتایج با استاد مرور و حمایت آموزشی در نظر گرفته شود."
        ),
        "priority": 20,
    },
    {
        "name": "افت محسوس نسبت به نیم‌سال قبل",
        "scope": SCOPE_PROFESSOR,
        "metric": "delta_vs_previous_semester",
        "operator": OPERATOR_LTE,
        "threshold_min": Decimal("-0.5"),
        "threshold_max": None,
        "level": LEVEL_ATTENTION,
        "recommendation_text": "پیشنهاد می‌شود علت افت عملکرد بررسی شود.",
        "priority": 30,
    },
    {
        "name": "مشارکت پایین",
        "scope": SCOPE_PROFESSOR,
        "metric": "participation_rate",
        "operator": OPERATOR_LT,
        "threshold_min": Decimal("40"),
        "threshold_max": None,
        "level": LEVEL_ATTENTION,
        "recommendation_text": (
            "پیشنهاد می‌شود اطلاع‌رسانی برای مشارکت دانشجویان تقویت شود تا نتیجه "
            "قابل‌اعتمادتر شود."
        ),
        "priority": 40,
    },
    {
        "name": "عملکرد عالی",
        "scope": SCOPE_PROFESSOR,
        "metric": "weighted_average",
        "operator": OPERATOR_GTE,
        "threshold_min": Decimal("3.25"),
        "threshold_max": None,
        "level": LEVEL_EXCELLENT,
        "recommendation_text": (
            "پیشنهاد می‌شود از تجربه این استاد برای بهبود سایر دروس استفاده و از "
            "او تقدیر شود."
        ),
        "priority": 50,
    },
    {
        "name": "عملکرد مطلوب",
        "scope": SCOPE_PROFESSOR,
        "metric": "weighted_average",
        "operator": OPERATOR_BETWEEN,
        "threshold_min": Decimal("2.5"),
        "threshold_max": Decimal("3.25"),
        "level": LEVEL_NORMAL,
        "recommendation_text": "عملکرد مطلوب است.",
        "priority": 60,
    },
    {
        "name": "میانگین کلاس بسیار پایین",
        "scope": SCOPE_CLASS,
        "metric": "average",
        "operator": OPERATOR_LT,
        "threshold_min": Decimal("1.75"),
        "threshold_max": None,
        "level": LEVEL_CRITICAL,
        "recommendation_text": (
            "پیشنهاد می‌شود جلسه بررسی فوری با استاد برگزار و برنامه بهبود برای "
            "این کلاس تدوین شود."
        ),
        "priority": 10,
    },
    {
        "name": "میانگین کلاس پایین",
        "scope": SCOPE_CLASS,
        "metric": "average",
        "operator": OPERATOR_LT,
        "threshold_min": Decimal("2.5"),
        "threshold_max": None,
        "level": LEVEL_ATTENTION,
        "recommendation_text": (
            "پیشنهاد می‌شود نتایج این کلاس با استاد مرور و حمایت آموزشی در نظر "
            "گرفته شود."
        ),
        "priority": 20,
    },
    {
        "name": "ضعف در یک پرسش",
        "scope": SCOPE_CLASS,
        "metric": "lowest_question_average",
        "operator": OPERATOR_LT,
        "threshold_min": Decimal("2.0"),
        "threshold_max": None,
        "level": LEVEL_ATTENTION,
        "recommendation_text": "پیشنهاد می‌شود پرسش ضعیف‌تر در این کلاس بررسی شود.",
        "priority": 30,
    },
    {
        "name": "کلاس برجسته",
        "scope": SCOPE_CLASS,
        "metric": "average",
        "operator": OPERATOR_GTE,
        "threshold_min": Decimal("3.25"),
        "threshold_max": None,
        "level": LEVEL_EXCELLENT,
        "recommendation_text": (
            "پیشنهاد می‌شود از تجربه این کلاس برای بهبود سایر کلاس‌ها استفاده شود."
        ),
        "priority": 40,
    },
)


# ---------------------------------------------------------------------------
# Formatting and condition text
# ---------------------------------------------------------------------------


def format_number(value) -> str:
    """A number with English digits and no trailing zeros («2.5», «-0.5»)."""
    if value is None:
        return "—"
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return "—"
    if number == number.to_integral_value():
        return str(number.quantize(Decimal("1")))
    return format(number.normalize(), "f")


def metric_label(metric, *, scope=None) -> str:
    defs = METRIC_DEFS.get(scope) if scope else None
    if defs and metric in defs:
        return defs[metric]["label"]
    return METRIC_LABELS.get(metric, metric or "")


def metric_unit(metric, *, scope=None) -> str:
    defs = METRIC_DEFS.get(scope, {}) if scope else {}
    if metric in defs:
        return UNIT_LABELS[defs[metric]["unit"]]
    for scope_defs in METRIC_DEFS.values():
        if metric in scope_defs:
            return UNIT_LABELS[scope_defs[metric]["unit"]]
    return ""


def _field(source, name, default=None):
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


def condition_text(rule) -> str:
    """Persian condition text with English digits, e.g. «میانگین وزنی کمتر از 2.5»."""
    scope = _field(rule, "scope")
    metric = _field(rule, "metric")
    operator = _field(rule, "operator")
    low = format_number(_field(rule, "threshold_min"))
    high = format_number(_field(rule, "threshold_max"))
    label = metric_label(metric, scope=scope)
    if operator == OPERATOR_BETWEEN:
        return f"{label} بین {low} تا {high}"
    return f"{label} {OPERATOR_LABELS.get(operator, operator)} {low}"


def explanation_for(metric, operator, threshold_min, threshold_max, value, *, scope=None):
    """Why a rule matched, with the real value, e.g. «میانگین وزنی 2.31 کمتر از 2.5 است»."""
    label = metric_label(metric, scope=scope)
    value_text = format_number(value)
    low = format_number(threshold_min)
    high = format_number(threshold_max)
    if operator == OPERATOR_BETWEEN:
        return f"{label} {value_text} بین {low} تا {high} است"
    return f"{label} {value_text} {OPERATOR_LABELS.get(operator, operator)} {low} است"


# ---------------------------------------------------------------------------
# Validation (pure helpers)
# ---------------------------------------------------------------------------


def _parse_decimal(raw, *, field, error):
    text = normalize_text(raw)
    if text == "":
        return None
    cleaned = text.replace("٫", ".")
    try:
        value = Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise ServiceError(error, field=field) from exc
    if not value.is_finite():
        raise ServiceError(error, field=field)
    return value


def _parse_int(text, *, field, error, minimum=None, maximum=None):
    normalized = normalize_text(text)
    if not normalized or not normalized.isdigit():
        raise ServiceError(error, field=field)
    value = int(normalized)
    if minimum is not None and value < minimum:
        raise ServiceError(error, field=field)
    if maximum is not None and value > maximum:
        raise ServiceError(error, field=field)
    return value


def _check_metric_threshold(scope, metric, value, *, field, label):
    definition = METRIC_DEFS[scope][metric]
    if definition["integer"] and value != value.to_integral_value():
        raise ServiceError(f"{label} باید عدد صحیح باشد.", field=field)
    if definition["min"] is not None and value < definition["min"]:
        raise ServiceError(
            f"{label} باید دست‌کم {format_number(definition['min'])} باشد.", field=field
        )
    if definition["max"] is not None and value > definition["max"]:
        raise ServiceError(
            f"{label} باید حداکثر {format_number(definition['max'])} باشد.", field=field
        )
    return value


def validate_rule(payload, *, exclude_id=None) -> dict:
    """Validate a rule form; returns cleaned values or raises ``ServiceError``.

    ``exclude_id`` lets an edit keep its own name and priority. Every error is
    a friendly Persian message on the field that caused it.
    """
    raw_name = _field(payload, "name", "")
    name = normalize_label(raw_name)
    if len(name) < NAME_MIN or len(name) > NAME_MAX:
        raise ServiceError(
            f"نام قانون باید بین {NAME_MIN} تا {NAME_MAX} نویسه باشد.", field="name"
        )
    duplicate = db.session.query(DecisionRule.id).filter(
        func.lower(DecisionRule.name) == name.lower()
    )
    if exclude_id is not None:
        duplicate = duplicate.filter(DecisionRule.id != exclude_id)
    if duplicate.first():
        raise ServiceError("قانونی با این نام قبلاً ثبت شده است.", field="name")

    scope = str(_field(payload, "scope", "") or "").strip().upper()
    if scope not in SCOPES:
        raise ServiceError("دامنهٔ قانون معتبر نیست.", field="scope")

    metric = str(_field(payload, "metric", "") or "").strip()
    if metric not in METRIC_DEFS[scope]:
        raise ServiceError("شاخص انتخاب‌شده برای این دامنه معتبر نیست.", field="metric")
    metric_info = METRIC_DEFS[scope][metric]

    operator = str(_field(payload, "operator", "") or "").strip().upper()
    if operator not in OPERATORS:
        raise ServiceError("عملگر مقایسه معتبر نیست.", field="operator")

    number_error = "آستانه باید عدد انگلیسی معتبر باشد."
    threshold_min = _parse_decimal(
        _field(payload, "threshold_min", ""), field="threshold_min", error=number_error
    )
    if threshold_min is None:
        raise ServiceError("مقدار آستانه را وارد کنید.", field="threshold_min")
    _check_metric_threshold(
        scope, metric, threshold_min, field="threshold_min", label="مقدار آستانه"
    )

    raw_max = normalize_text(_field(payload, "threshold_max", ""))
    threshold_max = None
    if operator == OPERATOR_BETWEEN:
        threshold_max = _parse_decimal(
            _field(payload, "threshold_max", ""), field="threshold_max", error=number_error
        )
        if threshold_max is None:
            raise ServiceError(
                "برای عملگر «بین» باید هر دو آستانه را وارد کنید.", field="threshold_max"
            )
        _check_metric_threshold(
            scope, metric, threshold_max, field="threshold_max", label="آستانهٔ دوم"
        )
        if threshold_max <= threshold_min:
            raise ServiceError(
                "آستانهٔ دوم باید بزرگ‌تر از آستانهٔ اول باشد.", field="threshold_max"
            )
    elif raw_max:
        threshold_max = _parse_decimal(
            _field(payload, "threshold_max", ""), field="threshold_max", error=number_error
        )

    level = str(_field(payload, "level", "") or "").strip().upper()
    if level not in RULE_LEVELS:
        raise ServiceError("سطح قانون معتبر نیست.", field="level")

    recommendation_text = normalize_label(_field(payload, "recommendation_text", ""))
    if len(recommendation_text) < TEXT_MIN or len(recommendation_text) > TEXT_MAX:
        raise ServiceError(
            f"متن پیشنهاد باید بین {TEXT_MIN} تا {TEXT_MAX} نویسه باشد.",
            field="recommendation_text",
        )

    priority = _parse_int(
        _field(payload, "priority", ""),
        field="priority",
        error="اولویت باید عدد صحیح انگلیسی بین 1 تا 99999 باشد.",
        minimum=1,
        maximum=99999,
    )
    duplicate_priority = db.session.query(DecisionRule.id).filter(
        DecisionRule.scope == scope, DecisionRule.priority == priority
    )
    if exclude_id is not None:
        duplicate_priority = duplicate_priority.filter(DecisionRule.id != exclude_id)
    if duplicate_priority.first():
        raise ServiceError(
            "این اولویت در این دامنه قبلاً استفاده شده است.", field="priority"
        )

    raw_active = _field(payload, "is_active", None)
    if raw_active is None:
        is_active = True
    elif isinstance(raw_active, bool):
        is_active = raw_active
    else:
        is_active = str(raw_active).strip().lower() in {"1", "true", "on", "yes"}

    return {
        "name": name,
        "scope": scope,
        "metric": metric,
        "operator": operator,
        "threshold_min": threshold_min,
        "threshold_max": threshold_max
        if operator == OPERATOR_BETWEEN
        else None,
        "level": level,
        "recommendation_text": recommendation_text,
        "priority": priority,
        "is_active": is_active,
    }


# ---------------------------------------------------------------------------
# Engine (pure evaluation)
# ---------------------------------------------------------------------------


def _decimal(value):
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def matches_condition(operator, value, threshold_min, threshold_max=None) -> bool:
    """Apply one comparison operator; ``BETWEEN`` includes both ends."""
    if value is None or threshold_min is None:
        return False
    number = _decimal(value)
    low = _decimal(threshold_min)
    if operator == OPERATOR_LT:
        return number < low
    if operator == OPERATOR_LTE:
        return number <= low
    if operator == OPERATOR_GT:
        return number > low
    if operator == OPERATOR_GTE:
        return number >= low
    if operator == OPERATOR_BETWEEN:
        if threshold_max is None:
            return False
        return low <= number <= _decimal(threshold_max)
    return False


def evaluate_subject(metrics: dict, rules) -> dict:
    """Evaluate every active rule for one subject's metrics.

    A metric that is ``None`` or missing never matches. All active rules are
    taken in priority order, every match is recorded, and the first match is the
    primary recommendation. No match yields ``NORMAL`` with the standard text.
    """
    active = [rule for rule in (rules or []) if _field(rule, "is_active", True)]
    active.sort(
        key=lambda rule: (
            int(_field(rule, "priority", 0) or 0),
            int(_field(rule, "id", 0) or 0),
        )
    )
    matched = []
    primary_rule = None
    primary_value = None
    for rule in active:
        metric = _field(rule, "metric")
        value = (metrics or {}).get(metric)
        if value is None:
            continue
        operator = _field(rule, "operator")
        threshold_min = _field(rule, "threshold_min")
        threshold_max = _field(rule, "threshold_max")
        if not matches_condition(operator, value, threshold_min, threshold_max):
            continue
        entry = {
            "rule_id": _field(rule, "id"),
            "name": _field(rule, "name", ""),
            "condition_text": condition_text(rule),
            "recommendation_text": _field(rule, "recommendation_text", ""),
            "level": _field(rule, "level", LEVEL_NORMAL),
        }
        matched.append(entry)
        if primary_rule is None:
            primary_rule = rule
            primary_value = value
    if primary_rule is None:
        return {
            "level": LEVEL_NORMAL,
            "primary_recommendation": NO_MATCH_RECOMMENDATION,
            "matched_rules": [],
            "explanation": NO_MATCH_EXPLANATION,
        }
    explanation = explanation_for(
        _field(primary_rule, "metric"),
        _field(primary_rule, "operator"),
        _field(primary_rule, "threshold_min"),
        _field(primary_rule, "threshold_max"),
        primary_value,
        scope=_field(primary_rule, "scope"),
    )
    return {
        "level": _field(primary_rule, "level", LEVEL_NORMAL),
        "primary_recommendation": matched[0]["recommendation_text"],
        "matched_rules": matched,
        "explanation": explanation,
    }


def low_sample_result(metrics: dict) -> dict:
    """The fixed INSUFFICIENT_DATA result of a low-sample professor."""
    responses = metrics.get("eligible_responses")
    count = "—" if responses is None else format_number(responses)
    return {
        "level": LEVEL_INSUFFICIENT_DATA,
        "primary_recommendation": INSUFFICIENT_RECOMMENDATION,
        "matched_rules": [],
        "explanation": (
            f"تعداد پاسخ‌های واجد شرایط ({count}) کمتر از "
            f"{scoring.LOW_SAMPLE_RESPONSES} است؛ بنابراین هیچ قانونی برای این "
            "استاد بررسی نمی‌شود."
        ),
    }


# ---------------------------------------------------------------------------
# Rule CRUD (rules are deactivated, never deleted)
# ---------------------------------------------------------------------------


def list_rules(*, query="", scope="", level="", status=""):
    """All rules matching the live filters, in scope then priority order."""
    query = normalize_search(query)
    tokens = [token for token in query.split(" ") if token]
    scope = (scope or "").strip().upper()
    level = (level or "").strip().upper()
    status = (status or "").strip().lower()
    rows = db.session.query(DecisionRule).all()
    result = []
    for rule in rows:
        if scope in SCOPES and rule.scope != scope:
            continue
        if level in RULE_LEVELS and rule.level != level:
            continue
        if status == "active" and not rule.is_active:
            continue
        if status == "inactive" and rule.is_active:
            continue
        haystack = normalize_search(
            " ".join((rule.name, rule.recommendation_text))
        )
        if tokens and not all(token in haystack for token in tokens):
            continue
        result.append(rule)
    result.sort(
        key=lambda rule: (
            SCOPES.index(rule.scope) if rule.scope in SCOPES else len(SCOPES),
            rule.priority,
            rule.id,
        )
    )
    return result


def get_rule(rule_id):
    try:
        return db.session.get(DecisionRule, int(rule_id))
    except (TypeError, ValueError):
        return None


def next_priority(scope) -> int:
    """The next free multiple of 10 for one scope (10 when none exists)."""
    top = (
        db.session.query(func.max(DecisionRule.priority))
        .filter(DecisionRule.scope == scope)
        .scalar()
    )
    return (int(top) + 10) if top is not None else 10


def create_rule(payload) -> DecisionRule:
    values = validate_rule(payload)
    rule = DecisionRule(**values)
    db.session.add(rule)
    db.session.commit()
    return rule


def update_rule(rule, payload) -> DecisionRule:
    values = validate_rule(payload, exclude_id=rule.id)
    for key, value in values.items():
        setattr(rule, key, value)
    db.session.commit()
    return rule


def set_rule_active(rule, active) -> DecisionRule:
    rule.is_active = bool(active)
    db.session.commit()
    return rule


def duplicate_active_rule(values, *, exclude_id=None):
    """An existing active rule with the same scope, metric, operator and thresholds."""
    query = db.session.query(DecisionRule).filter(
        DecisionRule.is_active.is_(True),
        DecisionRule.scope == values["scope"],
        DecisionRule.metric == values["metric"],
        DecisionRule.operator == values["operator"],
        DecisionRule.threshold_min == values["threshold_min"],
    )
    if values.get("threshold_max") is None:
        query = query.filter(DecisionRule.threshold_max.is_(None))
    else:
        query = query.filter(DecisionRule.threshold_max == values["threshold_max"])
    if exclude_id is not None:
        query = query.filter(DecisionRule.id != exclude_id)
    return query.order_by(DecisionRule.priority.asc()).first()


def ensure_default_rules() -> dict:
    """Create the default rules once; existing names are skipped (idempotent)."""
    existing = {
        name.lower()
        for (name,) in db.session.query(DecisionRule.name).all()
    }
    created = 0
    skipped = 0
    for spec in DEFAULT_RULES:
        if spec["name"].lower() in existing:
            skipped += 1
            continue
        db.session.add(DecisionRule(**spec, is_active=True))
        existing.add(spec["name"].lower())
        created += 1
    if created:
        db.session.commit()
    return {"created": created, "skipped": skipped}


def active_rules_by_scope() -> dict:
    rows = (
        db.session.query(DecisionRule)
        .filter(DecisionRule.is_active.is_(True))
        .order_by(DecisionRule.priority.asc(), DecisionRule.id.asc())
        .all()
    )
    grouped = {SCOPE_PROFESSOR: [], SCOPE_CLASS: []}
    for rule in rows:
        grouped.setdefault(rule.scope, []).append(rule)
    return grouped


# ---------------------------------------------------------------------------
# Simulation (read-only, never stores)
# ---------------------------------------------------------------------------


def _draft_values(draft):
    """Read the draft condition fields; returns ``(values, error_message)``."""
    scope = str(_field(draft, "scope", "") or "").strip().upper()
    if scope not in SCOPES:
        return None, "دامنهٔ قانون را انتخاب کنید."
    metric = str(_field(draft, "metric", "") or "").strip()
    if metric not in METRIC_DEFS[scope]:
        return None, "شاخص را انتخاب کنید."
    operator = str(_field(draft, "operator", "") or "").strip().upper()
    if operator not in OPERATORS:
        return None, "عملگر مقایسه را انتخاب کنید."
    try:
        low = _parse_decimal(
            _field(draft, "threshold_min", ""),
            field="threshold_min",
            error="آستانه باید عدد انگلیسی معتبر باشد.",
        )
        if low is None:
            return None, "مقدار آستانه را وارد کنید."
        _check_metric_threshold(
            scope, metric, low, field="threshold_min", label="مقدار آستانه"
        )
        high = None
        if operator == OPERATOR_BETWEEN:
            high = _parse_decimal(
                _field(draft, "threshold_max", ""),
                field="threshold_max",
                error="آستانه باید عدد انگلیسی معتبر باشد.",
            )
            if high is None:
                return None, "برای عملگر «بین» باید هر دو آستانه را وارد کنید."
            _check_metric_threshold(
                scope, metric, high, field="threshold_max", label="آستانهٔ دوم"
            )
            if high <= low:
                return None, "آستانهٔ دوم باید بزرگ‌تر از آستانهٔ اول باشد."
    except ServiceError as error:
        return None, str(error)
    return {
        "scope": scope,
        "metric": metric,
        "operator": operator,
        "threshold_min": low,
        "threshold_max": high,
    }, None


def simulate_rule(rule_draft, semester_id) -> dict:
    """Subjects of one semester that a draft rule would match (stores nothing).

    Read-only: it builds the same metrics a real run uses and applies the same
    low-sample rule (a professor below the threshold is never evaluated), so a
    real run records the same matches for the same rule.
    """
    values, error = _draft_values(rule_draft)
    if error is not None:
        return {"ok": False, "error": error, "count": 0, "matches": []}
    semester = db.session.get(Semesters, int(semester_id))
    if semester is None:
        return {
            "ok": False,
            "error": "نیم‌سال انتخاب‌شده معتبر نیست.",
            "count": 0,
            "matches": [],
        }
    bundle = scoring.decision_metrics(semester.id)
    entries = (
        bundle["professors"]
        if values["scope"] == SCOPE_PROFESSOR
        else bundle["classes"]
    )
    matches = []
    subject_count = 0
    valued_count = 0
    for entry in entries:
        if values["scope"] == SCOPE_PROFESSOR and entry.get("low_sample"):
            continue
        subject_count += 1
        value = entry["metrics"].get(values["metric"])
        if value is None:
            continue
        valued_count += 1
        if matches_condition(
            values["operator"], value, values["threshold_min"], values["threshold_max"]
        ):
            matches.append(
                {
                    "name": entry["name"],
                    "value": value,
                    "value_text": format_number(value),
                }
            )
    draft_view = {"scope": values["scope"], **values}
    return {
        "ok": True,
        "error": None,
        "count": len(matches),
        "matches": matches,
        "subject_count": subject_count,
        "valued_count": valued_count,
        "condition_text": condition_text(draft_view),
        "metric_label": metric_label(values["metric"], scope=values["scope"]),
        "semester_title": semester.title,
    }


# ---------------------------------------------------------------------------
# Runs and review
# ---------------------------------------------------------------------------


def _json_metrics(metrics: dict) -> dict:
    """Metrics as JSON-friendly numbers (values or ``None``)."""
    snapshot = {}
    for key, value in metrics.items():
        if isinstance(value, Decimal):
            snapshot[key] = float(value)
        else:
            snapshot[key] = value
    return snapshot


def run_decisions(semester_id, admin_id) -> DecisionRun:
    """Analyse one semester and store one run with immutable snapshots.

    Builds every metric through :func:`scoring.decision_metrics`, applies the
    low-sample rule (a professor below ``LOW_SAMPLE_RESPONSES`` gets
    ``INSUFFICIENT_DATA`` and no rule is evaluated), evaluates the active rules
    of each scope and stores the run and its logs in one transaction. Earlier
    runs are never touched, so running twice creates a second run.
    """
    try:
        semester = db.session.get(Semesters, int(semester_id))
    except (TypeError, ValueError):
        semester = None
    if semester is None:
        raise ServiceError("نیم‌سال انتخاب‌شده معتبر نیست.", field="semester")
    admin = db.session.get(Users, int(admin_id)) if admin_id is not None else None
    if admin is None:
        raise ServiceError("مدیر ثبت‌کنندهٔ اجرا معتبر نیست.", field="admin_id")

    bundle = scoring.decision_metrics(semester.id)
    grouped = active_rules_by_scope()
    level_counts = {level: 0 for level in LOG_LEVELS}
    logs = []

    def add_log(subject_type, *, professor_id, evaluation_id, metrics, result):
        level_counts[result["level"]] = level_counts.get(result["level"], 0) + 1
        logs.append(
            RecommendationLog(
                subject_type=subject_type,
                professor_id=professor_id,
                class_evaluation_id=evaluation_id,
                level=result["level"],
                metrics_snapshot=_json_metrics(metrics),
                matched_rules=result["matched_rules"],
                primary_recommendation=result["primary_recommendation"],
                explanation=result["explanation"],
                review_status=REVIEW_PENDING,
            )
        )

    for entry in bundle["professors"]:
        metrics = entry["metrics"]
        if entry.get("low_sample"):
            result = low_sample_result(metrics)
        else:
            result = evaluate_subject(metrics, grouped[SCOPE_PROFESSOR])
        add_log(
            SCOPE_PROFESSOR,
            professor_id=entry["professor_id"],
            evaluation_id=None,
            metrics=metrics,
            result=result,
        )
    for entry in bundle["classes"]:
        metrics = entry["metrics"]
        result = evaluate_subject(metrics, grouped[SCOPE_CLASS])
        add_log(
            SCOPE_CLASS,
            professor_id=None,
            evaluation_id=entry["evaluation_id"],
            metrics=metrics,
            result=result,
        )

    counts = {
        "professors_decided": len(bundle["professors"]),
        "classes_decided": len(bundle["classes"]),
        "skipped_no_data": bundle["skipped_no_data"],
        "levels": level_counts,
    }
    run = DecisionRun(
        semester_id=semester.id,
        created_by_admin_id=admin.id,
        created_at=utc_now_naive(),
        counts=counts,
    )
    try:
        db.session.add(run)
        db.session.flush()
        for log in logs:
            log.run_id = run.id
            db.session.add(log)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return run


def get_run(run_id):
    return db.session.get(DecisionRun, run_id)


def get_log(log_id):
    return db.session.get(RecommendationLog, log_id)


def review_log(log, *, status, note, admin_id, now=None) -> RecommendationLog:
    """Save the review fields; snapshot fields are never touched here."""
    status = str(status or "").strip().upper()
    if status not in REVIEW_STATUSES:
        raise ServiceError("وضعیت بررسی انتخاب‌شده معتبر نیست.", field="review_status")
    cleaned_note = normalize_label(note or "")
    if len(cleaned_note) > NOTE_MAX:
        raise ServiceError(
            f"یادداشت بررسی حداکثر {NOTE_MAX} نویسه می‌تواند باشد.", field="review_note"
        )
    admin = db.session.get(Users, int(admin_id)) if admin_id is not None else None
    if admin is None:
        raise ServiceError("مدیر بررسی‌کننده معتبر نیست.", field="reviewed_by_admin_id")
    log.review_status = status
    log.review_note = cleaned_note or None
    if status == REVIEW_PENDING:
        log.reviewed_by_admin_id = None
        log.reviewed_at = None
    else:
        log.reviewed_by_admin_id = admin.id
        log.reviewed_at = now or utc_now_naive()
    db.session.commit()
    return log


# ---------------------------------------------------------------------------
# Query helpers for the pages (step 3)
# ---------------------------------------------------------------------------


def runs_for_semester(semester_id):
    return (
        db.session.query(DecisionRun)
        .filter(DecisionRun.semester_id == semester_id)
        .order_by(DecisionRun.created_at.desc(), DecisionRun.id.desc())
        .all()
    )


def latest_run(semester_id):
    return (
        db.session.query(DecisionRun)
        .filter(DecisionRun.semester_id == semester_id)
        .order_by(DecisionRun.created_at.desc(), DecisionRun.id.desc())
        .first()
    )


def run_summary(run):
    """Counts of a run plus derived pending count and level labels."""
    counts = run.counts or {}
    levels = counts.get("levels", {})
    logs = db.session.query(RecommendationLog).filter(
        RecommendationLog.run_id == run.id
    )
    pending = logs.filter(
        RecommendationLog.review_status == REVIEW_PENDING
    ).count()
    total = logs.count()
    return {
        "counts": counts,
        "levels": [
            {
                "key": level,
                "label": LEVEL_LABELS[level],
                "badge": LEVEL_BADGES[level],
                "count": levels.get(level, 0),
            }
            for level in LOG_LEVELS
        ],
        "pending": pending,
        "total": total,
        "professors_decided": counts.get("professors_decided", 0),
        "classes_decided": counts.get("classes_decided", 0),
        "skipped_no_data": counts.get("skipped_no_data", 0),
    }


def _professor_names(professor_ids):
    if not professor_ids:
        return {}
    rows = (
        db.session.query(Professors.id, Professors.first_name, Professors.last_name)
        .filter(Professors.id.in_(list(professor_ids)))
        .all()
    )
    return {row.id: f"{row.first_name} {row.last_name}" for row in rows}


def _class_labels(evaluation_ids):
    """``{evaluation_id: 'course · گروه group · professor'}`` for report labels."""
    if not evaluation_ids:
        return {}
    from app.models import ClassOfferings, Courses

    rows = (
        db.session.query(
            ClassEvaluations.id,
            Courses.name,
            ClassOfferings.class_code,
            Professors.first_name,
            Professors.last_name,
        )
        .join(ClassOfferings, ClassEvaluations.class_offering_id == ClassOfferings.id)
        .join(Courses, ClassOfferings.course_id == Courses.id)
        .join(Professors, ClassOfferings.professor_id == Professors.id)
        .filter(ClassEvaluations.id.in_(list(evaluation_ids)))
        .all()
    )
    return {
        row[0]: f"{row[1]} · گروه {row[2]} · {row[3]} {row[4]}"
        for row in rows
    }


def _subject_labels(logs):
    professors = _professor_names(
        {log.professor_id for log in logs if log.subject_type == SCOPE_PROFESSOR}
    )
    classes = _class_labels(
        {
            log.class_evaluation_id
            for log in logs
            if log.subject_type == SCOPE_CLASS
        }
    )
    labels = {}
    for log in logs:
        if log.subject_type == SCOPE_PROFESSOR:
            labels[log.id] = professors.get(log.professor_id, "—")
        else:
            labels[log.id] = classes.get(log.class_evaluation_id, "—")
    return labels


def log_subject_label(log):
    """Display name of a log's subject: professor name or «course · group · professor»."""
    return _subject_labels([log]).get(log.id, "—")


def log_rows(run, *, subject="", level="", status="", query=""):
    """Rows of one run's logs, filtered live and sorted by level then name.

    Order: CRITICAL, ATTENTION, INSUFFICIENT_DATA, NORMAL, EXCELLENT, then
    subject name. Search normalizes Persian/Arabic letters and digits and
    matches the professor or course name in the subject label.
    """
    subject = (subject or "").strip().upper()
    level = (level or "").strip().upper()
    status = (status or "").strip().upper()
    tokens = [token for token in normalize_search(query).split(" ") if token]
    logs = (
        db.session.query(RecommendationLog)
        .filter(RecommendationLog.run_id == run.id)
        .all()
    )
    labels = _subject_labels(logs)
    rows = []
    for log in logs:
        if subject in SCOPES and log.subject_type != subject:
            continue
        if level in LOG_LEVELS and log.level != level:
            continue
        if status in REVIEW_STATUSES and log.review_status != status:
            continue
        label = labels.get(log.id, "—")
        if tokens:
            haystack = normalize_search(label)
            if not all(token in haystack for token in tokens):
                continue
        rows.append(
            {
                "id": log.id,
                "subject_type": log.subject_type,
                "subject_label": label,
                "primary_recommendation": log.primary_recommendation,
                "level": log.level,
                "level_label": LEVEL_LABELS.get(log.level, log.level),
                "level_badge": LEVEL_BADGES.get(log.level, "info"),
                "review_status": log.review_status,
                "review_label": REVIEW_LABELS.get(
                    log.review_status, log.review_status
                ),
                "review_badge": REVIEW_BADGES.get(log.review_status, "info"),
            }
        )
    rows.sort(
        key=lambda row: (
            LEVEL_ORDER.get(row["level"], len(LEVEL_ORDER)),
            row["subject_label"],
            row["id"],
        )
    )
    return rows


def log_detail_context(log):
    """Everything the recommendation detail page shows, from the snapshot only."""
    scope = log.subject_type
    snapshot = log.metrics_snapshot or {}
    metrics_rows = []
    keys = list(METRIC_DEFS.get(scope, {}).keys())
    keys.extend(key for key in snapshot if key not in keys)
    for key in keys:
        if key not in snapshot:
            continue
        value = snapshot.get(key)
        metrics_rows.append(
            {
                "key": key,
                "label": metric_label(key, scope=scope),
                "value_text": "—" if value is None else format_number(value),
                "unit": metric_unit(key, scope=scope),
                "is_null": value is None,
            }
        )
    matched = []
    for entry in log.matched_rules or []:
        level = entry.get("level")
        matched.append(
            {
                **entry,
                "level_label": LEVEL_LABELS.get(level, level),
                "level_badge": LEVEL_BADGES.get(level, "info"),
            }
        )
    run = db.session.get(DecisionRun, log.run_id)
    semester = db.session.get(Semesters, run.semester_id) if run else None
    reviewer = (
        db.session.get(Users, log.reviewed_by_admin_id)
        if log.reviewed_by_admin_id
        else None
    )
    if log.subject_type == SCOPE_PROFESSOR:
        report_label = "مشاهدهٔ گزارش استاد"
    else:
        report_label = "مشاهدهٔ گزارش کلاس"
    return {
        "log": log,
        "run": run,
        "semester": semester,
        "subject_label": log_subject_label(log),
        "subject_type_label": SCOPE_LABELS.get(log.subject_type, ""),
        "metrics_rows": metrics_rows,
        "matched_rules": matched,
        "is_insufficient": log.level == LEVEL_INSUFFICIENT_DATA,
        "level_label": LEVEL_LABELS.get(log.level, log.level),
        "level_badge": LEVEL_BADGES.get(log.level, "info"),
        "review_label": REVIEW_LABELS.get(log.review_status, log.review_status),
        "review_badge": REVIEW_BADGES.get(log.review_status, "info"),
        "reviewer_name": (
            "مدیر سیستم"
            if reviewer is not None and reviewer.role == "ADMIN"
            else (reviewer.username if reviewer else None)
        ),
        "review_options": [
            (REVIEW_ACCEPTED, REVIEW_LABELS[REVIEW_ACCEPTED]),
            (REVIEW_DISMISSED, REVIEW_LABELS[REVIEW_DISMISSED]),
            (REVIEW_PENDING, REVIEW_LABELS[REVIEW_PENDING]),
        ],
        "report_label": report_label,
    }


def _latest_log(column, value):
    return (
        db.session.query(RecommendationLog)
        .join(DecisionRun, RecommendationLog.run_id == DecisionRun.id)
        .filter(column == value)
        .order_by(DecisionRun.created_at.desc(), DecisionRun.id.desc())
        .first()
    )


def _latest_card(log):
    if log is None:
        return None
    return {
        "id": log.id,
        "level": log.level,
        "level_label": LEVEL_LABELS.get(log.level, log.level),
        "level_badge": LEVEL_BADGES.get(log.level, "info"),
        "review_status": log.review_status,
        "review_label": REVIEW_LABELS.get(log.review_status, log.review_status),
        "review_badge": REVIEW_BADGES.get(log.review_status, "info"),
        "primary_recommendation": log.primary_recommendation,
        "subject_type": log.subject_type,
    }


def latest_log_for_professor(professor_id):
    return _latest_card(_latest_log(RecommendationLog.professor_id, professor_id))


def latest_log_for_class(evaluation_id):
    return _latest_card(
        _latest_log(RecommendationLog.class_evaluation_id, evaluation_id)
    )


def pending_review_count_active():
    """Pending recommendations of the latest run of the active semester."""
    semester = semester_service.active_semester()
    if semester is None:
        return None
    run = latest_run(semester.id)
    if run is None:
        return None
    return (
        db.session.query(RecommendationLog.id)
        .filter(
            RecommendationLog.run_id == run.id,
            RecommendationLog.review_status == REVIEW_PENDING,
        )
        .count()
    )


def semester_options():
    return semester_service.all_semesters()
