from app.services.cv_extractor import CVExtractor
from app.services.taxonomy_normalization import normalize_taxonomy_text
from .conftest import document


def test_taxonomy_exact_metric_is_not_a_personal_skill(taxonomy):
    taxonomy.by_canonical['SOFT_SKILL', normalize_taxonomy_text('Chính xác')] = dict(concept_id='accuracy', entity_type='SOFT_SKILL', canonical='Chính xác', aliases=[], group=None)
    extractor = CVExtractor(taxonomy)
    result = extractor.extract(document('KINH NGHIỆM LÀM VIỆC\nAI Engineer\nPhát triển mô hình, đạt độ chính xác 87%.'), document_id='cv-test')
    assert not any(m.entity_type == 'SOFT_SKILL' and m.concept_id == 'accuracy' for m in result.mentions)
    result = extractor.extract(document('KỸ NĂNG\nChính xác'), document_id='cv-test')
    assert any(m.entity_type == 'SOFT_SKILL' and m.concept_id == 'accuracy' for m in result.mentions)
