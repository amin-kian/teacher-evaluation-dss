import re

from app.utils.search import normalize_label, normalize_name, normalize_text


CODE_RE = re.compile(r"^[0-9]{3,20}$")
PASSWORD_RE = re.compile(r"^[A-Za-z0-9!@#$%^&*_\-.?]{6,64}$")
NAME_RE = re.compile(
    r"^[A-Za-z\u0621-\u063a\u0641-\u064a\u067e\u0686\u0698\u06a9\u06af\u06be\u06c0\u06c1\u06cc\u06d2 ]+(?:‌[A-Za-z\u0621-\u063a\u0641-\u064a\u067e\u0686\u0698\u06a9\u06af\u06be\u06c0\u06c1\u06cc\u06d2 ]+)*$"
)
ACADEMIC_CODE_RE = re.compile(r"^[A-Z0-9-]{2,20}$")
CLASS_CODE_RE = re.compile(r"^[A-Z0-9]{1,10}$")
CODE_ERROR = "کد فقط باید شامل اعداد انگلیسی (3 تا 20 رقم) باشد."
PASSWORD_ERROR = "گذرواژه باید 6 تا 64 نویسه و فقط شامل حروف و اعداد انگلیسی و علائم ! @ # $ % ^ & * _ - . ? باشد."
NAME_ERROR = "نام فقط می‌تواند شامل حروف فارسی یا انگلیسی، فاصله و نیم‌فاصله باشد و نباید عدد داشته باشد."
ACADEMIC_CODE_ERROR = "کد فقط باید شامل حروف انگلیسی، اعداد انگلیسی و خط تیره (2 تا 20 نویسه) باشد."
CLASS_CODE_ERROR = "کد گروه فقط باید شامل حروف و اعداد انگلیسی (حداکثر 10 نویسه) باشد."


def validate_code(value):
    value = value or ""
    if not CODE_RE.fullmatch(value):
        raise ValueError(CODE_ERROR)
    return value


def validate_password(value):
    if not PASSWORD_RE.fullmatch(value or ""):
        raise ValueError(PASSWORD_ERROR)
    return value


def validate_name(value):
    value = normalize_name(value)
    if (
        not value
        or not NAME_RE.fullmatch(value)
        or not any(character.isalpha() for character in value)
    ):
        raise ValueError(NAME_ERROR)
    return value


def validate_academic_code(value):
    value = normalize_text(value).upper()
    if not ACADEMIC_CODE_RE.fullmatch(value):
        raise ValueError(ACADEMIC_CODE_ERROR)
    return value


def validate_class_code(value):
    value = normalize_text(value).upper()
    if not CLASS_CODE_RE.fullmatch(value):
        raise ValueError(CLASS_CODE_ERROR)
    return value


def validate_label(value, *, max_length=200, error=None):
    value = normalize_label(value)
    if not value or len(value) > max_length:
        raise ValueError(error or f"این مقدار باید بین 1 تا {max_length} نویسه باشد.")
    return value