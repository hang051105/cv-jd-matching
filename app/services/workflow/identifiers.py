"""Human-readable display codes; database relationships still use internal IDs."""
import re
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone


def readable_code(prefix, title, *, now=None):
    text = unicodedata.normalize('NFKD', title.replace('đ', 'd').replace('Đ', 'D'))
    text = text.encode('ascii', 'ignore').decode().lower()
    slug = re.sub(r'[^a-z0-9]+', '-', text).strip('-')[:32].rstrip('-') or 'vi-tri'
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=7)))
    return f'{prefix}-{slug}-{moment:%Y%m%d-%H%M%S}-{secrets.randbelow(1000000):06d}'
