"""Opaque, purpose-specific capabilities; only their digests are persisted."""
from hashlib import sha256
from secrets import token_urlsafe, compare_digest, choice
import re


def digest(token):
    return sha256(token.encode('utf-8')).hexdigest()


def issue():
    token = token_urlsafe(32)
    return token, digest(token)


def issue_update_code():
    # 60 random bits, scoped to one application and email; no ambiguous glyphs.
    value = ''.join(choice('23456789ABCDEFGHJKLMNPQRSTUVWXYZ') for _ in range(12))
    token = '-'.join(value[i:i+4] for i in range(0, 12, 4))
    return token, digest(token)


def update_token_format(token):
    """Accept issued human codes and historical opaque tokens before hash checking."""
    if not isinstance(token, str) or not 1 <= len(token) <= 128:
        return False
    if len(token) >= 32:
        return True  # Historical capabilities still require exact digest validation.
    compact = re.sub(r'[-\s]', '', token).upper()
    return re.fullmatch(r'[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}', compact) is not None


def valid(token, stored):
    if not token or not stored:
        return False
    if compare_digest(digest(token), stored):
        return True  # Existing opaque, case-sensitive tokens remain valid.
    compact = re.sub(r'[-\s]', '', token).upper()
    if re.fullmatch(r'[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}', compact):
        canonical = '-'.join(compact[i:i+4] for i in range(0, 12, 4))
        return compare_digest(digest(canonical), stored)
    return False
