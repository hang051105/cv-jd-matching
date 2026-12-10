"""Editorial markup owns a section; an inline annotation does not."""
from app.services.jd_extractor import JDExtractor
from scripts.evaluation_integrity import text_document


def test_bracketed_headings_reset_predicate_and_modality(taxonomy):
    text='[Required] Python. [Nice to have] SQL. [Benefits] Được đào tạo Docker.'
    jd=JDExtractor(taxonomy).extract(text_document(text),document_id='brackets',input_context='AUTO')
    modes={m.surface:c.requiredness for c in jd.requirement_clauses for a in jd.requirement_atoms
           if a.id==c.expression.atom_id for m in jd.mentions if m.id in a.mention_ids}
    assert modes['Python']=='REQUIRED'
    assert modes['SQL']=='PREFERRED'
    assert modes.get('Docker') not in ('REQUIRED','PREFERRED')
    for c in jd.requirement_clauses:
        for e in c.evidence:assert text[e.start:e.end]==e.text


def test_preferred_section_does_not_extend_prior_capability(taxonomy):
    text='[Required] Ability to influence stakeholders. [Nice to have] SQL.'
    jd=JDExtractor(taxonomy).extract(text_document(text),document_id='brackets',input_context='AUTO')
    owner=next(m for m in jd.mentions if m.entity_type=='CAPABILITY')
    assert owner.surface=='influence stakeholders'
    assert any(c.requiredness=='REQUIRED' and 'influence' in c.evidence[0].text for c in jd.requirement_clauses)
    assert any(c.requiredness=='PREFERRED' and 'SQL' in c.evidence[0].text for c in jd.requirement_clauses)


def test_inline_square_annotation_is_not_a_section_transition():
    from app.services.jd_extractor.structure import source_layout_lines
    text='Python [Preferred] annotation in the source.'
    assert not any(heading for _,_,heading in source_layout_lines(text))
