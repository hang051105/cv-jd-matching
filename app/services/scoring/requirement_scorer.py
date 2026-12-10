"""Category-specific policies only. Missing business formulas stay unresolved."""
from decimal import Decimal

from .models import RequirementScoreDraft


def decimal(value):
    return Decimal(str(value))


def score_atom(match, audit, config, *, path, entity_type=None, equivalent_context=False):
    atom = audit.atom
    result = RequirementScoreDraft(requirement_id=match.requirement_id, path=path,
        category=atom.category, inputs={'matching_status': match.status.value,
        'matching_warnings': list(audit.warnings), 'qualifier': atom.qualifier.value})
    primary = audit.primary_candidate_mention_id
    assertion = audit.assertions.get(primary)
    authority = audit.authorities.get(primary)
    result.inputs.update(primary_candidate_mention_id=primary, assertion=assertion, authority=authority)
    if atom.unsupported_scope is not None:
        result.diagnostics.append('UNSUPPORTED_SCORING_SCOPE')
        return result
    if atom.numeric_constraint is not None and atom.category != 'language':
        result.diagnostics.append('UNSUPPORTED_SCORING_CONSTRAINT')
        return result
    if atom.category == 'experience':
        if atom.experience_constraint is None:
            from app.services.qualification_choice import unquantified_alternative
            if unquantified_alternative(atom) and 'POSITIVE_PROFESSIONAL_EXPERIENCE_V1' in audit.warnings:
                result.score=Decimal(1) if match.status=='SATISFIED' and match.candidate_fact_ids else Decimal(0)
                result.inputs['experience_presence_policy']='POSITIVE_PROFESSIONAL_EXPERIENCE_V1'
                return result
            if match.status == 'MISSING':
                result.score = Decimal(0)
            elif match.status == 'SATISFIED' and authority in ('EXACT', 'ALIAS'):
                result.score = Decimal(1)
            else:
                result.diagnostics.append('EXPERIENCE_CONTEXT_UNRESOLVED')
            return result
        return score_experience(result, atom, audit, config)
    if atom.qualifier == 'GENERIC_CAPABILITY' and atom.resolution_status not in ('RECRUITER_CONFIRMED_CUSTOM', 'RESOLVED'):
        result.diagnostics.append('QUALIFIER_SCORING_UNDEFINED')
        return result
    if atom.category in ('technical', 'soft_skill'):
        soft = atom.category == 'soft_skill'
        if assertion == 'NEGATED':
            result.evidence_factor = Decimal(0)
            result.score = Decimal(0)
            return result
        if primary is None and match.status == 'MISSING':
            result.score = Decimal(0)
            return result
        from app.services.software_classes import verified_class_audit
        from app.services.matching.role_skill_duration import verified_audit as verified_role_duration, policy_for as role_duration_policy
        from app.services.matching.role_skill_duration import verified_mobile_floor
        if verified_mobile_floor(audit):
            from app.services.duration_assumptions import apply_floor
            apply_floor(result, atom.skill_duration, audit, config, base_score=decimal(config.evidence_weights.used))
            return result
        role_duration=verified_role_duration(audit)
        if atom.skill_duration is not None and authority not in ('EXACT','ALIAS') and not verified_class_audit(audit) and not role_duration:
            result.diagnostics.append('SKILL_DURATION_REQUIRES_EXACT_ALIAS')
            return result
        from app.services.duration_assumptions import assumed_months
        if (atom.skill_duration is not None and 'DURATION_NOT_VERIFIED' in audit.warnings
                and assumed_months(audit,atom.skill_duration) is None):
            result.diagnostics.append('DURATION_NOT_VERIFIED')
            return result
        if 'TYPED_SOURCE_LITERAL_V1' in audit.warnings:
            result.inputs['source_literal_policy']='TYPED_SOURCE_LITERAL_V1'
            result.inputs['source_literal_proof']=list(audit.taxonomy_relation_path)
        if 'SOURCE_PREDICATE_OBJECT_V1' in audit.warnings:
            result.inputs['source_predicate_policy']='SOURCE_PREDICATE_OBJECT_V1'
            result.inputs['source_predicate_proof']=list(audit.taxonomy_relation_path)
        factors = {'USED': config.evidence_weights.used,
            'STATED': config.evidence_weights.stated_soft_skill if soft else config.evidence_weights.stated_technical,
            'LEARNING': config.evidence_weights.learning, 'ASPIRATIONAL': config.evidence_weights.aspirational}
        # UNKNOWN may mean that USED has no trustworthy owning fact. Do not
        # promote an untrusted assertion merely because its label is present.
        if match.status == 'UNKNOWN' or assertion not in factors and not role_duration:
            result.diagnostics.append('SKILL_EVIDENCE_UNRESOLVED')
            return result
        result.evidence_factor = decimal(config.evidence_weights.used if role_duration else factors[assertion])
        if role_duration:result.inputs['evidence_origin']='VERIFIED_DATED_EMPLOYMENT_ROLE'
        cw = config.concept_weights
        if (not soft and atom.qualifier in ('NORMAL', 'EXAMPLE', 'EQUIVALENT_ALLOWED') and authority == 'GROUP'
                and audit.taxonomy_relation_type in ('SAME_GROUP', 'RELATED_TO', 'PARENT_OF')):
            # Small, explicitly capped partial credit is not proof of named
            # technology proficiency. Group-only evidence is weaker than a
            # curated direct association or a broader technology family.
            cap = cw.same_group_specific if audit.taxonomy_relation_type == 'SAME_GROUP' else cw.direct_related_specific
            result.concept_factor = min(decimal(cap), decimal(cw.group_specific))
            result.score = result.evidence_factor * result.concept_factor
            result.inputs.update(specific_technology_policy='CAPPED_RELATED_EVIDENCE_V1',
                                 relation_type=audit.taxonomy_relation_type, partial_credit_cap=str(cap))
            result.diagnostics.append('SPECIFIC_TECHNOLOGY_PARTIAL_CREDIT_ONLY')
            from app.services.matching.skill_duration import apply_skill_duration
            return apply_skill_duration(result,atom,audit,config)
        if (not soft and atom.qualifier == 'GENERIC_CAPABILITY' and authority == 'GROUP'
                and audit.taxonomy_relation_type == 'GROUP_MEMBERSHIP'
                and 'EXPLICIT_TECHNOLOGY_GROUP_MEMBERSHIP' in audit.warnings):
            result.concept_factor = Decimal(1)
            result.inputs['group_requirement_policy'] = 'EXPLICIT_CLASSIFICATION_MEMBERSHIP_V1'
            from app.services.software_classes import TOOL_CLASSES,POLICY
            if audit.required_concept_label in TOOL_CLASSES:
                result.inputs.update(software_class_policy=POLICY,
                    software_class_proof='LOCAL_TOOL_TASK_SOURCE' if audit.taxonomy_relation_direction=='SOURCE_TOOL_PURPOSE' else 'TAXONOMY_DIRECTIONAL_MEMBERSHIP',
                    software_class_root=audit.required_concept_label)
        elif (not soft and authority == 'GROUP' and assertion == 'USED'
                and atom.qualifier in ('NORMAL','GENERIC_CAPABILITY')
                and atom.skill_duration is None and atom.numeric_constraint is None
                and atom.experience_constraint is None and not atom.unsupported_scope
                and audit.taxonomy_relation_type == 'JD_EXAMPLE'
                and audit.taxonomy_relation_direction == 'JD_SOURCE_EXAMPLE'
                and len(audit.taxonomy_relation_path) == 2
                and audit.taxonomy_relation_path[0] in atom.mention_ids
                and match.candidate_fact_ids
                and 'JD_SOURCE_EXAMPLE_LOCAL_USAGE_V1' in audit.warnings):
            result.concept_factor = Decimal(1)
            result.inputs['source_example_policy'] = 'JD_SOURCE_EXAMPLE_LOCAL_USAGE_V1'
            result.inputs['source_example_mentions'] = list(audit.taxonomy_relation_path)
        elif role_duration:
            result.concept_factor=decimal(cw.exact)
            result.inputs.update(role_skill_duration_policy=role_duration_policy(audit.required_concept_label),
                                 role_skill_duration_proof=list(audit.taxonomy_relation_path))
        elif authority in ('EXACT', 'ALIAS'):
            result.concept_factor = decimal(getattr(cw, authority.lower()))
        elif authority in ('GROUP', 'SEMANTIC'):
            if authority == 'SEMANTIC' and audit.semantic_similarity is not None and audit.semantic_threshold is not None:
                from .semantic import semantic_similarity_to_factor
                result.concept_factor = semantic_similarity_to_factor(audit.semantic_similarity,
                    audit.semantic_threshold, 0, cw.semantic_specific_max)
                result.inputs.update(semantic_policy='THRESHOLDED_COSINE_EVIDENCE_V3',
                    semantic_minimum_factor='0',
                    semantic_maximum_factor=str(cw.semantic_specific_max),
                    semantic_similarity=audit.semantic_similarity, semantic_factor=str(result.concept_factor),
                    semantic_model=audit.semantic_model, semantic_threshold=audit.semantic_threshold)
                if atom.resolution_status == 'RECRUITER_CONFIRMED_CUSTOM':
                    result.inputs['custom_policy'] = 'THRESHOLDED_COSINE_V3'
            elif authority == 'SEMANTIC' and atom.resolution_status == 'RECRUITER_CONFIRMED_CUSTOM':
                # Historical providers return a label without numeric similarity.
                equivalent = (equivalent_context or atom.qualifier == 'EQUIVALENT_ALLOWED') and not soft and audit.primary_equivalent
                cap = decimal(cw.semantic_specific_max)
                result.concept_factor = min(decimal(cw.semantic_equivalent), cap) if equivalent else cap
                result.inputs['custom_policy'] = 'CONFIRMED_SURFACE_V1'
            elif (equivalent_context or atom.qualifier == 'EQUIVALENT_ALLOWED') and not soft:
                # Phase 8 does not retain Link.equivalent on MatchAudit. A
                # satisfied result confirms equivalence, PARTIAL does not say
                # whether the relation or the assertion caused the shortfall.
                if match.status == 'SATISFIED':
                    result.concept_factor = decimal(cw.group_equivalent) if authority=='GROUP' else min(decimal(cw.semantic_equivalent),decimal(cw.semantic_specific_max))
                else:
                    result.diagnostics.append('EQUIVALENCE_METADATA_MISSING')
            elif authority == 'GROUP':
                result.concept_factor = decimal(cw.group_specific)
            else:
                result.concept_factor_cap = decimal(cw.semantic_specific_max)
                result.diagnostics.append('SEMANTIC_SPECIFIC_FORMULA_UNDEFINED')
        else:
            result.diagnostics.append('CONCEPT_AUTHORITY_UNRESOLVED')
        if result.evidence_factor is not None and result.concept_factor is not None:
            result.score = result.evidence_factor * result.concept_factor
        from app.services.matching.skill_duration import apply_skill_duration
        return apply_skill_duration(result,atom,audit,config)
    if atom.category == 'certification':
        if 'CERTIFICATION_ASSERTION_CONFLICT' in audit.warnings:
            result.diagnostics.append('CERTIFICATION_ASSERTION_CONFLICT')
        elif primary is None and match.status == 'MISSING':
            result.score = Decimal(0)
        elif assertion in ('OBTAINED', 'PREPARING') and authority in ('EXACT', 'ALIAS', 'GROUP', 'SEMANTIC'):
            kind = 'exact' if authority in ('EXACT', 'ALIAS') else 'related'
            result.score = decimal(getattr(config.certification_weights, kind + '_' + assertion.lower()))
            result.inputs['certification_factor'] = str(result.score)
        else:
            result.diagnostics.append('CERTIFICATION_SCORING_UNRESOLVED')
        return result
    if atom.category == 'education':
        result.education_component = {'DEGREE': 'degree', 'MAJOR': 'major'}.get(entity_type)
        if result.education_component is None:
            result.diagnostics.append('EDUCATION_ENTITY_TYPE_MISSING')
        elif match.status == 'MISSING':
            result.score = Decimal(0)
        elif match.status == 'SATISFIED' and authority in (
                ('EXACT', 'ALIAS', 'ORDINAL') if entity_type == 'DEGREE' else ('EXACT', 'ALIAS', 'GROUP', 'SEMANTIC')):
            # These are the frozen category-specific ordinal/major decisions,
            # not a global status-to-score conversion.
            result.score = Decimal(1)
        elif match.status == 'PARTIAL' and 'EDUCATION_STUDYING_UNKNOWN_YEAR_V1' in audit.warnings:
            result.score = decimal(config.education_weights.studying_unknown_year)
            result.inputs['education_studying_factor'] = str(result.score)
        else:
            result.diagnostics.append('EDUCATION_SCORING_UNRESOLVED')
        return result
    if atom.category == 'language':
        result.inputs['language_comparisons'] = [dict(item) for item in audit.language_comparisons]
        if match.status == 'SATISFIED' and audit.language_comparisons:
            result.score = Decimal(1)
        elif match.status == 'MISSING':
            result.score = Decimal(0)
        elif 'TRUSTED_LANGUAGE_CONVERSION_UNAVAILABLE' in audit.warnings:
            result.diagnostics.append('LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE')
        elif any(item.get('conversion_failure') for item in audit.language_comparisons):
            result.diagnostics.extend(sorted({item['conversion_failure'] for item in audit.language_comparisons if item.get('conversion_failure')}))
        elif any(
                item.get('candidate_cefr') is None or item.get('required_cefr') is None
                for item in audit.language_comparisons if item.get('method') not in ('SAME_TEST', 'LANGUAGE_PRESENCE')):
            result.diagnostics.append('LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE')
        elif match.status == 'UNKNOWN' and 'NUMERIC_LANGUAGE_EVIDENCE_MISSING' in audit.warnings:
            result.score = Decimal(0)
        else:
            result.diagnostics.append('LANGUAGE_SCORING_UNRESOLVED')
        return result
    result.diagnostics.append('CATEGORY_SCORING_UNDEFINED')
    return result


