"""Validate structured references and index real source evidence, never raw text."""
from collections import defaultdict


def unique(items, name):
    indexed = {item.id: item for item in items}
    if len(indexed) != len(items):
        raise ValueError(f'Duplicate {name} ID')
    return indexed


def evidence_union(items):
    result = {}
    for evidence in items:
        key = (evidence.document_id, evidence.start, evidence.end, evidence.text)
        result.setdefault(key, evidence.model_copy(deep=True))
    return [result[key] for key in sorted(result)]


class CandidateContext:
    def __init__(self, cv):
        self.cv = cv
        self.mentions = unique(cv.mentions, 'candidate mention')
        self.facts = unique([*cv.employments, *cv.projects, *cv.educations, *cv.certifications, *cv.languages], 'candidate fact')
        self.owners = defaultdict(list)
        expected = {'role_mention_id': {'ROLE'}, 'industry_mention_id': {'INDUSTRY'},
            'degree_mention_id': {'DEGREE'}, 'major_mention_id': {'MAJOR'},
            'certification_mention_id': {'CERTIFICATION'}, 'certificate_mention_id': {'CERTIFICATION'},
            'language_mention_id': {'LANGUAGE'}}
        for mention in cv.mentions:
            if mention.evidence.document_id != cv.document_id:
                raise ValueError('Candidate mention references another document')
        for fact in self.facts.values():
            if any(e.document_id != cv.document_id for e in fact.evidence):
                raise ValueError('Candidate fact references another document')
            refs = [(getattr(fact, field, None), kinds) for field, kinds in expected.items()]
            refs += [(identifier, {'TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'}) for identifier in getattr(fact, 'skill_mention_ids', [])]
            for identifier, kinds in refs:
                if identifier is None:
                    continue
                mention = self.mentions.get(identifier)
                if mention is None or mention.entity_type not in kinds:
                    raise ValueError('Missing or wrong-type candidate fact reference')
                ev = mention.evidence
                if not any(e.start <= ev.start and ev.end <= e.end for e in fact.evidence):
                    raise ValueError('Candidate reference crosses fact evidence boundary')
                self.owners[identifier].append(fact.id)
        # Adapt source statements only inside matching; never persist them as skills.
        from app.domain.entity import CandidateMention
        narrative_mentions=[]
        for item in cv.narrative_evidence:
            fact=self.facts.get(item.owner_id)
            ev=item.evidence
            if (fact is None or item.owner_id not in {f.id for f in [*cv.employments,*cv.projects]}
                    or ev.document_id!=cv.document_id
                    or not any(e.start<=ev.start and ev.end<=e.end for e in fact.evidence)):
                raise ValueError('Narrative evidence has no valid owning usage fact')
            if item.id in self.mentions:
                raise ValueError('Duplicate narrative/mention ID')
            m=CandidateMention(id=item.id,entity_type='CAPABILITY',surface=ev.text,
                normalization_method='UNRESOLVED',assertion=item.assertion,evidence=ev,
                detection_reasons=['CV_NARRATIVE_EVIDENCE'])
            narrative_mentions.append(m);self.mentions[m.id]=m;self.owners[m.id].append(fact.id)
        self.cv=cv.model_copy(update={'mentions':[
            *[m for m in cv.mentions if 'CV_INTERACTION_CONTEXT_ARGUMENT' not in m.detection_reasons],*narrative_mentions]})
        self.usage_facts = {f.id for f in [*cv.employments, *cv.projects]}
        self.semantic_contexts = {m.id: (m.evidence.section or '')+'\n'+ '\n'.join(
            e.text for fid in self.owners[m.id] for e in self.facts[fid].evidence
            if e.start<=m.evidence.start and m.evidence.end<=e.end) for m in self.cv.mentions}

    def local_use(self, mention):
        return any(identifier in self.usage_facts for identifier in self.owners[mention.id])

    def references(self, mentions):
        ids = sorted({identifier for m in mentions for identifier in self.owners[m.id]})
        # Keep ownership for matching, but show only source lines containing the
        # matched mention. Other responsibilities in the same job are not proof.
        evidence = evidence_union([*(m.evidence for m in mentions),
            *(e for m in mentions for identifier in self.owners[m.id]
              for e in self.facts[identifier].evidence
              if e.start <= m.evidence.start and m.evidence.end <= e.end)])
        return ids, evidence
