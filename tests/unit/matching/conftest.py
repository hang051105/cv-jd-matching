import asyncio
from datetime import date

import pytest

from app.domain.candidate import CVExtractionResult, ProjectFact
from app.domain.entity import CandidateMention, EntityMention
from app.domain.evidence import Evidence
from app.domain.requirement import JDExtractionResult, RequirementAtom, RequirementClause, RequirementExpression
from app.services.taxonomy_service import TaxonomyService
from app.services.matching import MatchingEngine

VERSION = 'fixture-v1'


@pytest.fixture
def taxonomy():
    terms = {
        'TECHNICAL_SKILL': [('React', 'UI'), ('Vue.js', 'UI'), ('Angular', 'UI'), ('JavaScript', None),
            ('Java', None), ('Python', None), ('PostgreSQL', 'DB'), ('MySQL', 'DB'), ('Oracle', 'DB'),
            ('SQL', None), ('R', None), ('FastAPI', 'SERVER'), ('Node.js', 'SERVER'), ('NestJS', 'SERVER'),
            ('Power BI', 'BI'), ('Tableau', 'BI')],
        'SOFT_SKILL': [('Communication', 'SOFT'), ('Teamwork', 'SOFT')],
        'ROLE': [('BA', None), ('Accounting', None), ('Backend', 'DEV'), ('Frontend', 'DEV')],
        'INDUSTRY': [('Banking', None), ('Education', None), ('Tài chính', None)],
        'MAJOR': [('Tài chính', 'BUSINESS'), ('Kế toán', 'BUSINESS'), ('Công nghệ thông tin', 'COMPUTING')],
        'DEGREE': [(name, None) for name in ('Trung cấp', 'Cao đẳng', 'Đại học', 'Thạc sĩ', 'Tiến sĩ')],
        'CERTIFICATION': [('ISTQB', 'TEST_CERT'), ('Other QA Certificate', 'TEST_CERT'), ('IELTS', None), ('TOEIC', None)],
        'LANGUAGE': [('English', None), ('Japanese', None)],
    }
    rows = [dict(concept_id=kind + ':' + name, entity_type=kind, canonical=name,
        aliases=['Postgres'] if name == 'PostgreSQL' else [], group=group)
        for kind, entries in terms.items() for name, group in entries]

    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash='fixture')

        async def verify(self, metadata):
            return rows

    result = TaxonomyService(Repository())
    asyncio.run(result.refresh(VERSION))
    return result


def mention(name, kind='TECHNICAL_SKILL', *, identifier=None, assertion=None, offset=0, method='EXACT', concept=None):
    document = 'cv' if assertion is not None else 'jd'
    args = dict(id=identifier or name, entity_type=kind, surface=name,
        concept_id=concept if concept is not None else kind + ':' + name,
        normalization_method=method, evidence=Evidence(document_id=document, text=name, start=offset, end=offset + len(name)))
    return CandidateMention(**args, assertion=assertion) if assertion is not None else EntityMention(**args)


def cv_of(*mentions, link_used=True):
    cv = CVExtractionResult(document_id='cv', mentions=list(mentions), taxonomy_version=VERSION, extractor_version='cv-test')
    if link_used:
        for m in mentions:
            if m.assertion == 'USED':
                cv.projects.append(ProjectFact(id='project-' + m.id, skill_mention_ids=[m.id], evidence=[m.evidence]))
    return cv


def jd_of(targets, *, category='technical', qualifier='NORMAL', numeric=None, experience=None, expression=None):
    if not isinstance(targets, list):
        targets = [targets]
    atoms = [RequirementAtom(id='atom-' + str(i), category=category, mention_ids=[m.id],
        qualifier=qualifier, numeric_constraint=numeric, experience_constraint=experience, evidence=[m.evidence])
        for i, m in enumerate(targets)]
    expressions = [RequirementExpression(type='ATOM', atom_id=a.id) for a in atoms]
    tree = RequirementExpression(type=expression, children=expressions, source_text='ambiguous' if expression == 'AMBIGUOUS' else None) if expression else expressions[0]
    clauses = [RequirementClause(id='clause', requiredness='REQUIRED', expression=tree, evidence=[m.evidence for m in targets])]
    return JDExtractionResult(document_id='jd', mentions=targets, requirement_atoms=atoms, requirement_clauses=clauses,
        taxonomy_version=VERSION, extractor_version='jd-test')


@pytest.fixture
def run(taxonomy):
    def match(jd, cv, **options):
        return MatchingEngine(taxonomy, **options).match(jd, cv, reference_date=date(2026, 9, 1))
    return match


class Semantic:
    def __init__(self, answer='RELATED'):
        self.answer, self.calls = answer, []

    def compare(self, candidate, required, *, taxonomy_version):
        self.calls.append((candidate.id, required.id, taxonomy_version))
        return self.answer
