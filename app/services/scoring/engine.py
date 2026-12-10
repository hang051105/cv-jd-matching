"""Score frozen structured matches; unresolved formulas never become zero."""
from decimal import localcontext

from app.domain.common import Category
from app.domain.requirement import JDExtractionResult, RequirementImportance
from app.domain.scoring import ScoringConfig
from app.services.matching.models import MatchingDraft
from .category_scorer import aggregate_categories, assign_choice_winner, final_score_from_categories, weighted_requirements, expression_score
from .models import RequirementScoreDraft, ScoringDraft
from .requirement_scorer import decimal, score_atom


class ScoringEngine:
    def score(self, matching: MatchingDraft, config: ScoringConfig, *, config_version: str,
              jd_metadata: JDExtractionResult | None = None,
              importance_overrides: dict[str, RequirementImportance | str] | None = None) -> ScoringDraft:
        # Revalidate because Pydantic inputs can have been mutated after creation.
        matching = MatchingDraft.model_validate(matching.model_dump())
        config = ScoringConfig.model_validate(config.model_dump())
        if not isinstance(config_version, str) or not config_version.strip():
            raise ValueError('An explicit scoring config version is required')
        overrides = {key: RequirementImportance(value) for key, value in (importance_overrides or {}).items()}
        clauses = sorted(matching.requirement_clauses, key=lambda item: item.id)
        if len({c.id for c in clauses}) != len(clauses):
            raise ValueError('Duplicate requirement clause identity')
        if set(overrides) - {c.id for c in clauses}:
            raise ValueError('Importance override references unknown clause')
        entity_types = {}
        atom_categories = {}
        if jd_metadata is not None:
            jd = JDExtractionResult.model_validate(jd_metadata.model_dump())
            if jd.taxonomy_version != matching.taxonomy_version or jd.extractor_version != matching.jd_extractor_version:
                raise ValueError('JD metadata version differs from matching snapshot')
            if sorted(jd.requirement_clauses, key=lambda c: c.id) != clauses or jd.requirement_tree != matching.requirement_tree:
                raise ValueError('JD metadata differs from matching snapshot; use importance_overrides for rescoring')
            mentions = {m.id: m for m in jd.mentions}
            atoms = {a.id: a for a in jd.requirement_atoms}
            atom_categories = {a.id: a.category for a in jd.requirement_atoms}
            from app.services.experience_scope import mixed_experience_choice
            def guard_scope(node, path):
                if mixed_experience_choice(node, atoms, mentions) and path in matching.audit:
                    matching.audit[path].warnings.append('EXPERIENCE_SCOPE_CHOICE_INVALID')
                for i, child in enumerate(node.children):
                    guard_scope(child, f'{path}/{i}')
            for clause in clauses:
                guard_scope(clause.expression, 'clause:' + clause.id)
            for detail in matching.audit.values():
                if detail.atom is not None:
                    if atoms.get(detail.atom.id) != detail.atom:
                        raise ValueError('JD atom metadata differs from matching snapshot')
                    if len(detail.atom.mention_ids) == 1:
                        mention = mentions.get(detail.atom.mention_ids[0])
                        if mention is None:
                            raise ValueError('JD atom references absent mention')
                        entity_types[detail.atom.id] = mention.entity_type.value
        with localcontext() as context:
            context.prec = 34
            return self._score(matching, config, config_version, clauses, overrides, entity_types, atom_categories,jd_metadata)

    def _score(self, matching, config, version, clauses, overrides, entity_types, atom_categories,jd_metadata=None):
        visited = set()
        atom_paths = {}

        def evaluate(match, path, expression=None, equivalent=False):
            detail = matching.audit.get(path)
            if detail is None:
                raise ValueError('Missing Phase 8 audit at ' + path)
            visited.add(path)
            if expression is not None and detail.expression_type != expression.type.value:
                raise ValueError('Expression audit disagrees with requirement metadata')
            if detail.expression_type == 'ATOM':
                if detail.atom is None or detail.atom.id != match.requirement_id or match.children:
                    raise ValueError('Invalid atomic match contract')
                if expression is not None and expression.atom_id != detail.atom.id:
                    raise ValueError('Expression points to another matched atom')
                if detail.atom.id in atom_paths:
                    raise ValueError('Repeated atom would double-count a scoring unit')
                atom_paths[detail.atom.id] = path
                primary = detail.primary_candidate_mention_id
                if primary is not None and (primary not in match.candidate_mention_ids or primary not in detail.assertions or primary not in detail.authorities):
                    raise ValueError('Primary scoring evidence missing from match audit')
                if detail.temporal is not None and (detail.temporal.taxonomy_version != matching.taxonomy_version or detail.temporal.reference_date != matching.reference_date):
                    raise ValueError('Temporal metadata differs from matching context')
                return score_atom(match, detail, config, path=path,
                    entity_type=entity_types.get(detail.atom.id), equivalent_context=equivalent)
            result = RequirementScoreDraft(requirement_id=match.requirement_id, path=path)
            result.inputs['expression_type'] = detail.expression_type
            if detail.expression_type == 'AMBIGUOUS':
                # Unknown combination does not erase the known category, or
                # independently scorable siblings in an outer conjunction.
                def categories(node):
                    if node.type == 'ATOM':
                        return {atom_categories.get(node.atom_id)}
                    return {category for child in node.children for category in categories(child)}
                kinds = categories(expression) if expression is not None else set()
                if len(kinds) == 1 and None not in kinds:
                    result.category = next(iter(kinds))
                result.diagnostics.append('AMBIGUOUS_EXPRESSION_NOT_SCORABLE')
                return result
            if detail.expression_type == 'AT_LEAST_N':
                if expression is None or expression.min_count is None or match.children:
                    raise ValueError('Invalid AT_LEAST_N match contract')
                grouped=any(child.type!='ATOM' for child in expression.children)
                if grouped:
                    result.category=Category.TECHNICAL
                    if 'COUNT_SCOPE_UNSUPPORTED' in detail.warnings:
                        result.diagnostics.append('COUNT_SCOPE_UNSUPPORTED')
                        return result
                    if jd_metadata is None:raise ValueError('Grouped count requires source JD metadata')
                    from app.services.counted_fields import POLICY,field_groups
                    groups=field_groups(expression,{a.id:a for a in jd_metadata.requirement_atoms},
                                        {m.id:m for m in jd_metadata.mentions})
                    if not groups or POLICY not in detail.warnings:raise ValueError('Missing field-count policy proof')
                    by_group={g['id']:g for g in groups};seen_groups=set()
                    for row in detail.count_candidates:
                        gid=row.get('group_id');target=row.get('required_concept_id');basis=row.get('basis')
                        if gid not in by_group or gid in seen_groups:raise ValueError('Repeated or unknown counted field')
                        seen_groups.add(gid);group=by_group[gid]
                        if row['status']=='SATISFIED' and detail.authorities.get(row['mention_id']) not in ('EXACT','ALIAS','RECRUITER_SELECTED'):
                            raise ValueError('Field count needs an approved concept identity')
                        if basis=='DIRECT_FIELD':
                            if target not in group['heads']:raise ValueError('Count evidence is not a direct field head')
                        elif basis in ('JD_EXAMPLE_USED','JD_EXAMPLE_USAGE_UNVERIFIED'):
                            if target not in group['examples']:raise ValueError('Example belongs to another field')
                            assertion=detail.assertions.get(row['mention_id'])
                            if basis=='JD_EXAMPLE_USED':
                                if assertion!='USED' or not row.get('usage_fact_id') or row['usage_fact_id'] not in match.candidate_fact_ids:
                                    raise ValueError('Field example lacks locally owned USED evidence')
                            elif assertion not in ('USED','UNKNOWN') or row['status']!='UNKNOWN':
                                raise ValueError('Unverified field example cannot supply credit')
                        else:raise ValueError('Unknown field evidence policy')
                    result.inputs.update(count_unit='SOURCE_FIELD',count_policy=POLICY)
                rows = detail.count_candidates
                if len({row['concept_id'] for row in rows}) != len(rows) or (
                    {row['mention_id'] for row in rows} != set(match.candidate_mention_ids)):
                    raise ValueError('AT_LEAST_N candidate count is not distinct or does not match evidence')
                factors = {'USED': config.evidence_weights.used,
                    'STATED': config.evidence_weights.stated_technical,
                    'LEARNING': config.evidence_weights.learning,
                    'ASPIRATIONAL': config.evidence_weights.aspirational}
                values = []
                determinate=sum(row['status']!='UNKNOWN' and detail.assertions.get(row['mention_id']) in factors for row in rows)
                for row in rows:
                    assertion = detail.assertions.get(row['mention_id'])
                    if assertion not in factors or row['status'] == 'UNKNOWN':
                        if grouped and determinate>=expression.min_count:continue
                        result.diagnostics.append('SKILL_EVIDENCE_UNRESOLVED')
                        break
                    values.append(decimal(factors[assertion]))
                result.category = Category.TECHNICAL
                result.inputs.update(min_count=expression.min_count,
                    distinct_count=len(rows), satisfied_count=sum(row['status'] == 'SATISFIED' for row in rows),
                    counted_candidate_mention_ids=[row['mention_id'] for row in rows])
                if not grouped and atom_categories and any(atom_categories.get(child.atom_id) != Category.TECHNICAL
                        for child in expression.children):
                    raise ValueError('AT_LEAST_N supports technical concepts only')
                if not result.diagnostics:
                    result.score = sum(sorted(values, reverse=True)[:expression.min_count], decimal(0)) / decimal(expression.min_count)
                return result
            if expression is not None and len(expression.children) != len(match.children):
                raise ValueError('Expression children differ from matched children')
            result.children = [evaluate(child, f'{path}/{i}', expression.children[i] if expression else None,
                equivalent or detail.expression_type == 'OPEN_ANY_OF') for i, child in enumerate(match.children)]
            categories = {child.category for child in result.children}
            from app.services.qualification_choice import approved_choice,POLICY as qualification_policy
            qualification=(expression is not None and jd_metadata is not None and approved_choice(expression,
                {a.id:a for a in jd_metadata.requirement_atoms},{m.id:m for m in jd_metadata.mentions}))
            if qualification:
                result.category=Category.EXPERIENCE
                result.inputs['qualification_choice_policy']=qualification_policy
            choice = detail.expression_type in ('ANY_OF', 'OPEN_ANY_OF') and 'EXPERIENCE_SCOPE_CHOICE_INVALID' not in detail.warnings
            complete = bool(result.children) and all(child.score is not None and child.category is not None for child in result.children)
            # A normalized score cannot exceed 1. A proved full major
            # alternative therefore determines max even if another major's
            # evidence remains unresolved. Keep that child's audit unchanged.
            # Do not extend this proof to mixed components, AND or other ORs.
            major_max=(choice and categories=={Category.EDUCATION}
                and {c.education_component for c in result.children}=={'major'}
                and any(c.score==1 for c in result.children))
            proven_max=(qualification or major_max) and any(c.score==1 for c in result.children)
            if major_max:
                result.inputs['maximum_proof']='RESOLVED_MAJOR_ALTERNATIVE_AT_UPPER_BOUND_V1'
            dynamic_choice = choice and not qualification and None not in categories and len(categories) > 1
            dynamic_conjunction = detail.expression_type == 'ALL_OF' and any(
                child.inputs.get('winner_category_scoring') or child.inputs.get('score_by_child_category')
                for child in result.children)
            if dynamic_choice:
                result.inputs['winner_category_scoring'] = True
            if choice and (complete or proven_max):
                assign_choice_winner(result, config, use_winner_category=not qualification)
            elif dynamic_choice:
                pass  # Runtime may determine a winner after resolving missing evidence.
            elif qualification:pass
            elif len(categories) == 1 and None not in categories and not dynamic_conjunction:
                result.category = next(iter(categories))
            elif (detail.expression_type == 'ALL_OF'
                    and 'EXPERIENCE_SCOPE_CHOICE_INVALID' not in detail.warnings
                    and all(child.category is not None or child.inputs.get('score_by_child_category')
                            or child.inputs.get('winner_category_scoring')
                            for child in result.children)):
                # Keep the expression for explanation and requiredness summaries.
                # Category totals use the children instead of counting the parent.
                result.inputs['score_by_child_category'] = True
            else:
                result.diagnostics.append('MIXED_OR_UNKNOWN_EXPRESSION_CATEGORY')
            components = {child.education_component for child in result.children}
            if len(components) == 1 and not dynamic_choice:
                result.education_component = next(iter(components))
            if 'EXPERIENCE_SCOPE_CHOICE_INVALID' in detail.warnings:
                result.diagnostics.append('EXPERIENCE_SCOPE_CHOICE_INVALID')
                return result
            if detail.expression_type == 'ALL_OF':
                # Industry nodes constrain the dated jobs; they are not a
                # second source of credit on top of those same scoped years.
                def only_industry(unit):
                    if unit.children:
                        return all(only_industry(c) for c in unit.children)
                    return entity_types.get(unit.requirement_id) == 'INDUSTRY'
                scoped_years = [child for child in result.children if matching.audit[child.path].temporal is not None
                    and (matching.audit[child.path].industry_temporal is not None or matching.audit[child.path].temporal.industry_mention_groups)]
                scope_fields = [child for child in result.children if only_industry(child)]
                if scoped_years and scope_fields and len(scoped_years) + len(scope_fields) == len(result.children):
                    result.inputs['scope_only_children'] = [child.path for child in scope_fields]
                    result.inputs['scoring_children'] = [child.path for child in scoped_years]
                    result.score = expression_score('ALL_OF', scoped_years, config)
                    if result.score is None:
                        result.diagnostics.append('UNRESOLVED_EXPRESSION_CHILD_SCORE')
                    return result
            if detail.expression_type in ('ALL_OF', 'ANY_OF', 'OPEN_ANY_OF'):
                if proven_max:result.score=decimal(1)
                elif not result.children or any(child.score is None for child in result.children):
                    result.diagnostics.append('UNRESOLVED_EXPRESSION_CHILD_SCORE')
                else:
                    if detail.expression_type == 'ALL_OF':
                        # Official default: every child has weight 1.
                        result.inputs['child_weights'] = [1] * len(result.children)
                    result.score = expression_score(detail.expression_type, result.children, config)
            else:
                result.diagnostics.append('EXPRESSION_SCORING_UNDEFINED')
            return result

        units = []
        if clauses:
            if len(clauses) != len(matching.requirement_matches):
                raise ValueError('Expected exactly one top-level match per clause (no parent/child duplication)')
            expected = [(clause.expression.atom_id if clause.expression.type == 'ATOM' else clause.id) for clause in clauses]
            if len(set(expected)) != len(expected):
                raise ValueError('Duplicate top-level scoring identity')
            by_id = {m.requirement_id: m for m in matching.requirement_matches}
            if len(by_id) != len(matching.requirement_matches) or set(by_id) != set(expected):
                raise ValueError('Top-level matches do not agree with clauses')
            for clause, identifier in zip(clauses, expected):
                unit = evaluate(by_id[identifier], 'clause:' + clause.id, clause.expression)
                unit.requiredness = clause.requiredness.value
                importance = overrides.get(clause.id, clause.importance)
                if importance is None and clause.requiredness in ('REQUIRED', 'PREFERRED'):
                    importance = RequirementImportance.NORMAL if clause.requiredness == 'REQUIRED' else RequirementImportance.LOW
                if clause.requiredness not in ('REQUIRED', 'PREFERRED'):
                    unit.inputs['excluded_from_total'] = 'NON_REQUIREMENT'
                    unit.diagnostics.append('NON_REQUIREMENT_EXCLUDED')
                elif importance is not None:
                    unit.importance = importance.value
                    unit.importance_weight = decimal(getattr(config.importance_weights, importance.value.lower()))
                units.append(unit)
        elif matching.requirement_tree is not None:
            if len(matching.requirement_matches) != 1:
                raise ValueError('Expected one match for top-level requirement tree')
            units.append(evaluate(matching.requirement_matches[0], 'tree', matching.requirement_tree))
        else:
            for match in sorted(matching.requirement_matches, key=lambda item: item.requirement_id):
                units.append(evaluate(match, 'atom:' + match.requirement_id))
        if set(matching.audit) != visited:
            raise ValueError('Orphan matching audit would be silently omitted')
        categories = aggregate_categories(units, config)
        diagnostics = []
        final_score = None
        if any(unit.category is None and not unit.inputs.get('score_by_child_category')
                for unit in units if not unit.inputs.get('excluded_from_total')):
            diagnostics.append('UNASSIGNED_SCORING_CATEGORY')
        else:
            final_score, problems = final_score_from_categories(categories, config)
            diagnostics.extend(problems)
        summaries = {}
        for requiredness in ('REQUIRED', 'PREFERRED'):
            members = [unit for unit in units if unit.requiredness == requiredness]
            value, problems = weighted_requirements(members) if members else (None, [])
            summaries[requiredness.lower() + '_score'] = value * 100 if value is not None else None
            diagnostics.extend(requiredness + ':' + code for code in problems)
        if any(unit.requiredness is None for unit in units):
            diagnostics.append('SUMMARY_REQUIREDNESS_METADATA_MISSING')
        return ScoringDraft(requirement_scores=units, category_scores=categories,
            final_score=final_score, **summaries,
            active_scoring_config_version=version, scoring_config=config,
            taxonomy_version=matching.taxonomy_version, matcher_version=matching.matcher_version,
            jd_extractor_version=matching.jd_extractor_version, cv_extractor_version=matching.cv_extractor_version,
            language_conversion_version=matching.language_conversion_version,
            importance_overrides={key: value.value for key, value in sorted(overrides.items())}, diagnostics=diagnostics)

