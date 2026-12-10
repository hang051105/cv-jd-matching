from tests.unit.jd_extractor.test_pipeline_contracts import runtime,run
import pytest
from app.services.jd_extractor.source_frames import aligned_short_form


@pytest.mark.parametrize('short,full',[('MRD','Meridian'),('SPC','Spectra'),('JS','JavaScript')])
def test_alignment_is_source_grammar_not_a_product_exception(short,full):
    assert aligned_short_form(short,full)


@pytest.mark.parametrize('short,full',[('SQL','Python'),('PTS2','Photoshop'),('PYTHON','Python')])
def test_alignment_does_not_accept_unrelated_or_numeric_labels(short,full):
    assert not aligned_short_form(short,full)


def test_single_word_short_form_is_local_and_source_backed(runtime):
    jd=run(runtime,'Thành thạo Photoshop (PTS).')
    local=next(m for m in jd.mentions if m.surface=='PTS')
    assert local.canonical_name=='Adobe Photoshop'
    assert local.normalization_method=='ALIAS'
    assert 'LOCAL_ACRONYM_DEFINITION' in local.detection_reasons
    assert local.evidence.text=='PTS'
    assert len(jd.requirement_atoms)==1, 'A source label must not double the criterion'


def test_local_short_form_does_not_leak_to_another_clause(runtime):
    jd=run(runtime,'Thành thạo Photoshop (PTS). Có kinh nghiệm với PTS.')
    forms=[m for m in jd.mentions if m.surface=='PTS']
    assert len(forms)==2
    assert forms[0].canonical_name=='Adobe Photoshop'
    assert forms[1].canonical_name is None


def test_known_conflicting_technology_in_parentheses_is_not_rewritten(runtime):
    jd=run(runtime,'Thành thạo Photoshop (PHP).')
    assert any(m.surface=='PHP' and m.canonical_name=='PHP' for m in jd.mentions)


def test_unaligned_short_name_still_has_no_invented_alias(runtime):
    jd=run(runtime,'Thành thạo Photoshop (XYZ).')
    assert not any(m.surface=='XYZ' and m.concept_id for m in jd.mentions)
