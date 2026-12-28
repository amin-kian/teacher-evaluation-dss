import re
import unicodedata

from sqlalchemy import or_


ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
DIGIT_TRANSLATION = str.maketrans(ARABIC_DIGITS + PERSIAN_DIGITS, "0123456789" * 2)


def normalize_text(value, *, codes_to_english=True):
    value = unicodedata.normalize("NFC", "" if value is None else str(value))
    value = value.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک")
    if codes_to_english:
        value = value.translate(DIGIT_TRANSLATION)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def normalize_search(value):
    value = normalize_text(value).replace("\u200c", "").casefold()
    return value.translate(DIGIT_TRANSLATION)


def normalize_name(value):
    return normalize_text(value).replace("\u200c", "\u200c")


def normalize_label(value):
    """Normalize display names/titles while preserving the original digits."""
    return normalize_text(value, codes_to_english=False)


def search_tokens(value):
    normalized = normalize_search(value)
    return [token for token in normalized.split(" ") if token]


def build_search_filters(query, *columns):
    """Return SQLAlchemy clauses requiring every query token to match a column."""
    filters = []
    if not columns:
        return filters
    for token in search_tokens(query):
        filters.append(or_(*[column.contains(token, autoescape=True) for column in columns]))
    return filters


def make_search_key(*parts):
    return normalize_search(" ".join(str(part or "") for part in parts))