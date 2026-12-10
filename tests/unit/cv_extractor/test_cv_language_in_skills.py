"""20/11/2026: language names and language-test scores listed under Skills."""
import asyncio
import pytest
from app.services.taxonomy_service import TaxonomyService
from app.services.cv_extractor import CVExtractor
from app.domain.document import ParsedDocument


@pytest.fixture(scope='module')
def taxonomy():
    rows = [dict(concept_id=n, canonical=n, aliases=[], entity_type=t, group=g) for n, t, g in [
        ('Python', 'TECHNICAL_SKILL', None), ('AWS', 'TECHNICAL_SKILL', None),
        ('AWS Certified', 'CERTIFICATION', None), ('English', 'LANGUAGE', None),
        ('IELTS', 'CERTIFICATION', 'CERT_LANGUAGE')]]
    class Repository:
        async def get_version(self, v): return {'status': 'PUBLISHED', 'runtime_hash': 'test'}
        async def verify(self, m): return rows
    service = TaxonomyService(Repository()); asyncio.run(service.refresh('test')); return service


def extract(taxonomy, text):
    result = CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'), document_id='cv')
    names = {m.id: m.surface for m in result.mentions}
    return result, {(names[f.language_mention_id], names.get(f.certificate_mention_id), f.score) for f in result.languages}


def test_language_test_score_in_skills_is_a_certificate(taxonomy):
    result, facts = extract(taxonomy, 'Skills\nEnglish: IELTS 6.5, Python')
    assert ('English', 'IELTS', 6.5) in facts
    assert [c.score for c in result.certifications] == [6.5]
    assert not any(m.entity_type == 'TECHNICAL_SKILL' and 'IELTS' in m.surface for m in result.mentions)


def test_non_language_certificate_name_in_skills_stays_a_skill(taxonomy):
    result, _ = extract(taxonomy, 'Skills\nAWS, Python')
    assert not result.certifications
    assert any(m.surface == 'AWS' and m.entity_type == 'TECHNICAL_SKILL' for m in result.mentions)


def test_certificate_on_its_own_line_keeps_line_local_relation(taxonomy):
    # Language/certificate relations stay line-local (contract test
    # test_language_without_proficiency_and_test_without_language); the score
    # is still kept on the certificate itself.
    for text in ('Skills\nEnglish\nIELTS 6.5; reads documentation in English',
                 'Languages\nEnglish\n\nCertifications\nIELTS 7.0'):
        result, facts = extract(taxonomy, text)
        assert not any(certificate for _, certificate, _ in facts)
        assert [c.score for c in result.certifications] in ([6.5], [7.0])


def test_skills_prose_with_predicate_keeps_line_evidence_for_language(taxonomy):
    # 20/11/2026 multiview-4644/369826: a Skills predicate ('problem-solving')
    # overwrote the line evidence, so the language fact failed validation.
    text = ('Skills\nMy technical proficiency is complemented by strong problem-solving abilities '
            'and excellent communication skills across both Greek and English.')
    result, facts = extract(taxonomy, text)
    assert ('English', None, None) in facts
    fact = next(f for f in result.languages)
    language = next(m for m in result.mentions if m.id == fact.language_mention_id)
    assert any(e.start <= language.evidence.start and language.evidence.end <= e.end for e in fact.evidence)
