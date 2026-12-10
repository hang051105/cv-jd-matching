"""A known role choice is one duration scope, not unbound extra mentions."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor


@pytest.fixture(scope='module')
def extract():
    e=JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json'))))
    return lambda t:e.extract(text_document(t),document_id='choice',input_context='REQUIREMENTS')


def test_closed_role_choice_owns_one_quantity_group(extract):
    r=extract('5 năm kinh nghiệm trong lĩnh vực phát triển phần mềm, trong đó 2 năm kinh nghiệm ở vai trò Lead/Tech Lead.')
    review=next(x for x in r.review_items if x.message.startswith('SKILL_DURATION_BOUND:'))
    assert not review.mandatory
    proof=review.details['binding_proof']
    assert proof['policy']=='WITHIN_INDEPENDENT_THRESHOLDS_V1'
    assert proof['cv_evidence_verified'] is False
    group=next(g for g in proof['bindings'] if g['entity_type']=='ROLE')
    assert group['relation']=='ANY_OF' and len(group['mention_ids'])==2
    assert len(proof['bindings'])==2
    assert sorted(float(a.skill_duration.value if a.skill_duration else a.experience_constraint.duration.value)
                  for a in r.requirement_atoms)==[2,2,5]


@pytest.mark.parametrize('source',[
    '5 years Python, of which 2 years as Lead/Nebula Engineer',
    '5 years Python or 2 years as Lead/Tech Lead',
    '5 years Python and SQL, of which 2 years as Lead/Tech Lead',
    '5 years Python, of which 2 years in roles: Technical Lead, Project Manager',
    '5 years Python, of which 2 years as Technical Lead or a similar role',
])
def test_open_unknown_shared_or_ambiguous_scope_stays_reviewable(extract,source):
    r=extract(source)
    review=next(x for x in r.review_items if x.message.startswith('SKILL_DURATION_BOUND:'))
    assert review.mandatory