def score_experience(result, atom, audit, config):
    from app.services.duration_assumptions import assumed_months,apply_floor
    constraint=atom.experience_constraint
    if constraint and assumed_months(audit,constraint.duration) is not None:
        temporal=audit.temporal
        if temporal is None or temporal.requirement!=constraint:raise ValueError('Assumed experience scope differs from matching metadata')
        if temporal.role_weights!=config.role_weights:
            result.diagnostics.append('ROLE_WEIGHTS_CHANGED_REQUIRES_LIFECYCLE_POLICY');return result
        if audit.industry_temporal is None and apply_floor(result,constraint.duration,audit,config,base_score=Decimal(1)):
            return result
    if 'ROLE_DURATION_CLAIM_UNVERIFIED' in audit.warnings:
        result.diagnostics.append('ROLE_DURATION_CLAIM_UNVERIFIED')
        return result
    temporal = audit.temporal
    if temporal is None or atom.experience_constraint is None:
        result.diagnostics.append('TEMPORAL_METADATA_MISSING')
        return result
    if (not temporal.complete and temporal.known_months == 0 and temporal.employments
            and not any(f.disposition == 'INCLUDED' for f in temporal.employments)
            and any(f.disposition == 'UNRESOLVED' and (f.start_date is None or f.end_date is None)
                    for f in temporal.employments)):
        # A role with no usable dates supplies no measured duration, rather
        # than a measured zero. Runtime can report a separate evidence floor.
        result.inputs['candidate_dates_missing'] = True
        result.diagnostics.append('KNOWN_EXPERIENCE_DURATION_UNAVAILABLE')
        return result
    duration_warnings = temporal.warnings if not temporal.employments else [
        code for fact in temporal.employments if fact.disposition == 'UNRESOLVED'
        for code in fact.interval.warnings]
    if {'MIXED_DATE_PRECISION_UNDEFINED', 'PRESENT_PARTIAL_YEAR_UNDEFINED'}.intersection(duration_warnings):
        result.diagnostics.append('KNOWN_EXPERIENCE_DURATION_UNAVAILABLE')
        return result
    if 'SEMANTIC_UNAVAILABLE' in temporal.warnings:
        result.diagnostics.append('TEMPORAL_ROLE_PROVIDER_UNAVAILABLE')
        return result
    if temporal.requirement != atom.experience_constraint:
        raise ValueError('Temporal requirement differs from scoring requirement')
    if temporal.role_weights != config.role_weights:
        result.diagnostics.append('ROLE_WEIGHTS_CHANGED_REQUIRES_LIFECYCLE_POLICY')
        return result
    duration = atom.experience_constraint.duration
    unit = (duration.unit or '').casefold()
    required = decimal(duration.value) * (12 if unit in ('year', 'years') else 1)
    value = temporal.known_months if unit in ('year', 'years', 'month', 'months') else None
    if value is not None and duration.comparator in ('GT', 'GTE') and getattr(temporal, 'role_credit_tiers', None):
        from app.services.role_credit import credited_months
        value = credited_months(temporal, required)
        result.inputs['role_credit_policy'] = temporal.role_credit_tiers['policy']
    result.inputs.update(relevant_duration=str(value) if value is not None else None, required_duration=str(required), source_constraint=duration.model_dump(mode='json'),
        known_duration=str(value) if value is not None else None, temporal_complete=temporal.complete, role_weights=temporal.role_weights.model_dump(), temporal_version=temporal.engine_version)
    if unit not in ('year', 'years', 'month', 'months'):
        result.diagnostics.append('EXPERIENCE_UNIT_UNSUPPORTED')
    elif value is None:
        result.diagnostics.append('KNOWN_EXPERIENCE_DURATION_UNAVAILABLE')
    elif value < 0 or required < 0:
        raise ValueError('Experience duration must be nonnegative')
    elif duration.comparator not in ('GTE', 'GT', 'BETWEEN', 'LT', 'LTE'):
        result.diagnostics.append('EXPERIENCE_COMPARATOR_SCORING_UNDEFINED')
    elif duration.comparator in ('LT', 'LTE', 'BETWEEN'):
        # User-approved hard maximum. A known subtotal can prove a cap
        # violation; it cannot prove eligibility when relevant dates are partial.
        cap = decimal(duration.upper_value) * (12 if unit in ('year', 'years') else 1) if duration.comparator == 'BETWEEN' else required
        result.inputs.update(experience_bound_policy='HARD_CAP_V1', maximum_duration=str(cap))
        over = value >= cap if duration.comparator == 'LT' else value > cap
        lower_bound = not temporal.complete or any(f.disposition == 'INCLUDED' and f.interval.bound_kind == 'LOWER_BOUND' for f in temporal.employments)
        if over:
            result.score = Decimal(0)
            result.diagnostics.append('EXPERIENCE_UPPER_BOUND_EXCEEDED')
            return result
        if lower_bound:
            result.diagnostics.append('EXPERIENCE_UPPER_BOUND_NOT_VERIFIED')
            return result
        result.score = min(Decimal(1), value / required) if required > 0 and duration.comparator == 'BETWEEN' else Decimal(1)
    elif required == 0 and duration.comparator == 'GTE':
        result.score = Decimal(1)
        result.inputs['experience_bound_policy'] = 'ZERO_MINIMUM_V1'
    elif required == 0 and duration.comparator == 'GT':
        result.score = Decimal(1) if value > 0 else decimal(config.special_rules.strict_gt_boundary_score)
    elif duration.comparator == 'GT' and value == required:
        result.score = decimal(config.special_rules.strict_gt_boundary_score)
    elif value >= required:
        result.score = Decimal(1)
    elif required > 0:
        result.score = value / required
    else:
        result.diagnostics.append('EXPERIENCE_DENOMINATOR_UNDEFINED')
    if result.score is not None and audit.industry_temporal is not None:
        scoped = audit.industry_temporal
        if scoped.requirement != atom.experience_constraint or scoped.role_weights != config.role_weights:
            raise ValueError('Industry experience snapshot differs from requirement')
        months = scoped.known_months
        if duration.comparator in ('LT', 'LTE', 'BETWEEN'):
            cap = decimal(duration.upper_value) * (12 if unit in ('year', 'years') else 1) if duration.comparator == 'BETWEEN' else required
            if months is None or not scoped.complete or any(f.disposition == 'INCLUDED' and f.interval.bound_kind == 'LOWER_BOUND' for f in scoped.employments):
                result.score = None
                result.diagnostics.append('EXPERIENCE_UPPER_BOUND_NOT_VERIFIED')
                return result
            if (months >= cap if duration.comparator == 'LT' else months > cap):
                result.score = Decimal(0)
                result.diagnostics.append('EXPERIENCE_UPPER_BOUND_EXCEEDED')
                return result
            industry_score = min(Decimal(1), months / required) if duration.comparator == 'BETWEEN' and required > 0 else Decimal(1)
        else:
            industry_score = min(Decimal(1), max(Decimal(0), months / required)) if months is not None and required > 0 else Decimal(1) if months is not None and required == 0 else Decimal(0)
        if duration.comparator == 'GT' and months == required:
            industry_score = decimal(config.special_rules.strict_gt_boundary_score)
        role_score = result.score
        role_weight = decimal(config.special_rules.experience_role_duration_weight)
        industry_weight = decimal(config.special_rules.experience_industry_weight)
        result.score = role_weight * role_score + industry_weight * industry_score
        result.inputs['experience_components'] = dict(role_duration_score=str(role_score), industry_score=str(industry_score),
            role_duration_weight=str(role_weight), industry_weight=str(industry_weight),
            role_known_months=str(temporal.known_months), industry_known_months=str(months) if months is not None else None,
            industry_complete=scoped.complete, industry_status='VERIFIED' if industry_score > 0 else 'NOT_VERIFIED')
    return result
