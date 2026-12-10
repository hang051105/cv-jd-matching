"""Document text normalization, deliberately distinct from taxonomy lookup keys."""

from unicodedata import category, normalize

from .exceptions import InvalidInputError


def canonicalize_text(raw_text: str) -> str:
    if not isinstance(raw_text, str):
        raise InvalidInputError("Text must be a Python str")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in raw_text):
        raise InvalidInputError("Text contains an unpaired Unicode surrogate")
    # Retain line boundaries, including form feeds between extracted pages.
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    for separator in ("\v", "\f", "\u0085", "\u2028", "\u2029"):
        text = text.replace(separator, "\n")
    # NFC composes Vietnamese combining marks without compatibility folding.
    text = normalize("NFC", text)
    return "".join(char for char in text if char in "\n\t" or category(char) != "Cc")


def has_removed_controls(raw_text: str) -> bool:
    kept = "\r\n\t\v\f\u0085"
    return any(category(char) == "Cc" and char not in kept for char in raw_text)
