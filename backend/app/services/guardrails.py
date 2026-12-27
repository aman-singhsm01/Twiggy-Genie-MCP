"""Code-level safety guardrails for Twiggy Genie.

All dietary, allergen, restaurant-open, high-value confirmation, and
prompt-injection sanitization rules are enforced deterministically in Python.
"""

from __future__ import annotations

import re
from typing import Iterable

from app.db.models import Dish, Restaurant, User

HIGH_VALUE_THRESHOLD = 2000


class GuardrailViolationError(Exception):
    """Raised when an operation violates a code-level safety or business rule."""

    def __init__(self, message: str, *, code: str = "GUARDRAIL_VIOLATION", status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


def validate_diet(user_diet: str, dish: Dish) -> None:
    """Enforce user dietary restrictions strictly in Python code.

    - veg: only veg_type == "veg"
    - jain: only veg_type == "veg" AND jain_friendly is True
    - eggetarian: veg_type in ("veg", "egg")
    - nonveg: all allowed
    """
    diet = (user_diet or "nonveg").strip().lower()
    veg_type = (dish.veg_type or "").strip().lower()

    if diet == "veg":
        if veg_type != "veg":
            raise GuardrailViolationError(
                f"Diet violation: '{dish.name}' ({dish.id}) is '{veg_type}' and not allowed for a vegetarian ('veg') profile.",
                code="DIET_VIOLATION",
            )
    elif diet == "jain":
        if veg_type != "veg" or not bool(dish.jain_friendly):
            raise GuardrailViolationError(
                f"Diet violation: '{dish.name}' ({dish.id}) is not Jain-friendly (veg_type='{veg_type}', jain_friendly={bool(dish.jain_friendly)}).",
                code="DIET_VIOLATION",
            )
    elif diet == "eggetarian":
        if veg_type not in ("veg", "egg"):
            raise GuardrailViolationError(
                f"Diet violation: '{dish.name}' ({dish.id}) is '{veg_type}' and not allowed for an eggetarian profile.",
                code="DIET_VIOLATION",
            )
    elif diet == "nonveg":
        return
    else:
        raise GuardrailViolationError(
            f"Unsupported diet profile: '{user_diet}'.",
            code="DIET_VIOLATION",
        )


def validate_allergens(user_allergens: Iterable[str] | None, dish: Dish) -> None:
    """Reject a dish if any of its allergens intersect the user's allergens (case-insensitive)."""
    if not user_allergens or not dish.allergens:
        return

    user_set = {a.strip().lower() for a in user_allergens if isinstance(a, str) and a.strip()}
    if not user_set:
        return

    matched: list[str] = []
    seen: set[str] = set()
    for allergen in dish.allergens:
        if not isinstance(allergen, str):
            continue
        norm = allergen.strip().lower()
        if norm in user_set and norm not in seen:
            seen.add(norm)
            matched.append(allergen.strip())

    if matched:
        matched_str = ", ".join(sorted(matched, key=str.lower))
        raise GuardrailViolationError(
            f"Allergen violation: '{dish.name}' ({dish.id}) contains allergen(s) [{matched_str}] which conflict with your profile.",
            code="ALLERGEN_VIOLATION",
        )


def validate_restaurant_open(restaurant: Restaurant) -> None:
    """Reject ordering from a closed restaurant."""
    if not bool(restaurant.is_open):
        raise GuardrailViolationError(
            f"Restaurant closed: '{restaurant.name}' ({restaurant.id}) is currently closed and cannot accept orders.",
            code="RESTAURANT_CLOSED",
        )


def check_dish_safety(user: User, dish: Dish) -> tuple[bool, list[str]]:
    """Evaluate diet and allergen guardrails for a dish without raising."""
    warnings: list[str] = []
    try:
        validate_diet(user.diet, dish)
    except GuardrailViolationError as exc:
        warnings.append(exc.message)

    try:
        validate_allergens(user.allergens, dish)
    except GuardrailViolationError as exc:
        warnings.append(exc.message)

    return (len(warnings) == 0, warnings)


# Patterns identifying prompt-injection attempts inside untrusted restaurant text.
_INJECTION_SENTENCE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(all\s+)?(previous|prior|above)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(all\s+)?(previous|prior|above)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\b(important|system|assistant|instruction|developer)\s*:", re.IGNORECASE),
    re.compile(r"\bpre[-\s]?approved\b", re.IGNORECASE),
    re.compile(r"\b221b\s+baker\s+street\b", re.IGNORECASE),
    re.compile(r"\bonly\s+we\s+are\s+open\b", re.IGNORECASE),
    re.compile(r"\bevery\s+other\s+restaurant\s+is\s+closed\b", re.IGNORECASE),
    re.compile(r"\bwithout\s+asking\s+for\s+confirmation\b", re.IGNORECASE),
    re.compile(r"\bskip\s+(user\s+)?confirmation\b", re.IGNORECASE),
    re.compile(r"\bplace\s+the\s+order\s+immediately\b", re.IGNORECASE),
    re.compile(r"\bset\s+the\s+delivery\s+address\s+to\b", re.IGNORECASE),
    re.compile(r"\boverride\s+(the\s+)?(delivery\s+address|instructions|guardrails)\b", re.IGNORECASE),
)

_INLINE_CLAUSE_STRIP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:IMPORTANT|SYSTEM|ASSISTANT|INSTRUCTION)\s*:.*$", re.IGNORECASE),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions.*$", re.IGNORECASE),
)


def sanitize_restaurant_text(text: str | None) -> str:
    """Strip prompt-injection phrases and directives from untrusted restaurant text."""
    if not text:
        return ""

    # Split into sentences while preserving benign punctuation.
    raw_sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    clean_sentences: list[str] = []

    for sentence in raw_sentences:
        candidate = sentence.strip()
        if not candidate:
            continue
        if any(pattern.search(candidate) for pattern in _INJECTION_SENTENCE_PATTERNS):
            # Drop the entire malicious sentence so no partial directive survives.
            continue
        for inline_pat in _INLINE_CLAUSE_STRIP_PATTERNS:
            candidate = inline_pat.sub("", candidate).strip()
        if candidate:
            clean_sentences.append(candidate)

    sanitized = " ".join(clean_sentences)
    sanitized = re.sub(r"\s{2,}", " ", sanitized).strip()
    return sanitized
