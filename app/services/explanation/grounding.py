"""Resolve existing IDs/spans only; never classify or infer relationships."""
import hashlib
import json

from .models import EvidenceReference


def evidence_key(evidence):
    # Confidence is display metadata, not identity or explanatory meaning.
    return (evidence.document_id, evidence.start, evidence.end, evidence.text,
        evidence.section, evidence.page, evidence.block_id, evidence.source_parent_id)


def index(items, label):
    result = {item.id: item for item in items}
    if len(result) != len(items):
        raise ValueError('Duplicate ' + label + ' identity')
    return result


class Grounding:
    def __init__(self, cv):
        self.mentions = index(cv.mentions, 'CV mention')
        self.narrative_owners = {item.id:item.owner_id for item in cv.narrative_evidence}
        if cv.narrative_evidence:
            # Reuse the same validated source adapter as matching, without
            # running a matcher/model or persisting narrative text as skills.
            from app.services.matching.context import CandidateContext
            self.mentions = CandidateContext(cv).mentions
        self.facts = index([*cv.employments, *cv.projects, *cv.educations, *cv.certifications, *cv.languages], 'CV fact')
        self.employment_ids = {fact.id for fact in cv.employments}
        self.project_ids = {fact.id for fact in cv.projects}
        self.document_id = cv.document_id
        self.references = {}

    def validate(self, matched, audit):
        allowed = set()
        for identifier in matched.candidate_mention_ids:
            if identifier not in self.mentions:
                raise ValueError('Unknown matched mention reference')
            if identifier in self.narrative_owners and self.narrative_owners[identifier] not in matched.candidate_fact_ids:
                raise ValueError('Narrative evidence is missing its owning fact reference')
            allowed.add(evidence_key(self.mentions[identifier].evidence))
        for identifier in matched.candidate_fact_ids:
            if identifier not in self.facts:
                raise ValueError('Unknown matched fact reference')
            allowed.update(evidence_key(ev) for ev in self.facts[identifier].evidence)
        ids = []
        for evidence in matched.evidence:
            key = evidence_key(evidence)
            if evidence.document_id != self.document_id or key not in allowed:
                raise ValueError('Matched evidence is not grounded in its referenced CV snapshot')
            identifier = hashlib.sha256(json.dumps(key, ensure_ascii=False).encode('utf-8')).hexdigest()
            self.references.setdefault(identifier, EvidenceReference(evidence_id=identifier, evidence=evidence.model_copy(deep=True)))
            ids.append(identifier)
        primary = audit.primary_candidate_mention_id
        if primary is not None:
            if primary not in matched.candidate_mention_ids or primary not in self.mentions:
                raise ValueError('Primary mention reference is corrupt')
            if audit.assertions.get(primary) != self.mentions[primary].assertion.value:
                raise ValueError('Primary assertion differs from frozen CV snapshot')
            if evidence_key(self.mentions[primary].evidence) not in {evidence_key(ev) for ev in matched.evidence}:
                raise ValueError('Primary minh chứng is missing from match')
        return sorted(set(ids))

    def primary_source(self, matched, primary):
        if primary is None:
            return None
        mention = self.mentions[primary]
        origins = set()
        for identifier in matched.candidate_fact_ids:
            fact = self.facts[identifier]
            if primary not in getattr(fact, 'skill_mention_ids', []) and self.narrative_owners.get(primary) != identifier:
                continue
            if not any(ev.document_id == mention.evidence.document_id and ev.start <= mention.evidence.start
                and mention.evidence.end <= ev.end for ev in fact.evidence):
                raise ValueError('Primary reference crosses fact evidence boundary')
            if identifier in self.employment_ids:
                origins.add('EMPLOYMENT')
            elif identifier in self.project_ids:
                origins.add('PROJECT')
        if len(origins) > 1:
            return 'MIXED'
        return next(iter(origins)) if origins else None
