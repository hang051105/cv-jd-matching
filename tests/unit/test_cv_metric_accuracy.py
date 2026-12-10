import pytest
from app.services.cv_extractor.mentions import metric_accuracy

@pytest.mark.parametrize("text,term,expected", [
 ("giúp tăng độ chính xác chẩn đoán lên 15%", "chính xác", True),
 ("đạt độ chính xác 87%", "chính xác", True),
 ("model accuracy improved", "accuracy", True),
 ("accuracy of predictions", "accuracy", True),
 ("Làm việc chính xác, cẩn thận", "chính xác", False),
 ("Chính xác", "Chính xác", False),
])
def test_output_metrics_are_not_soft_skills(text, term, expected):
 start=text.index(term)
 assert metric_accuracy(text,start,start+len(term)) is expected
