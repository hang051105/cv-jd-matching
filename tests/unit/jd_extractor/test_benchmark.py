from scripts.benchmark_extraction import evaluate,development_cases
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor


def test_benchmark_separates_detection_from_review_preservation(taxonomy):
    cases=[dict(id='unknown',kind='JD',text='Yêu cầu\n- NebulaForge',mentions=[dict(surface='NebulaForge',entity_type='TECHNICAL_SKILL')])]
    result=evaluate(cases,JDExtractor(taxonomy),CVExtractor(taxonomy))
    assert result['span_recall']==0
    assert result['detected_or_review_preservation']==1
    assert result['suggestion_or_exact_top3_recall'] is None


def test_benchmark_rejects_misaligned_labels(taxonomy):
    import pytest
    with pytest.raises(ValueError,match='Invalid label evidence'):
        evaluate([dict(id='bad',kind='JD',text='Python',mentions=[dict(surface='Python',start=1,entity_type='TECHNICAL_SKILL')])],JDExtractor(taxonomy),CVExtractor(taxonomy))


def test_development_labels_are_explicitly_not_human_gold():
    data=development_cases()
    assert len(data['cases'])==30
    assert 'not human gold' in data['provenance']
    assert all(c['split']=='regression' for c in data['cases'])
