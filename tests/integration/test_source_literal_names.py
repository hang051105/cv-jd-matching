"""New names require source typing; exact literal identity never invents a concept."""
import asyncio
from pathlib import Path
from datetime import date
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.remaining_jd_audit import primary_gate
from app.services.jobs.review_validation import validate_count_taxonomy_scope

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))


@pytest.mark.parametrize('text',[
 'Có khả năng sử dụng các công cụ kiểm thử: NebulaProbe, Acunetix, Kali Linux, các công cụ open source.',
 'Ability to configure tools: NebulaProbe.',
])
def test_literal_name_cannot_replace_enclosing_action(runtime,text):
 jd=JDExtractor(runtime).extract(text_document(text),document_id='action-owner',input_context='REQUIREMENTS')
 # Mixed lists keep known technical objects and the unresolved sibling;
 # the unknown-only action still needs its own capability scope.
 if any(m.entity_type=='TECHNICAL_SKILL' and m.concept_id for m in jd.mentions):
  assert any(m.surface=='NebulaProbe' and m.concept_id is None for m in jd.mentions)
 else:
  assert any(m.entity_type=='CAPABILITY' and 'NebulaProbe' in m.surface for m in jd.mentions)
 assert primary_gate(jd,text)!='PASS'
 cv=CVExtractor(runtime).extract(text_document('Projects\nService\nDeveloped a service using NebulaProbe.'),document_id='used-name')
 result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 assert not all(m.status=='SATISFIED' for m in result.requirement_matches)

@pytest.mark.parametrize('head',['Tools','Frameworks','Databases','Programming languages'])
def test_explicit_typed_new_name_needs_no_fabricated_concept_or_recruiter_stamp(runtime,head):
 text=head+': NebulaProbe'
 jd=JDExtractor(runtime).extract(text_document(text),document_id='new-name',input_context='REQUIREMENTS')
 assert primary_gate(jd,text)=='PASS'
 validate_count_taxonomy_scope(jd,runtime)
 m=next(m for m in jd.mentions if m.surface=='NebulaProbe')
 assert m.concept_id is None and m.normalization_method=='UNRESOLVED'
 assert all(a.reviewed_by is None for a in jd.requirement_atoms)
 cv=CVExtractor(runtime).extract(text_document('Skills\nNebulaProbe'),document_id='cv-literal')
 result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 assert result.requirement_matches[0].status=='SATISFIED'
 score=ScoringEngine().score(result,ScoringConfig(),config_version='literal',jd_metadata=jd)
 assert score.required_score==85

@pytest.mark.parametrize('candidate',['NebulaPro','No knowledge of NebulaProbe','NebulaProbeX'])
def test_different_or_negated_name_is_not_positive(runtime,candidate):
 jd=JDExtractor(runtime).extract(text_document('Tools: NebulaProbe'),document_id='new-name',input_context='REQUIREMENTS')
 cv=CVExtractor(runtime).extract(text_document('Skills\n'+candidate),document_id='cv-literal')
 result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 assert result.requirement_matches[0].status!='SATISFIED'
 score=ScoringEngine().score(result,ScoringConfig(),config_version='literal',jd_metadata=jd)
 assert score.required_score==0


def test_untyped_unknown_sibling_keeps_real_review(runtime):
 text='Python and AlienTool'
 jd=JDExtractor(runtime).extract(text_document(text),document_id='untyped',input_context='REQUIREMENTS')
 assert primary_gate(jd,text)!='PASS'


def test_known_name_cannot_be_reclassified_as_unknown_literal_to_bypass_taxonomy(runtime):
 text='Tools: NebulaProbe'
 jd=JDExtractor(runtime).extract(text_document(text),document_id='tampered',input_context='REQUIREMENTS')
 m=next(m for m in jd.mentions if m.surface=='NebulaProbe')
 # A conflict is checked using the pinned taxonomy, not a caller-supplied flag.
 class ConflictingTaxonomy:
  by_id={'real':dict(canonical='NebulaProbe',aliases=[],entity_type='TECHNICAL_SKILL')}
 from app.core.exceptions import WorkflowError
 with pytest.raises(WorkflowError,match='known taxonomy identity'):validate_count_taxonomy_scope(jd,ConflictingTaxonomy())

@pytest.mark.parametrize('word',['Organized','Similar','Three'])
def test_plain_words_cannot_be_minted_as_opaque_source_names(runtime,word):
 text='Tools: '+word
 jd=JDExtractor(runtime).extract(text_document(text),document_id='word',input_context='REQUIREMENTS')
 assert primary_gate(jd,text)!='PASS'
 assert not any(m.detection_metadata.get('source_literal_policy') for m in jd.mentions)
