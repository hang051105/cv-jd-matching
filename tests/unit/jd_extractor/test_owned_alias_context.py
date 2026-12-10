from tests.unit.jd_extractor.test_pipeline_contracts import runtime,run


def test_existing_alias_uses_its_explicit_technical_owner(runtime):
    jd=run(runtime,'Computer Vision (OCR).')
    m=next(m for m in jd.mentions if m.surface=='OCR')
    assert m.canonical_name=='Optical Character Recognition (OCR)'
    assert 'SOURCE_OWNER_CONTEXT' in m.detection_reasons
    assert m.detection_metadata['source_owner_canonical']=='Computer Vision'


def test_owner_does_not_override_conflicting_meaning(runtime):
    jd=run(runtime,'Computer Vision (OCR official cash rate).')
    assert not any(m.surface=='OCR' and m.concept_id for m in jd.mentions)


def test_owner_does_not_leak_to_another_sentence(runtime):
    jd=run(runtime,'Computer Vision (Object Detection). OCR official cash rate.')
    assert not any(m.surface=='OCR' and m.concept_id for m in jd.mentions)
