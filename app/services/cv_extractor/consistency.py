"""Fail closed on corrupted links; no recruiter-edit workflow or score evaluation."""
import re
from app.domain.candidate import CVExtractionResult
from app.domain.document import ParsedDocument


def attached_score(text: str) -> float | None:
    """Read an immediately attached score, never a distant number or dated award."""
    match = re.match(r'[^\S\r\n]*(?:(?:score|điểm)[^\S\r\n]*:?[^\S\r\n]*|:[^\S\r\n]*)?(\d+(?:\.\d+)?)(?![\d./])', text, re.I)
    return float(match[1]) if match else None


def validate_result(result: CVExtractionResult, document: ParsedDocument) -> CVExtractionResult:
    result = CVExtractionResult.model_validate(result.model_dump(), context={'canonical_texts': {result.document_id: document.canonical_text}})
    mentions = {m.id: m for m in result.mentions}
    if len(mentions) != len(result.mentions):
        raise ValueError('Duplicate CV mention ID')
    facts = [*result.employments, *result.projects, *result.educations, *result.certifications, *result.languages]
    if len({f.id for f in facts}) != len(facts):
        raise ValueError('Duplicate CV fact ID')
    scalar = {'role_mention_id': {'ROLE'}, 'industry_mention_id': {'INDUSTRY'},
              'degree_mention_id': {'DEGREE'}, 'major_mention_id': {'MAJOR'},
              'certification_mention_id': {'CERTIFICATION'}, 'certificate_mention_id': {'CERTIFICATION'},
              'language_mention_id': {'LANGUAGE'}}
    for fact in facts:
        refs = [(getattr(fact, field, None), types) for field, types in scalar.items()]
        refs += [(identifier, {'TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'}) for identifier in getattr(fact, 'skill_mention_ids', [])]
        for identifier, types in refs:
            if identifier is None:
                continue
            if identifier not in mentions or mentions[identifier].entity_type.value not in types:
                raise ValueError('Invalid or wrong-type CV fact reference')
            ev = mentions[identifier].evidence
            if not any(e.start <= ev.start and ev.end <= e.end for e in fact.evidence):
                raise ValueError('CV relation crosses structural fact boundary')
        if hasattr(fact, 'score') and fact.score is not None:
            identifier = getattr(fact, 'certification_mention_id', None) or getattr(fact, 'certificate_mention_id', None)
            if not identifier:
                raise ValueError('Numeric score requires its certificate/test reference')
            certificate = mentions[identifier]
            stop = min(e.end for e in fact.evidence if e.start <= certificate.evidence.start < e.end)
            if attached_score(document.canonical_text[certificate.evidence.end:stop]) != fact.score:
                raise ValueError('CV score does not match its certificate evidence')
        if getattr(fact, 'certificate_mention_id', None):
            language = mentions[fact.language_mention_id]
            certificate = mentions[fact.certificate_mention_id]
            if certificate.evidence.start < language.evidence.end or any(
                m.entity_type == 'LANGUAGE' and language.evidence.end <= m.evidence.start < certificate.evidence.start
                for m in result.mentions
            ):
                raise ValueError('CV certificate crosses language boundary')
    return result
