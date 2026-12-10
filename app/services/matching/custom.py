"""Limited custom surface authority; reuse semantic and assertion policies."""
from .concepts import Link
from .policy import skill_status
from app.services.taxonomy_normalization import normalize_taxonomy_text


def custom_links(concepts, target, ctx, category, warnings=None):
    kinds = {'CAPABILITY', 'TECHNICAL_SKILL'} if category == 'technical' else {'CAPABILITY', 'SOFT_SKILL'}
    allowed = {'SKILLS', 'WORK_EXPERIENCE', 'PROJECTS', 'CAREER_OBJECTIVE'}
    candidates = [m for m in ctx.cv.mentions if m.entity_type in kinds
        and m.evidence.section in allowed and m.assertion != 'NEGATED'
        and (m.evidence.section != 'CAREER_OBJECTIVE' or m.assertion == 'ASPIRATIONAL')
        and (m.assertion != 'USED' or ctx.local_use(m))]
    if target.detection_metadata.get('source_owned_action') == 'OUTPUT_REVIEW_V1':
        import re
        def proves(candidate):
            evidence=[candidate.evidence,*[e for owner in ctx.owners[candidate.id]
                for e in ctx.facts[owner].evidence
                if e.start<=candidate.evidence.start and candidate.evidence.end<=e.end]]
            for ev in evidence:
                # The object must occur in the same sentence/line as the
                # candidate; an AI mention elsewhere in a job is not proof.
                a=max(0,candidate.evidence.start-ev.start)
                b=min(len(ev.text),candidate.evidence.end-ev.start)
                local=re.split(r'[.;\n]',ev.text[:a])[-1]+ev.text[a:b]+re.split(r'[.;\n]',ev.text[b:])[0]
                if not re.search(r'(?i)\b(?:review(?:ed|ing)?|rà soát|đánh giá)\b',local):continue
                if not re.search(r'(?i)\b(?:outputs?|đầu ra|nội dung (?:được )?sinh)\b',local):continue
                if re.search(r'(?i)\b(?:ai|llm)\b',target.detection_metadata.get('source_action_object','')):
                    if not re.search(r'(?i)\b(?:ai|llms?|chatgpt|claude|mô hình ngôn ngữ)\b',local):continue
                return True
            return False
        return [Link(m,'EXACT',True) for m in candidates if proves(m)]
    exact = [Link(m, 'EXACT', True) for m in candidates
        if normalize_taxonomy_text(m.surface) == normalize_taxonomy_text(target.surface)]
    if exact:
        return exact
    # The same term in another surface form ('Semantic Models' / 'Semantic model',
    # 'optimization' / 'optimisation', 'Common Table Expressions (CTE)' / 'CTEs').
    from .literal import same_term, POLICY as LITERAL_POLICY
    literal = [Link(m, 'EXACT', True, relation_type=LITERAL_POLICY) for m in candidates
        if same_term(m.surface, target.surface)]
    if literal:
        if warnings is not None and LITERAL_POLICY not in warnings:
            warnings.append(LITERAL_POLICY)
        return literal
    if concepts.semantic is None:
        return []
    result = []
    for candidate in candidates:
        from app.services.semantic.guards import testing_evidence
        if not testing_evidence(target.surface,candidate.evidence.text):continue
        if hasattr(concepts.semantic, 'min_similarity'):
            import logging
            from app.services.semantic.sentence_transformer_provider import valid_similarity
            try:
                similarity = valid_similarity(concepts.semantic.compare(target.surface, candidate.evidence.text))
            except Exception as exc:
                logging.getLogger(__name__).warning('Numeric semantic comparison unavailable: %s', type(exc).__name__)
                similarity = None
            threshold = concepts.semantic.min_similarity
            if similarity is None and warnings is not None and 'SEMANTIC_UNAVAILABLE' not in warnings:
                warnings.append('SEMANTIC_UNAVAILABLE')
            if similarity is not None and similarity >= threshold:
                result.append(Link(candidate, 'SEMANTIC', False, similarity,
                    concepts.semantic.model_name, threshold))
            continue
        # Compare source-backed evidence without inventing a taxonomy identity.
        left = candidate.model_copy(update={'entity_type': target.entity_type,
            'surface': candidate.evidence.text})
        relation = concepts.semantic_relation(left, target)
        if relation in ('RELATED', 'EQUIVALENT'):
            result.append(Link(candidate, 'SEMANTIC', relation == 'EQUIVALENT'))
    return result
