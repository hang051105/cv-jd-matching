"""Render frozen structured decisions. No matcher/scorer/temporal calls."""
from app.domain.candidate import CVExtractionResult
from app.domain.requirement import JDExtractionResult
from app.services.matching.models import MatchingDraft
from app.services.scoring.models import ScoringDraft
from . import templates
from .grounding import Grounding, index, evidence_key
from .models import ExplanationResult, RequirementExplanation
from .interview_question_builder import build_question
from .strength_gap_builder import build_strengths_gaps


def label(mention):
    return mention.canonical_name or mention.surface if mention is not None else None


class ExplanationService:
    def explain(self, matching: MatchingDraft, scores: ScoringDraft, *,
                jd: JDExtractionResult, cv: CVExtractionResult) -> ExplanationResult:
        matching = MatchingDraft.model_validate(matching.model_dump())
        scores = ScoringDraft.model_validate(scores.model_dump())
        jd = JDExtractionResult.model_validate(jd.model_dump())
        cv = CVExtractionResult.model_validate(cv.model_dump())
        fields = ('matcher_version', 'taxonomy_version', 'language_conversion_version', 'jd_extractor_version', 'cv_extractor_version')
        if any(getattr(matching, field) != getattr(scores, field) for field in fields):
            raise ValueError('Explanation matching/scoring versions disagree')
        if (jd.taxonomy_version != matching.taxonomy_version or cv.taxonomy_version != matching.taxonomy_version
                or jd.extractor_version != matching.jd_extractor_version or cv.extractor_version != matching.cv_extractor_version):
            raise ValueError('Explanation extraction snapshot versions disagree')
        if sorted(jd.requirement_clauses, key=lambda c: c.id) != sorted(matching.requirement_clauses, key=lambda c: c.id) or jd.requirement_tree != matching.requirement_tree:
            raise ValueError('JD requirement snapshot differs from matching')
        atoms, mentions = index(jd.requirement_atoms, 'JD atom'), index(jd.mentions, 'JD mention')
        grounding = Grounding(cv)
        matched_by_id = {item.requirement_id: item for item in matching.requirement_matches}
        if len(matched_by_id) != len(matching.requirement_matches):
            raise ValueError('Duplicate root match identity')
        outputs, questions, paths = [], {}, set()

        def walk(matched, scored):
            path = scored.path
            if path in paths or path not in matching.audit or scored.requirement_id != matched.requirement_id:
                raise ValueError('Explanation match/score path mismatch')
            paths.add(path)
            audit = matching.audit[path]
            if audit.atom is not None and atoms.get(audit.atom.id) != audit.atom:
                raise ValueError('Explanation atom differs from JD snapshot')
            if audit.atom is not None and (audit.atom.id != matched.requirement_id
                    or scored.category != audit.atom.category or matched.children or audit.expression_type != 'ATOM'):
                raise ValueError('Atomic explanation identity/category differs from match/score')
            primary = audit.primary_candidate_mention_id
            for key, actual in (('primary_candidate_mention_id', primary), ('assertion', audit.assertions.get(primary)),
                                ('authority', audit.authorities.get(primary)), ('matching_status', matched.status.value)):
                if key in scored.inputs and scored.inputs[key] != actual:
                    raise ValueError('Score audit belongs to another matching decision')
            evidence_ids = grounding.validate(matched, audit)
            item = RequirementExplanation(requirement_id=matched.requirement_id, path=path,
                evidence_ids=evidence_ids, candidate_fact_ids=sorted(matched.candidate_fact_ids), confidence=matched.confidence,
                metadata={'matching_status': matched.status.value, 'assertion': audit.assertions.get(primary),
                    'authority': audit.authorities.get(primary), 'primary_candidate_mention_id': primary,
                    'assertions': dict(audit.assertions), 'authorities': dict(audit.authorities),
                    'language_comparisons': audit.language_comparisons,
                    'matching_warnings': list(audit.warnings), 'expression_type': audit.expression_type})
            concept = self._render(item, matched, audit, mentions, grounding, matching)
            if audit.expression_type == 'AT_LEAST_N':
                count, minimum = scored.inputs.get('satisfied_count', 0), scored.inputs.get('min_count', 0)
                names = [label(grounding.mentions.get(identifier)) for identifier in
                    scored.inputs.get('counted_candidate_mention_ids', [])]
                item.metadata.update(required_concept=f'Ít nhất {minimum} nền tảng cơ sở dữ liệu',
                    counted_concepts=[name for name in names if name])
                item.text = f'Đã xác nhận {count}/{minimum} nền tảng cơ sở dữ liệu khác nhau.'
                item.template_key = 'COUNTED_TECHNICAL_OPTIONS'
                item.diagnostics = [code for code in item.diagnostics if code != 'EXPRESSION_WORDING_UNDEFINED']
            if audit.semantic_similarity is not None:
                item.metadata.update(semantic_similarity=audit.semantic_similarity,
                    semantic_model=audit.semantic_model, semantic_threshold=audit.semantic_threshold,
                    semantic_factor=scored.inputs.get('semantic_factor'),
                    evidence_factor=str(scored.evidence_factor), final_score=str(scored.score))
            outputs.append(item)
            question = build_question(item, matched, audit, concept)
            if question is not None:
                questions.setdefault(question.requirement_id, question)
            if len(matched.children) != len(scored.children):
                raise ValueError('Explanation expression children mismatch')
            for i, (child_match, child_score) in enumerate(zip(matched.children, scored.children)):
                if child_score.path != f'{path}/{i}':
                    raise ValueError('Incorrect expression child path')
                walk(child_match, child_score)
            winner_path = scored.inputs.get('winning_child_path')
            if winner_path is not None:
                winner = next((child for child in scored.children if child.path == winner_path), None)
                from app.services.qualification_choice import approved_choice,POLICY as qualification_policy
                expr=next((c.expression for c in jd.requirement_clauses if 'clause:'+c.id==path),None)
                qualification=(scored.inputs.get('qualification_choice_policy')==qualification_policy and scored.category=='experience'
                    and expr is not None and approved_choice(expr,atoms,mentions))
                if winner is None or audit.expression_type not in ('ANY_OF', 'OPEN_ANY_OF') or winner.score != scored.score or (winner.category != scored.category and not qualification):
                    raise ValueError('Invalid winning alternative provenance')
                winner_item = next(row for row in outputs if row.path == winner_path)
                item.evidence_ids = list(winner_item.evidence_ids)
                item.candidate_fact_ids = list(winner_item.candidate_fact_ids)
                item.metadata.update(winning_child=winner.requirement_id, winning_child_path=winner_path,
                    winning_category=winner.category.value, winning_child_score=str(winner.score),
                    winning_scoring_inputs=dict(winner.inputs))
                item.text = winner_item.text
                item.template_key = 'WINNING_ALTERNATIVE'
                if qualification:
                    item.metadata.update(qualification_choice_policy=qualification_policy,scoring_category='experience')
                    item.text=(item.text or 'Lấy điểm nhánh đáp ứng cao nhất.')+' Tiêu chí lựa chọn được tính một lần trong nhóm Kinh nghiệm.'
                item.diagnostics = [code for code in item.diagnostics if code != 'EXPRESSION_WORDING_UNDEFINED']

        if len(scores.requirement_scores) != len(matching.requirement_matches):
            raise ValueError('Explanation root match/score count mismatch')
        for scored in sorted(scores.requirement_scores, key=lambda item: item.path):
            matched = matched_by_id.get(scored.requirement_id)
            if matched is None:
                raise ValueError('Score references unknown matched requirement')
            walk(matched, scored)
        if paths != set(matching.audit):
            raise ValueError('Orphan explanation audit')
        strengths, gaps, candidates, diagnostics = build_strengths_gaps(outputs, scores)
        versions = {field: getattr(matching, field) for field in fields}
        versions.update(active_scoring_config_version=scores.active_scoring_config_version,
            scorer_version=scores.scorer_version, explanation_version='explanation-v1.1.0')
        return ExplanationResult(requirement_explanations=outputs,
            evidence=[grounding.references[key] for key in sorted(grounding.references)],
            strengths=strengths, gaps=gaps, summary_candidates=candidates,
            interview_questions=[questions[key] for key in sorted(questions)], versions=versions, diagnostics=diagnostics)

    def _render(self, item, matched, audit, mentions, grounding, matching):
        atom, primary = audit.atom, audit.primary_candidate_mention_id
        if atom is None:
            item.diagnostics.append('EXPRESSION_WORDING_UNDEFINED')
            return None
        candidate = grounding.mentions.get(primary)
        target = mentions.get(atom.mention_ids[0]) if len(atom.mention_ids) == 1 else None
        concept = audit.candidate_concept_label or label(candidate)
        required = audit.required_concept_label or label(target)
        item.metadata.update(required_concept=required, candidate_concept=concept)
        from app.services.qualification_choice import unquantified_alternative
        if unquantified_alternative(atom) and 'POSITIVE_PROFESSIONAL_EXPERIENCE_V1' in audit.warnings:
            item.text=('Có chứng cứ công việc đáp ứng nhánh kinh nghiệm theo chính sách đã chọn; JD không nêu số năm.'
                if matched.status=='SATISFIED' else 'Chưa có chứng cứ công việc đáp ứng nhánh kinh nghiệm; không tự suy ra từ Skills hoặc dự án.')
            item.template_key='UNQUANTIFIED_EXPERIENCE_PRESENCE'
            item.metadata['experience_presence_policy']='POSITIVE_PROFESSIONAL_EXPERIENCE_V1'
            return required
        if atom.category == 'experience' and atom.experience_constraint is not None:
            return self._experience(item, matched, audit, mentions, grounding, matching)
        from app.services.matching.role_skill_duration import verified_audit as verified_role_duration, policy_for as role_duration_policy
        if verified_role_duration(audit):
            area={'Software Development':'phát triển phần mềm','Frontend Development':'phát triển frontend',
                  'Backend Development':'phát triển backend','Mobile Application Development':'phát triển ứng dụng di động'}[audit.required_concept_label]
            item.text=(f'Ghi nhận {templates.number(audit.temporal.known_months)} tháng {area} '
                'từ các công việc có ngày tháng ở vai trò Developer thuộc phạm vi đã được chấp thuận. '
                'Các khoảng thời gian trùng nhau chỉ được tính một lần.')
            item.template_key=('VERIFIED_DEVELOPER_SOFTWARE_DURATION' if audit.required_concept_label=='Software Development'
                               else 'VERIFIED_DEVELOPER_ROLE_DURATION')
            item.metadata.update(role_skill_duration_policy=role_duration_policy(audit.required_concept_label),
                employment_ids=[f.employment_id for f in audit.temporal.employments if f.disposition=='INCLUDED'],
                duration_segments=[s.model_dump(mode='json') for s in audit.temporal.segments])
            return required
        if matched.status in ('MISSING', 'UNKNOWN'):
            if required:
                item.text = (f'Chưa tìm thấy minh chứng đáp ứng {required} trong CV.' if matched.status == 'MISSING'
                    else f'Chưa đủ căn cứ xác định mức đáp ứng {required}.')
                item.template_key = matched.status.value
            else:
                item.diagnostics.append(matched.status.value + '_WORDING_UNDEFINED')
            return required or concept
        if not item.evidence_ids:
            item.diagnostics.append('EXPLANATION_EVIDENCE_MISSING')
            return None
        if atom.category == 'language':
            self._language(item, matched, audit, matching)
            return required
        assertion, authority = audit.assertions.get(primary), audit.authorities.get(primary)
        if atom.category not in ('technical', 'soft_skill'):
            if required and matched.status == 'SATISFIED':
                item.text, item.template_key = f'CV đáp ứng yêu cầu {required}.', 'CATEGORY_SATISFIED'
        elif assertion == 'LEARNING' and concept:
            item.text, item.template_key = templates.LEARNING.format(concept=concept), 'LEARNING'
        elif authority in ('EXACT', 'ALIAS') and assertion == 'USED' and concept:
            source = grounding.primary_source(matched, primary)
            item.metadata['primary_source_kind'] = source
            if source == 'EMPLOYMENT':
                item.text, item.template_key = templates.EXACT_USED_EMPLOYMENT.format(concept=concept), 'EXACT_USED_EMPLOYMENT'
            elif source == 'PROJECT':
                item.text, item.template_key = f'Ứng viên có minh chứng sử dụng {concept} trong dự án.', 'EXACT_USED_PROJECT'
            else:
                item.diagnostics.append('PROJECT_USED_WORDING_UNDEFINED' if source == 'PROJECT' else 'PRIMARY_SOURCE_UNRESOLVED')
        elif authority in ('EXACT', 'ALIAS') and assertion == 'STATED' and concept:
            item.text, item.template_key = f'CV liệt kê {concept}; chưa có minh chứng sử dụng cụ thể.', 'STATED'
        elif authority == 'GROUP':
            item.metadata['group_label'] = audit.matched_group_label
            from app.services.software_classes import TOOL_CLASSES,POLICY
            if (required in TOOL_CLASSES and atom.qualifier=='GENERIC_CAPABILITY'
                    and audit.taxonomy_relation_type=='GROUP_MEMBERSHIP' and assertion in ('USED','STATED')):
                purpose=audit.taxonomy_relation_direction=='SOURCE_TOOL_PURPOSE'
                item.text=(f'Chứng cứ CV mô tả công cụ được dùng đúng mục đích của loại {required}.' if purpose else
                           f'CV có chứng cứ về {concept}; phân loại đã được kiểm chứng cho phép đối chiếu với loại {required}.')
                if assertion=='STATED':item.text+=' Đây là khai báo trong CV, chưa phải minh chứng sử dụng cụ thể.'
                item.template_key='SOFTWARE_PURPOSE_SOURCE' if purpose else 'SOFTWARE_CLASS_MEMBERSHIP'
                item.metadata.update(software_class_policy=POLICY,software_class_proof=audit.taxonomy_relation_direction)
            elif assertion == 'USED' and grounding.primary_source(matched, primary) == 'EMPLOYMENT' and required and concept and audit.matched_group_label:
                if audit.taxonomy_relation_type == 'RELATED_TO':
                    item.text = f'Không tìm thấy minh chứng trực tiếp về {required}. CV có minh chứng sử dụng {concept}; taxonomy xác định quan hệ liên quan trực tiếp giữa hai kỹ năng.'
                    item.template_key = 'DIRECT_RELATED'
                else:
                    item.text = templates.SAME_GROUP.format(required=required, candidate=concept, group=audit.matched_group_label)
                    item.template_key = 'SAME_GROUP'
            else:
                item.diagnostics.append('SAME_GROUP_WORDING_METADATA_INSUFFICIENT')
        elif authority == 'SEMANTIC' and matched.status == 'PARTIAL' and assertion in ('USED', 'STATED'):
            item.text, item.template_key = templates.SEMANTIC_PARTIAL, 'SEMANTIC_PARTIAL'
        else:
            item.diagnostics.append('ASSERTION_WORDING_UNDEFINED')
        return concept if assertion in ('LEARNING', 'STATED') else required or concept

    def _experience(self, item, matched, audit, mentions, grounding, matching):
        constraint, temporal = audit.atom.experience_constraint, audit.temporal
        if constraint is None or temporal is None:
            item.diagnostics.append('TEMPORAL_EXPLANATION_METADATA_MISSING')
            return None
        if temporal.requirement != constraint or temporal.taxonomy_version != matching.taxonomy_version or temporal.reference_date != matching.reference_date:
            raise ValueError('Temporal explanation snapshot differs from matching')
        for fact in temporal.employments:
            source = grounding.facts.get(fact.employment_id)
            if fact.employment_id not in grounding.employment_ids or source is None:
                raise ValueError('Temporal employment reference is not in CV snapshot')
            if fact.role_mention_id != source.role_mention_id or fact.industry_mention_id != source.industry_mention_id:
                raise ValueError('Temporal role/industry references differ from CV snapshot')
            if any(evidence_key(ev) not in {evidence_key(e) for e in source.evidence} for ev in fact.evidence):
                raise ValueError('Temporal evidence differs from employment snapshot')
            if fact.disposition != 'EXCLUDED' and fact.employment_id not in matched.candidate_fact_ids:
                raise ValueError('Temporal employment missing from matching references')
        item.metadata['temporal'] = temporal.model_dump(mode='json')
        role = label(mentions.get(constraint.role_mention_id))
        industry = label(mentions.get(constraint.industry_mention_id))
        if 'CROSS_EMPLOYMENT_ROLE_INDUSTRY' in audit.warnings:
            if role and industry and len(set(matched.candidate_fact_ids) & grounding.employment_ids) >= 2 and item.evidence_ids:
                item.text = templates.CROSS_EMPLOYMENT.format(role=role, industry=industry)
                item.template_key = 'CROSS_EMPLOYMENT'
                return role
            item.diagnostics.append('CROSS_EMPLOYMENT_METADATA_INSUFFICIENT')
        if matched.status in ('MISSING', 'UNKNOWN'):
            item.diagnostics.append(matched.status.value + '_WORDING_UNDEFINED')
            return role
        included = [fact for fact in temporal.employments if fact.disposition == 'INCLUDED']
        minimum = constraint.duration
        breakdown = matched.experience_breakdown
        # Only render the single exact-role case. Do not sum per-job durations
        # to fabricate a per-role union when overlaps have already been resolved.
        if (role and industry is None and temporal.complete and breakdown is not None
            and breakdown.relevant_years is not None and item.evidence_ids and included
            and minimum.comparator == 'GTE' and minimum.unit in ('year', 'years')
            and all(f.role_relevance.authority in ('EXACT_ALIAS', 'EXPLICIT_ROLE_BRANCH', 'SOURCE_TITLE_LITERAL') and f.role_relevance.factor == 1 for f in included)):
            item.text = templates.EXPERIENCE.format(
                components=templates.number(breakdown.relevant_years, at_least_one_decimal=True) + ' năm ' + role,
                required=templates.number(minimum.value, at_least_one_decimal=True))
            item.template_key = 'EXPERIENCE'
        else:
            item.diagnostics.append('TEMPORAL_PROSE_REQUIRES_RESOLVED_ROLE_BREAKDOWN')
        return role

    def _language(self, item, matched, audit, matching):
        primary = audit.primary_candidate_mention_id
        comparisons = [detail for detail in audit.language_comparisons if detail.get('candidate_mention_id') == primary]
        if not comparisons and len(audit.language_comparisons) == 1 and len(matched.candidate_mention_ids) == 1:
            comparisons = audit.language_comparisons  # unambiguous older snapshot
        item.metadata['language_comparisons'] = audit.language_comparisons
        if len(comparisons) != 1:
            item.diagnostics.append('PRIMARY_LANGUAGE_COMPARISON_UNRESOLVED')
            return
        detail = comparisons[0]
        keys = ('source_test', 'source_score', 'candidate_cefr', 'required_test', 'required_score', 'required_cefr', 'conversion_version')
        if any(detail.get(key) is None for key in keys):
            item.diagnostics.append('LANGUAGE_CONVERSION_WORDING_METADATA_MISSING')
            return
        if detail['conversion_version'] != matching.language_conversion_version:
            raise ValueError('Language conversion version mismatch')
        item.text = templates.LANGUAGE_CONVERSION.format(**(detail | {
            'source_score': templates.number(detail['source_score']),
            'required_score': templates.number(detail['required_score'], at_least_one_decimal=True)}))
        item.template_key = 'LANGUAGE_CONVERSION'
        item.diagnostics.append('REQUIRED_TEST_ABSENCE_NOT_RECORDED')
