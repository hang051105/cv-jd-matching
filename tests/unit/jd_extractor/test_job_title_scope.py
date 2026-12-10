from app.domain.document import ParsedDocument, ParsingMethod, DocumentBlock
from app.services.jd_extractor import JDExtractor


def test_unknown_title_is_preserved_as_duration_role(taxonomy):
    body = 'Yêu cầu\nTối thiểu 3 năm kinh nghiệm.\n'
    metadata = 'Thông tin\nVị trí: Nebula Engineer'
    text = body + metadata
    document = ParsedDocument(raw_text=body, canonical_text=text, parsing_method=ParsingMethod.TEXT,
        blocks=[DocumentBlock(id='body', text=body, start=0, end=len(body)),
                DocumentBlock(id='job_title_metadata', text=metadata, start=len(body), end=len(text), section='job_title')])
    result = JDExtractor(taxonomy).extract(document, document_id='title-test')
    atom = next(a for a in result.requirement_atoms if a.experience_constraint)
    role = next(m for m in result.mentions if m.id == atom.experience_constraint.role_mention_id)
    assert role.entity_type == 'ROLE'
    assert role.surface == 'Nebula Engineer'
    assert role.concept_id is None
    assert role.id in atom.mention_ids
    assert text[role.evidence.start:role.evidence.end] == role.surface


def test_pressure_skill_is_not_lost_beside_independent_work(extract):
    text = 'Yêu cầu\nKhả năng làm việc độc lập và chịu áp lực trong môi trường nhịp độ cao.'
    result = extract(text)
    pressure = next(m for m in result.mentions if m.surface == 'chịu áp lực')
    assert pressure.entity_type == 'SOFT_SKILL'
    assert text[pressure.evidence.start:pressure.evidence.end] == pressure.surface
    assert any(pressure.id in a.mention_ids for a in result.requirement_atoms)
