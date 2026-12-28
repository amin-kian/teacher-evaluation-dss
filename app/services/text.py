"""Backward-compatible imports for the shared text/search utilities."""

from app.utils.search import (  # noqa: F401
    ARABIC_DIGITS,
    DIGIT_TRANSLATION,
    PERSIAN_DIGITS,
    normalize_label,
    normalize_name,
    normalize_search,
    normalize_text,
    search_tokens,
)
