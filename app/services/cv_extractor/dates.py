"""Read literal date components only. No clock, duration or interval arithmetic."""
import re
from calendar import month_abbr, month_name

from app.domain.common import DateValue, DatePrecision

MONTHS = {name.casefold(): i for i in range(1, 13) for name in (month_abbr[i], month_name[i])}
PRESENT = r'Present|Current|Now|Hiện tại|Nay'
TOKEN = rf'(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/(?:T\s*|Tháng\s*)?\d{{1,2}}[/.]\d{{4}}|\d{{4}}[-/]\d{{1,2}}|(?:T\s*|Tháng\s*)?\d{{1,2}}[/.]\d{{4}}|(?:{"|".join(MONTHS)})\s+\d{{4}}|\d{{4}}|{PRESENT})'
RANGE = re.compile(rf'(?<!\w)(?P<start>{TOKEN})\s*(?:–|—|-|to|đến)\s*(?P<end>{TOKEN})(?!\w)', re.I)


def parse_date(raw: str) -> DateValue:
    value = raw.strip()
    unknown = DateValue(raw=raw, precision=DatePrecision.UNKNOWN)
    if re.fullmatch(PRESENT, value, re.I):
        return unknown.model_copy(update={'is_present': True})
    try:
        if re.fullmatch(r'\d{4}', value):
            return DateValue(raw=raw, year=int(value), precision=DatePrecision.YEAR)
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            y, m, d = map(int, value.split('-'))
            return DateValue(raw=raw, year=y, month=m, day=d, precision=DatePrecision.DAY)
        if re.fullmatch(r'\d{1,2}/\d{1,2}/\d{4}', value):
            a, b, y = map(int, value.split('/'))
            # Ambiguous locale is not resolved by guessing DD/MM vs MM/DD.
            if a > 12 or a == b:
                return DateValue(raw=raw, year=y, month=b, day=a, precision=DatePrecision.DAY)
            if b > 12:
                return DateValue(raw=raw, year=y, month=a, day=b, precision=DatePrecision.DAY)
            return unknown
        if re.fullmatch(r'\d{4}[-/]\d{1,2}', value):
            y, m = map(int, re.split('[-/]', value))
            if 1 <= m <= 12:
                return DateValue(raw=raw, year=y, month=m, precision=DatePrecision.MONTH)
        if re.fullmatch(r'(?:T\s*|Tháng\s*)?\d{1,2}[/.]\d{4}', value, re.I):
            month_value = re.sub(r'(?i)^(?:Tháng|T)\s*', '', value)
            m, y = map(int, re.split(r'[/.]', month_value))
            if 1 <= m <= 12:
                return DateValue(raw=raw, year=y, month=m, precision=DatePrecision.MONTH)
        named = re.fullmatch(r'([A-Za-z]+)\s+(\d{4})', value)
        if named and named[1].casefold() in MONTHS:
            return DateValue(raw=raw, year=int(named[2]), month=MONTHS[named[1].casefold()], precision=DatePrecision.MONTH)
    except ValueError:
        pass
    return unknown


def item_dates(text: str) -> tuple[DateValue | None, DateValue | None, bool]:
    matches = list(RANGE.finditer(text))
    # Retain uncertainty for date-shaped but unsupported ranges (e.g. quarters).
    # This detects source structure, never fabricates literal date components.
    remainder = RANGE.sub('', text)
    unsupported = bool(re.search(r'(?im)^\s*[^\n]{0,20}\b(?:19|20)\d{2}\s*(?:–|—|\bto\b|\bđến\b)\s*\S', remainder))
    if unsupported:
        return None, None, True
    if len(matches) != 1:
        return None, None, len(matches) > 1
    start, end = parse_date(matches[0]['start']), parse_date(matches[0]['end'])
    uncertain = start.precision == DatePrecision.UNKNOWN or (end.precision == DatePrecision.UNKNOWN and not end.is_present)
    return start, end, uncertain
