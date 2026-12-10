import itertools
import random
import pytest
from app.domain.document import ParsedDocument
from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.candidates import Candidate,resolve
from app.services.jd_extractor.coverage import analyze_clause
from app.services.semantic.sections import JD_PROTOTYPES,CV_PROTOTYPES

CUES=['','Sử dụng ','Thành thạo ','Có kinh nghiệm ','Có kinh nghiệm với ','Hiểu biết về ','Có kiến thức về ','Am hiểu ']
SHAPES=['{c}{t}','{c}Python, {t}','{c}{t}, Python','{c}Python và {t}','{c}{t} hoặc Python']


@pytest.mark.parametrize('cue,term,shape,head',itertools.product(CUES,['NebulaForge','nebulaforge'],SHAPES,['Yêu cầu','Kỹ năng chuyên môn','Requirements']))
def test_metamorphic_unknown_terms_are_detected_or_explicitly_preserved(extract,cue,term,shape,head):
    source=head+'\n- '+shape.format(c=cue,t=term)
    result=extract(source)
    surfaces={m.surface for m in result.mentions}
    preserved={item.details.get('evidence',{}).get('text') for item in result.review_items if item.message.startswith('UNEXPLAINED_SPAN:')}
    assert term in surfaces|preserved
    assert all(not m.surface.startswith(('về ','với ')) for m in result.mentions)
    assert all(source[m.evidence.start:m.evidence.end]==m.surface for m in result.mentions)


def test_resolver_is_invariant_to_collection_order():
    rows=[Candidate(0,20,'CERTIFICATION',None,'UNRESOLVED','CERTIFICATE_OWNER',10,True),
          Candidate(4,10,'TECHNICAL_SKILL',{},'EXACT','TAXONOMY',40),
          Candidate(22,28,'TECHNICAL_SKILL',{},'EXACT','TAXONOMY',40),
          Candidate(22,28,'TECHNICAL_SKILL',{},'EXACT','SPECIAL_TOKEN',30)]
    expected=resolve(rows)
    for seed in range(20):
        shuffled=list(rows);random.Random(seed).shuffle(shuffled)
        assert resolve(shuffled)==expected
    assert len(expected)==2


def test_coverage_keeps_original_unicode_offsets_and_separate_numeric_operator_regions():
    text='Ít nhất 3 năm kinh nghiệm và NebulaForge'
    result=analyze_clause(text,17,[])
    assert any(s['reason']=='NUMERIC_CONSTRAINT' for s in result['explained_spans'])
    assert any(s['reason']=='OPERATOR' for s in result['explained_spans'])
    assert result['uncovered_spans'][-1]['text']=='NebulaForge'
    for span in [*result['explained_spans'],*result['uncovered_spans']]:
        assert text[span['start']-17:span['end']-17]==span['text']


class SectionProvider:
    model_name='fixture'
    def rank_texts(self,query,labels,*,cache_key):
        expected=JD_PROTOTYPES['requirements'] if cache_key==('sections-v1','JD') else CV_PROTOTYPES['WORK_EXPERIENCE']
        return [.95 if label in expected else .1 for label in labels]


def test_clear_semantic_heading_is_applied_with_source_metadata(taxonomy):
    text='Talent blueprint\n- Python'
    result=JDExtractor(taxonomy,semantic=SectionProvider()).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='jd')
    proposal=next(i for i in result.review_items if i.message.startswith('SEMANTIC_SECTION_APPLIED:'))
    assert proposal.details['suggested_section']=='requirements'
    assert proposal.details['clause_ids']
    assert result.requirement_tree is not None
    assert result.requirement_clauses[0].requiredness=='REQUIRED'


def test_cv_heading_and_unrecognized_narrative_are_processed_without_review(taxonomy):
    from app.services.cv_extractor import CVExtractor
    text='Professional footprint\nDeveloper — Acme\n01/2023 - 01/2025\n- Coordinated stakeholder workshops to gather customer needs.'
    result=CVExtractor(taxonomy,semantic=SectionProvider()).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='cv')
    narrative=result.narrative_evidence[0]
    assert narrative.assertion=='USED'
    assert narrative.owner_id == result.employments[0].id
    assert all('CV_NARRATIVE_EVIDENCE' not in m.detection_reasons for m in result.mentions)
    assert not any(i.mandatory for i in result.review_items)
    assert any(i.message.startswith('SEMANTIC_SECTION_APPLIED:') for i in result.review_items)


def test_cv_narrative_negation_cannot_be_promoted(taxonomy):
    from app.services.cv_extractor import CVExtractor
    text='Experience\nDeveloper — Acme\n01/2023 - 01/2025\n- No experience with coordinating stakeholder workshops.'
    result=CVExtractor(taxonomy,semantic=SectionProvider()).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='cv')
    assert result.narrative_evidence
    assert all(e.assertion!='USED' for e in result.narrative_evidence)
