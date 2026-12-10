"""17/11/2026: the benchmark projection applies RANGE_LOWER_BOUND_ONLY_V1 like the runtime adapter."""
import asyncio
from pathlib import Path

from app.domain.document import DocumentBlock, ParsedDocument
from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection
from scripts.benchmark_extraction import taxonomy_from

TAXONOMY = Path(__file__).resolve().parents[3] / 'data/taxonomy_runtime/taxonomy_v4.2.13.json'


def test_range_years_become_minimum_in_benchmark_view():
    text = 'Requirements\n- Có tối thiểu 03 - 05 năm kinh nghiệm ở vị trí Data Analyst.'
    doc = ParsedDocument(raw_text=text, canonical_text=text, parsing_method='TEXT', sections=[], warnings=[],
                         blocks=[DocumentBlock(id='b0', start=0, end=len(text), text=text)])
    jd = JDExtractor(asyncio.run(taxonomy_from(TAXONOMY))).extract(doc, document_id='jd', automatic=True)
    source = [a.experience_constraint.duration for a in jd.requirement_atoms if a.experience_constraint]
    assert any(d.comparator == 'BETWEEN' and d.upper_value == 5 for d in source)
    projected, scope = benchmark_scoring_projection(jd, exclude_unresolved=True)
    durations = [a.experience_constraint.duration for a in projected.requirement_atoms if a.experience_constraint]
    assert all(d.comparator != 'BETWEEN' for d in durations)
    assert any(d.comparator == 'GTE' and d.value == 3 and d.upper_value is None for d in durations)
    assert scope['duration_range_policy'] == 'RANGE_LOWER_BOUND_ONLY_V1'
