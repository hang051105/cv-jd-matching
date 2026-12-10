"""Conservative aliases derived from explicit, validated taxonomy labels."""
import re
import unicodedata

ACRONYM_POLICY_VERSION = 'PARENTHETICAL_INITIALS_V1'


def folded(value):
    value = value.replace('Đ', 'D').replace('đ', 'd')
    return ''.join(c for c in unicodedata.normalize('NFD', value)
                   if not unicodedata.combining(c)).casefold()


def initials_match(surface, expanded):
    core = surface[:-1] if surface.endswith('s') and surface[:-1].isupper() else surface
    if not core.isupper() or not re.fullmatch(r'[A-ZĐÀ-Ỹ]{2,8}', core):
        return False
    initials = ''.join(w[0] for w in re.findall(r'[^\W\d_]+', expanded, flags=re.UNICODE))
    return folded(core) == folded(initials)


def parenthetical_acronym(label):
    match = re.fullmatch(r'\s*(?P<expanded>[^()]+?)\s*\((?P<short>[^()]+)\)\s*', label)
    if match and initials_match(match['short'], match['expanded']):
        return match['short']
    return None
