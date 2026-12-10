# ROLE_TITLE_LITERAL_V1: clean titles outside the taxonomy compare by their own words.
from decimal import Decimal

import pytest

from app.domain.entity import CandidateMention, EntityMention
from app.domain.evidence import Evidence
from app.domain.scoring import ScoringConfig
from app.services.role_titles import match, title_key
from app.services.temporal_engine.role_relevance import RoleResolver


@pytest.mark.parametrize('surface,key', [
    ('Magento Developer', ('magento', 'developer')),
    ('Senior Infrastructure Architect', ('infrastructure', 'architect')),
    ('Sr Web Developer', ('web', 'developer')),
    ('SAP PP - Senior Consultant', ('sap', 'pp', 'consultant')),
    ('ReactJS developer', ('reactjs', 'developer')),
    ('Full Stack .Net Developers', ('full', 'stack', '.net', 'developer')),
    ('Architect', None), ('engineers', None), ('plant scientists', None),
    ('Experienced developer', None), ('Kỹ sư phần mềm', None),
])
def test_title_key(surface, key):
    assert title_key(surface) == key


def jd_role(surface, concept=None, reasons=('ROLE_TITLE_LITERAL',)):
    return EntityMention(id='jd-role', entity_type='ROLE', surface=surface, concept_id=concept,
        normalization_method='EXACT' if concept else 'UNRESOLVED', detection_reasons=list(reasons) if not concept else [],
        evidence=Evidence(document_id='jd', text=surface, start=0, end=len(surface)))


def cv_role(surface, concept=None, assertion='UNKNOWN'):
    return CandidateMention(id='cv-role', entity_type='ROLE', surface=surface, concept_id=concept,
        normalization_method='EXACT' if concept else 'UNRESOLVED', assertion=assertion,
        evidence=Evidence(document_id='cv', text=surface, start=0, end=len(surface)))


@pytest.mark.parametrize('candidate,required,expected', [
    ('Cloud Security Architect', 'Cloud Security Architect', 'EXACT'),
    ('cloud security architect (Senior)', 'Sr Cloud Security Architect', 'EXACT'),
    ('Cloud Security Architect', 'Security Architect', 'NARROWER'),
    ('Security Architect', 'Cloud Security Architect', None),
    ('Java Developer', 'Magento Developer', None),
])
def test_literal_match(candidate, required, expected):
    assert match(cv_role(candidate), jd_role(required)) == expected


def test_resolver_literal_title(taxonomy):
    weights = ScoringConfig().role_weights
    resolver = RoleResolver(taxonomy)
    same = resolver.resolve(cv_role('Senior Cloud Security Architect'), jd_role('Cloud Security Architect'), weights)
    assert same.factor == Decimal(str(weights.exact)) and same.reason == 'SAME_ROLE_TITLE_LITERAL'
    other = resolver.resolve(cv_role('Django UI Developer'), jd_role('Cloud Security Architect'), weights)
    assert other.factor == 0 and other.reason == 'DIFFERENT_ROLE_TITLE_LITERAL'
    # Without the policy marker an unresolved role stays unresolved.
    plain = resolver.resolve(cv_role('Cloud Security Architect'), jd_role('Cloud Security Architect', reasons=()), weights)
    assert plain.factor is None


def test_resolver_unresolved_candidate_narrows_approved_role(taxonomy):
    weights = ScoringConfig().role_weights
    resolver = RoleResolver(taxonomy)
    narrower = resolver.resolve(cv_role('Agile Business Analyst'), jd_role('Business Analyst', concept='BA'), weights)
    # User decision 20/11/2026: a narrower held title earns the narrower tier (0.7).
    assert narrower.factor == Decimal(str(weights.narrower)) and narrower.reason == 'NARROWER_ROLE_TITLE_LITERAL'
    unrelated = resolver.resolve(cv_role('Agile Coach Lead'), jd_role('Business Analyst', concept='BA'), weights)
    assert unrelated.factor is None
    aspirational = resolver.resolve(cv_role('Agile Business Analyst', assertion='ASPIRATIONAL'),
                                    jd_role('Business Analyst', concept='BA'), weights)
    assert aspirational.factor is None


def test_untitled_employment_cannot_prove_literal_title(taxonomy):
    weights = ScoringConfig().role_weights
    result = RoleResolver(taxonomy).resolve(None, jd_role('Cloud Security Architect'), weights)
    assert result.factor == 0 and result.reason == 'NO_HELD_TITLE_FOR_LITERAL_ROLE'


def test_title_with_qualifier_holds_plain_title():
    assert match(cv_role('Front End Developer with Java Backend'), jd_role('Front End Developer')) == 'EXACT'


def test_recruiter_selected_required_role_is_an_approved_identity(taxonomy):
    # 20/11/2026 JD072: 'Data Engineering' selected by the recruiter as the concept
    # the CV title also resolves to; the duration must count, not stay unresolved.
    weights = ScoringConfig().role_weights
    required = EntityMention(id='jd-role', entity_type='ROLE', surface='Backend engineering', concept_id='Backend',
        normalization_method='RECRUITER_SELECTED', evidence=Evidence(document_id='jd', text='Backend engineering', start=0, end=19))
    result = RoleResolver(taxonomy).resolve(cv_role('Backend', 'Backend'), required, weights)
    assert result.factor == Decimal(str(weights.exact)) and result.reason == 'SAME_APPROVED_CONCEPT'
