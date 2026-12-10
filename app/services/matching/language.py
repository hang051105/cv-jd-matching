"""Read-only versioned conversion adapter. Values are supplied, never seeded."""
import copy
import json
from pathlib import Path
from decimal import Decimal

from .policy import numeric_satisfies

CEFR = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')


class LanguageTable:
    def __init__(self, table):
        # Accept a plain mapping or an existing persistence-model instance.
        data = table.model_dump(mode='json') if hasattr(table, 'model_dump') else dict(table)
        if data.get('status') != 'PUBLISHED' or not data.get('version') or not data.get('source'):
            raise ValueError('Language conversion requires a sourced PUBLISHED version')
        self.data = copy.deepcopy(data)
        self.version = data['version']
        self.reference_mappings = None
        if self.version == '1.0.0':
            # Classify v1's approved intentional gaps without filling missing DB rows.
            reference = Path(__file__).resolve().parents[3] / 'data/reference/language_conversion_v1.json'
            self.reference_mappings = json.loads(reference.read_text(encoding='utf-8'))['mappings']
        for row in self.data['mappings']:
            if not row['test_name'].strip() or row['cefr_level'] not in CEFR:
                raise ValueError('Invalid language conversion mapping')
            low, high = Decimal(str(row['min_score'])), Decimal(str(row['max_score']))
            if not low.is_finite() or not high.is_finite() or low > high:
                raise ValueError('Invalid language conversion range')

    def table_name(self, test):
        # LANGUAGE_TEST_NAME_SCALE_V1 (user approval 17/11/2026): a generic taxonomy test
        # name ('IELTS', 'TOEIC') means the one table scale it owns ('IELTS_OVERALL',
        # 'TOEIC_LISTENING_READING_TOTAL'). No owner, or several, keeps the name as given.
        name = test.casefold().strip()
        names = {row['test_name'].casefold().strip() for row in self.data['mappings']}
        if name in names:
            return test
        owners = sorted(n for n in names if n.split('_')[0] == name)
        return owners[0].upper() if len(owners) == 1 else test

    @staticmethod
    def _levels(test, score, mappings):
        value, levels = Decimal(str(score)), set()
        for row in mappings:
            if row['test_name'].casefold().strip() != test.casefold().strip():
                continue
            low, high = Decimal(str(row['min_score'])), Decimal(str(row['max_score']))
            if (value > low or value == low and row.get('min_inclusive', True)) and (value < high or value == high and row.get('max_inclusive', True)):
                levels.add(row['cefr_level'])
        return levels

    def convert(self, test, score):
        levels = self._levels(test, score, self.data['mappings'])
        # Conflicting/absent mappings never silently select one.
        return next(iter(levels)) if len(levels) == 1 else None

    def _failure_reason(self, test, score):
        name = test.casefold().strip()
        supported = {row['test_name'].casefold().strip() for row in self.data['mappings']}
        supported.update(item.casefold().strip() for item in self.data.get('provenance', {}).get('scope', []))
        if self.reference_mappings is not None:
            supported.update(row['test_name'].casefold().strip() for row in self.reference_mappings)
        if name not in supported:
            return 'LANGUAGE_CONVERSION_UNSUPPORTED_TEST'
        if len(self._levels(test, score, self.data['mappings'])) > 1:
            return 'LANGUAGE_CONVERSION_MAPPING_CONFLICT'
        if self.reference_mappings is not None and not self._levels(test, score, self.reference_mappings):
            return 'LANGUAGE_CONVERSION_SCORE_OUT_OF_SCOPE'
        return 'LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE'

    def compare(self, candidate_test, candidate_score, required_test, constraint):
        candidate_test, required_test = self.table_name(candidate_test), self.table_name(required_test)
        candidate = self.convert(candidate_test, candidate_score)
        required = self.convert(required_test, constraint.value)
        detail = dict(source_test=candidate_test, source_score=candidate_score,
            candidate_cefr=candidate, required_test=required_test, required_score=constraint.value,
            required_cefr=required, comparator=constraint.comparator.value, conversion_version=self.version)
        if candidate is None or required is None:
            detail['conversion_failure'] = self._failure_reason(candidate_test, candidate_score) if candidate is None else self._failure_reason(required_test, constraint.value)
            return 'UNKNOWN', detail
        target = constraint.model_copy(update={'value': float(CEFR.index(required)), 'unit': 'CEFR'})
        if constraint.comparator == 'BETWEEN':
            upper = self.convert(required_test, constraint.upper_value)
            if upper is None:
                detail['conversion_failure'] = self._failure_reason(required_test, constraint.upper_value)
                return 'UNKNOWN', detail
            target.upper_value = float(CEFR.index(upper))
        return ('SATISFIED' if numeric_satisfies(CEFR.index(candidate), target) else 'MISSING'), detail
