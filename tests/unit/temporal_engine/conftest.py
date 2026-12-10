import asyncio
from datetime import date

import pytest

from app.domain.candidate import CVExtractionResult, EmploymentFact
from app.domain.common import DateValue
from app.domain.entity import CandidateMention, EntityMention
from app.domain.evidence import Evidence
from app.domain.requirement import ExperienceConstraint, NumericConstraint
from app.domain.scoring import ScoringConfig
from app.services.taxonomy_service import TaxonomyService
from app.services.temporal_engine import TemporalEngine


def value(raw):
    if raw is None:
        return None
    if raw == 'Present':
        return DateValue(raw=raw, precision='UNKNOWN', is_present=True)
    if raw == '?':
        return DateValue(raw=raw, precision='UNKNOWN')
    parts = list(map(int, raw.split('-')))
    return DateValue(raw=raw, year=parts[0], month=parts[1] if len(parts) > 1 else None,
        day=parts[2] if len(parts) > 2 else None, precision={1: 'YEAR', 2: 'MONTH', 3: 'DAY'}[len(parts)])


@pytest.fixture
def taxonomy():
    rows = [dict(concept_id=cid, entity_type=kind, canonical=cid, aliases=aliases, group=group)
        for cid, kind, group, aliases in [
            ('BA', 'ROLE', None, ['Business Analyst']), ('Accounting', 'ROLE', None, []),
            ('Backend', 'ROLE', 'DEV', []), ('Frontend', 'ROLE', 'DEV', []),
            ('QA', 'ROLE', None, []), ('Banking', 'INDUSTRY', 'SECTORS', []),
            ('Education', 'INDUSTRY', 'SECTORS', []),
        ]]

    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash='synthetic')

        async def verify(self, metadata):
            return rows

    service = TaxonomyService(Repository())
    asyncio.run(service.refresh('test-version'))
    return service


def make_cv(*specs):
    facts, mentions = [], []
    for index, spec in enumerate(specs):
        identifier = spec.get('id', f'job-{index}')
        start = index * 100
        text = spec.get('role', 'BA') + ' ' + spec.get('industry', 'Education')
        ev = Evidence(document_id='cv', text=text, start=start, end=start + len(text), source_parent_id=identifier)
        role = CandidateMention(id=identifier + '-role', entity_type='ROLE', surface=spec.get('role', 'BA'),
            concept_id=spec.get('role', 'BA'), normalization_method=spec.get('method', 'EXACT'), assertion='UNKNOWN', evidence=ev)
        industry = CandidateMention(id=identifier + '-industry', entity_type='INDUSTRY', surface=spec.get('industry', 'Education'),
            concept_id=spec.get('industry', 'Education'), normalization_method='EXACT', assertion='UNKNOWN', evidence=ev)
        mentions.extend([role, industry])
        facts.append(EmploymentFact(id=identifier, role_mention_id=role.id, industry_mention_id=industry.id,
            employment_type=spec.get('type', 'FULL_TIME'), start_date=value(spec.get('start', '2022-01')),
            end_date=value(spec.get('end', '2024-01')), evidence=[ev]))
    return CVExtractionResult(document_id='cv', mentions=mentions, employments=facts,
        taxonomy_version='test-version', extractor_version='synthetic-fixture')


def requirement(role='BA', industry=None, comparator='GTE'):
    mentions = []
    for kind, term in (('ROLE', role), ('INDUSTRY', industry)):
        if term is not None:
            mentions.append(EntityMention(id='jd-' + kind, entity_type=kind, surface=term,
                concept_id=term, normalization_method='EXACT', evidence=Evidence(document_id='jd', text=term, start=0, end=len(term))))
    return ExperienceConstraint(duration=NumericConstraint(comparator=comparator, value=2, unit='years',
        upper_value=3 if comparator == 'BETWEEN' else None),
        role_mention_id='jd-ROLE' if role is not None else None,
        industry_mention_id='jd-INDUSTRY' if industry is not None else None), mentions


@pytest.fixture
def calculate(taxonomy):
    def run(cv, *, role='BA', industry=None, comparator='GTE', semantic=None, config=None,
            reference=date(2026, 9, 1), eligibility=None):
        constraint, mentions = requirement(role, industry, comparator)
        return TemporalEngine(taxonomy, semantic=semantic).calculate(cv, constraint, jd_mentions=mentions,
            jd_taxonomy_version='test-version', scoring_config=config or ScoringConfig(), reference_date=reference,
            industry_eligibility=eligibility)
    return run
