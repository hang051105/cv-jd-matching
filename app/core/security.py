"""Password hashing and explicitly constrained signed tokens; no stored plaintext."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f'scrypt-v1${salt}${digest}'


def verify_password(password: str, encoded: str) -> bool:
    try:
        method, salt, digest = encoded.split('$')
        if method != 'scrypt-v1' or len(salt) != 32 or len(digest) != 128:
            return False
        actual = hashlib.scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        return hmac.compare_digest(actual, digest)
    except (ValueError, TypeError):
        return False


def issue_token(user_id, secret, minutes, token_version=0):
    import jwt
    now = datetime.now(timezone.utc)
    return jwt.encode({'sub': str(user_id), 'token_version': token_version, 'iat': now, 'exp': now + timedelta(minutes=minutes),
        'iss': 'cv-jd-matching', 'aud': 'cv-jd-api'}, secret, algorithm='HS256')


def token_subject(token, secret):
    return token_payload(token, secret)['sub']


def token_payload(token, secret):
    import jwt
    payload = jwt.decode(token, secret, algorithms=['HS256'], issuer='cv-jd-matching', audience='cv-jd-api',
        options={'require': ['sub', 'iat', 'exp', 'iss', 'aud']})
    version = payload.get('token_version', 0)
    if type(version) is not int or version < 0:
        raise jwt.InvalidTokenError('Invalid token version')
    return payload
