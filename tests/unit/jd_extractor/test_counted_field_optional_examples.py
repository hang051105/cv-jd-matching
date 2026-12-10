from app.services.jobs.review_validation import validate_scoring_requirements


def test_unmapped_optional_example_is_retained_without_becoming_required(extract):
    jd=extract('Requirements:\nKinh nghiệm với ít nhất 2 trong số: Cloud Computing (AWS, NebulaForge), Python (FastAPI), SQL')
    unknown=next(m for m in jd.mentions if m.surface=='NebulaForge')
    assert unknown.concept_id is None
    assert 'COUNTED_FIELD_EXAMPLE' in unknown.detection_reasons
    assert not any(unknown.id in a.mention_ids for a in jd.requirement_atoms)
    assert any('NebulaForge' in str(r.details.get('source_relations')) for r in jd.review_items)
    validate_scoring_requirements(jd)


def test_unknown_field_head_still_needs_normalization(extract):
    jd=extract('Requirements:\nKinh nghiệm với ít nhất 2 trong số: NebulaField (AWS), Python (FastAPI), SQL')
    head=next(m for m in jd.mentions if m.surface=='NebulaField')
    assert any(head.id in a.mention_ids for a in jd.requirement_atoms)


def test_duration_qualification_is_not_hidden_as_an_optional_example(extract):
    jd=extract('Requirements:\nKinh nghiệm với ít nhất 2 trong số: Cloud Computing (2 years NebulaForge), Python, SQL')
    assert not any('COUNTED_FIELD_EXAMPLE' in m.detection_reasons for m in jd.mentions)
    assert any(r.mandatory and ('DURATION' in r.message or 'QUANTITY' in r.message) for r in jd.review_items)
