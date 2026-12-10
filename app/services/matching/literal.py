"""SOURCE_SURFACE_LITERAL_V1: the same term written in a different surface form.

Only spelling and form are folded (whitespace, case, final plural, British
-ise/-isation/-ising and -lling, a parenthesized acronym). No synonym or
taxonomy relation is invented; different words never match.
"""
import re

from app.services.taxonomy_normalization import normalize_taxonomy_text

POLICY = 'SOURCE_SURFACE_LITERAL_V1'


def _word(word):
    word = re.sub(r'isation$', 'ization', word)
    word = re.sub(r'is(e|es|ed|ing)$', r'iz\1', word) if len(word) > 5 else word
    word = re.sub(r'lling$', 'ling', word)
    word = re.sub(r'lled$', 'led', word)
    return word


def _key(text):
    words = normalize_taxonomy_text(text).replace('-', ' ').split()
    if not words:
        return ''
    words = [_word(w) for w in words]
    last = words[-1]
    if len(last) > 3 and last.endswith('s') and not last.endswith('ss'):
        words[-1] = last[:-1]
    return ' '.join(words)


def literal_keys(surface):
    """Keys for a surface and, for 'Name (ABC)', for the name and the acronym."""
    text = ' '.join(surface.split())
    keys = {_key(text)}
    match = re.fullmatch(r'(?P<name>[^()]+?)\s*\((?P<short>[^()]+)\)', text)
    if match:
        keys |= {_key(match['name']), _key(match['short'])}
    return {key for key in keys if key}


def same_term(left, right):
    return bool(literal_keys(left) & literal_keys(right))
