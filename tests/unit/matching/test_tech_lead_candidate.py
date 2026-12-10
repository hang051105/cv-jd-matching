"""Candidate curation conformance, not independently labelled JD accuracy."""
import asyncio,json
from datetime import date
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine


@pytest.fixture(scope='module')
def candidate():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json')))


def test_candidate_changes_only_one_alias_and_preserves_role_identity():
    old=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.4.json').read_text(encoding='utf8'))
    new=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json').read_text(encoding='utf8'))
    assert old['concept_count']==new['concept_count']
    assert new['alias_count']==old['alias_count']+1
    changed=[]
    for a,b in zip(old['concepts'],new['concepts']):
        if a!=b:
            changed.append(a['canonical'])
            assert a['canonical']=='Technical Lead' and a['concept_id']==b['concept_id']
            assert b=={**a,'aliases':[*a['aliases'],'Tech Lead']}
    assert changed==['Technical Lead']


def test_jd_and_dated_cv_use_same_technical_role(candidate):
    jd=JDExtractor(candidate).extract(text_document('2 years as Tech Lead.'),document_id='techlead',input_context='REQUIREMENTS')
    mention=next(m for m in jd.mentions if m.surface=='Tech Lead')
    assert mention.entity_type=='ROLE' and mention.canonical_name=='Technical Lead'
    assert mention.normalization_method=='ALIAS'
    assert mention.detection_metadata.get('scope_kind')!='GENERIC_MANAGEMENT'
    cv=CVExtractor(candidate).extract(text_document('Experience\nTech Lead at Example\n01/2020 - 12/2021'),document_id='cv')
    assert any(m.concept_id==mention.concept_id and m.surface=='Tech Lead' for m in cv.mentions)
    result=MatchingEngine(candidate).match(jd,cv,reference_date=date(2026,10,28))
    assert result.requirement_matches[0].status=='SATISFIED'


def test_other_manager_does_not_prove_technical_lead(candidate):
    jd=JDExtractor(candidate).extract(text_document('2 years as Tech Lead.'),document_id='techlead',input_context='REQUIREMENTS')
    cv=CVExtractor(candidate).extract(text_document('Experience\nProject Manager at Example\n01/2020 - 12/2021'),document_id='cv')
    result=MatchingEngine(candidate).match(jd,cv,reference_date=date(2026,10,28))
    assert result.requirement_matches[0].status!='SATISFIED'


def test_generic_lead_policy_accepts_dated_manager_without_erasing_title(candidate):
    jd=JDExtractor(candidate).extract(text_document('2 years as a Lead.'),document_id='lead',input_context='REQUIREMENTS')
    cv=CVExtractor(candidate).extract(text_document('Experience\nProject Manager at Example\n01/2020 - 12/2021'),document_id='cv')
    result=MatchingEngine(candidate).match(jd,cv,reference_date=date(2026,10,28))
    assert result.requirement_matches[0].status=='SATISFIED'
    assert any(m.canonical_name=='Project Manager' for m in cv.mentions)


def test_generic_management_head_does_not_drop_duration_on_role_alternative(candidate):
    source='2 năm kinh nghiệm ở vai trò Lead/Tech Lead.'
    jd=JDExtractor(candidate).extract(text_document(source),document_id='role-list',input_context='REQUIREMENTS')
    roles={m.id:m.canonical_name for m in jd.mentions if m.entity_type=='ROLE'}
    atoms=[a for a in jd.requirement_atoms if a.category=='experience']
    assert len(atoms)==2
    assert {roles[a.experience_constraint.role_mention_id] for a in atoms if a.experience_constraint}=={'Manager','Technical Lead'}
    assert all(a.experience_constraint and a.experience_constraint.duration.value==2 for a in atoms)
    assert jd.requirement_tree.type=='ANY_OF'
