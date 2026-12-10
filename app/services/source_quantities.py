"""Shared source quantity grammar; no extraction or scoring policy."""
import re

NUMBER = r'\d+(?:[.,]\d+)?'
PREFIX = r'(?:>=|<=|≥|≤|>|<|=|từ|ít nhất|tối thiểu|at least|at minimum\s*,?|minimum(?: of)?|more than|over|trên|hơn|less than|under|dưới|at most|tối đa|không quá|chính xác|exactly)?'
NUMERIC = rf'(?P<prefix>{PREFIX})\s*(?P<value>{NUMBER})(?:\s*(?:[-–—]|đến|to)\s*(?P<upper>{NUMBER}))?'
WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
         'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'a': 1, 'an': 1}
DURATION_NUMBER = rf'(?:{NUMBER}|one|two|three|four|five|six|seven|eight|nine|ten|an?)'
DURATION = re.compile(rf'(?<!\w)(?=\S)(?P<prefix>{PREFIX})[^\S\r\n]*(?P<value>{DURATION_NUMBER})(?:[^\S\r\n]*(?:[-–—]|đến|to)[^\S\r\n]*(?P<upper>{DURATION_NUMBER}))?[^\S\r\n]*(?P<plus>\+)?[^\S\r\n]*(?P<bound_suffix>or more|or less|or fewer|and above)?[^\S\r\n]*[-–]?[^\S\r\n]*(?:(?P<quantity_modifier>additional|subsequent)[^\S\r\n]+)?(?P<unit>năm|years?|yrs?|tháng|months?|mos?)(?!\w)(?:[’\']s?)?', re.I)


def duration_unit(unit):
    """Canonical unit identity, independent of Vietnamese/English spelling."""
    return "years" if unit.casefold() in {"năm", "year", "years", "yr", "yrs"} else "months"
