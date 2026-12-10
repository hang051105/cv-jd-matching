import pytest
from scripts.green_dotin_experiment import xml_document,typed_bio,trim_span


def test_xml_inline_labels_keep_text_order_and_offsets():
    text,labels=xml_document(b'<cv>Skills\n<label type="Tech Tools"> Python </label> and <label type="Soft Skills">teamwork</label>.</cv>')
    assert text=='Skills\n Python  and teamwork.'
    assert [(kind,text[a:b]) for kind,a,b in labels]==[('Tech Tools','Python'),('Soft Skills','teamwork')]


def test_nested_xml_labels_preserve_tail_and_nested_spans():
    text,labels=xml_document(b'<cv>A<label type="Job Specific Skills">B<label type="Tech Tools">C</label>D</label>E</cv>')
    assert text=='ABCDE'
    assert set(labels)=={('Tech Tools',2,3),('Job Specific Skills',1,4)}


def test_typed_bio_changes_type_and_counts_orphan_i():
    spans,orphan=typed_bio(['I-SKILL','I-SKILL','I-DOMAIN','O'],[(0,1),(2,3),(4,5),(6,7)])
    assert spans==[('SKILL',0,3),('DOMAIN',4,5)] and orphan==2


def test_xml_entities_not_allowed():
    with pytest.raises(ValueError):xml_document(b'<!DOCTYPE cv><cv>text</cv>')


def test_trim_only_span_edges():
    assert trim_span('  C ++  ',0,8)==(2,6)
