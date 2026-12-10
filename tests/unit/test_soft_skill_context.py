"""20/11/2026 Multiview: soft-skill words about a company/thing, and group-only soft matches."""
from datetime import date

import pytest

from app.services.skill_candidate_policy import soft_skill_describes_person


@pytest.mark.parametrize('text,word', [
    ('Enjoy a robust creative culture', 'creative'),
    ('regular training sessions, creative hackathons', 'creative'),
    ('during your studies, or on passion projects', 'passion'),
    ("A dynamic team that's passionate about data", 'passionate'),
    ('join our energetic team of 10 professionals', 'energetic'),
])
def test_company_or_thing_descriptions_are_not_traits(text, word):
    start = text.index(word)
    assert not soft_skill_describes_person(text, start, start + len(word))


@pytest.mark.parametrize('text,word', [
    ('A creative thinker with a strong background in statistics', 'creative'),
    ('A proactive approach to troubleshooting', 'proactive'),
    ('Passionate about clean code', 'Passionate'),
    ('Năng động, có trách nhiệm', 'Năng động'),
])
def test_applicant_traits_are_kept(text, word):
    start = text.index(word)
    assert soft_skill_describes_person(text, start, start + len(word))


def test_soft_skills_in_the_same_group_do_not_satisfy_each_other():
    from app.services.matching.concepts import ConceptMatcher
    from app.domain.entity import EntityMention

    class Taxonomy:
        version = 't'
        by_id = {
            'a': dict(concept_id='a', entity_type='SOFT_SKILL', canonical='Enthusiasm', aliases=[], group='ATTITUDE', relations=[]),
            'b': dict(concept_id='b', entity_type='SOFT_SKILL', canonical='Work under pressure', aliases=[], group='ATTITUDE', relations=[]),
            'c': dict(concept_id='c', entity_type='TECHNICAL_SKILL', canonical='Flask', aliases=[], group='BACKEND', relations=[]),
            'd': dict(concept_id='d', entity_type='TECHNICAL_SKILL', canonical='Django', aliases=[], group='BACKEND', relations=[]),
        }

    def mention(cid, kind, surface):
        return EntityMention.model_validate(dict(
            id='m' + cid, entity_type=kind, surface=surface, concept_id=cid, normalization_method='EXACT',
            evidence=dict(document_id='d', text=surface, start=0, end=len(surface))))

    matcher = ConceptMatcher(Taxonomy())
    assert matcher.grouped(mention('b', 'SOFT_SKILL', 'Work under pressure'), mention('a', 'SOFT_SKILL', 'Enthusiasm')) is None
    link = matcher.grouped(mention('d', 'TECHNICAL_SKILL', 'Django'), mention('c', 'TECHNICAL_SKILL', 'Flask'))
    assert link is not None and link.relation_type == 'SAME_GROUP'


@pytest.mark.parametrize('text,word,expected', [
    ('Experience working in global or multicultural collaboration environments.', 'collaboration', True),
    ('comfortable in team leadership environments', 'team leadership', True),
    ('leverage my analytical background in a creative environment', 'creative', False),
    ('guiding creative teams to deliver campaigns', 'creative', False),
    ('A chance to work in a creative atmosphere', 'creative', False),
])
def test_setting_is_a_trait_only_when_the_applicant_is_placed_in_it(text, word, expected):
    start = text.index(word)
    assert soft_skill_describes_person(text, start, start + len(word)) is expected
