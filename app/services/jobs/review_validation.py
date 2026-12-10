"""Validate recruiter-supplied interpretation, never resolve ambiguous requirements."""
from app.core.exceptions import require


def unscorable_target(value, atom, targets):
    if (atom.category in ('technical', 'soft_skill') and atom.qualifier == 'GENERIC_CAPABILITY'
            and atom.resolution_status not in ('RESOLVED', 'RECRUITER_CONFIRMED_CUSTOM')):
        return 'QUALIFIER_SCORING_UNDEFINED'
    if any(not target.concept_id for target in targets):
        from .custom_review import confirmed
        from app.services.source_criteria import atom_proof
        from app.services.source_names import atom_proof as literal_proof
        role_literal = atom.category == 'experience' and not atom.unsupported_scope and all(
            target.entity_type == 'ROLE' and 'ROLE_TITLE_LITERAL' in target.detection_reasons
            for target in targets if not target.concept_id)
        if not (role_literal or confirmed(value, atom) or atom_proof(value, atom) or literal_proof(value, atom)):
            return 'CUSTOM_REVIEW_REQUIRED'
    return None


def validate_interpretation(value, document_id, canonical_text, *, ready=False):
    def unique(items, kind):
        mapped = {item.id: item for item in items}
        require(len(mapped) == len(items), 'DUPLICATE_REFERENCE', f'Duplicate {kind} ID.', 422)
        return mapped

    mentions = unique(value.mentions, 'mention')
    atoms = unique(value.requirement_atoms, 'atom')
    unique(value.requirement_clauses, 'clause')
    unique(value.review_items, 'review item')

    def evidence(ev,path=None):
        require(ev.document_id == str(document_id) and canonical_text[ev.start:ev.end] == ev.text,
            'INVALID_EVIDENCE', 'Evidence must reference the canonical JD text.', 422,path=path)

    for index,mention in enumerate(mentions.values()):
        evidence(mention.evidence,['mentions',index,'evidence'])
    for item in value.review_items:
        if item.details.get('evidence'):
            from app.domain.evidence import Evidence
            evidence(Evidence.model_validate(item.details['evidence']))
    for atom_index,atom in enumerate(atoms.values()):
        require(all(mid in mentions for mid in atom.mention_ids), 'INVALID_REFERENCE', 'Unknown requirement mention.', 422,path=['requirement_atoms',atom_index,'mention_ids'])
        if atom.experience_constraint:
            for identifier, kind in [(atom.experience_constraint.role_mention_id, 'ROLE'),
                                     (atom.experience_constraint.industry_mention_id, 'INDUSTRY')]:
                if identifier is not None:
                    require(identifier in mentions and mentions[identifier].entity_type == kind,
                        'INVALID_REFERENCE', 'Invalid experience reference.', 422,path=['requirement_atoms',atom_index,'experience_constraint'])
        for index,ev in enumerate(atom.evidence):
            evidence(ev,['requirement_atoms',atom_index,'evidence',index])

    def expression(node):
        if node.type == 'ATOM':
            require(node.atom_id in atoms, 'INVALID_REFERENCE', 'Unknown expression atom.', 422)
        for child in node.children:
            expression(child)

    for clause in value.requirement_clauses:
        expression(clause.expression)
        for ev in clause.evidence:
            evidence(ev)
    if value.requirement_tree:
        expression(value.requirement_tree)
    if ready:
        active_scopes={c.scope for c in value.requirement_clauses if c.scope and c.requiredness in ('REQUIRED','PREFERRED')}
        require(len(active_scopes)<=1,'BRANCH_SCOPE_REQUIRED','Choose one recruitment branch before publication.',422)
        from app.domain.scoring import ScoringConfig
        validate_positive_scoring_scope(value, ScoringConfig())
        from .custom_review import confirmed, atom_ids
        active_ids = {i for c in value.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED') for i in atom_ids(c.expression)}
        for atom_index,atom in enumerate(atoms.values()):
            if atom.id in active_ids and atom.selected_concept_id:
                require(confirmed(value, atom), 'SELECTION_REVIEW_REQUIRED', 'Review the selected concept and its clause.', 422,path=['requirement_atoms',list(atoms).index(atom.id)])
            if atom.id in active_ids and any(mentions[i].concept_id is None for i in atom.mention_ids):
                from app.services.source_criteria import atom_proof
                from app.services.source_names import atom_proof as literal_proof
                require(confirmed(value, atom) or atom_proof(value,atom) is not None or literal_proof(value,atom) is not None, 'CUSTOM_REVIEW_REQUIRED',
                    'Confirm unresolved requirements and their scoring category before publishing.', 422,path=['requirement_atoms',list(atoms).index(atom.id)])
        require(not any(item.mandatory and not item.resolved
            and not item.message.startswith(('RECRUITER_CONFIRMATION_REQUIRED','AMBIGUOUS_INTERPRETATION:')) for item in value.review_items),
            'REVIEW_INCOMPLETE', 'Mandatory review items remain unresolved.')


def validate_scoring_requirements(value, *, allow_invalid_experience_scope=False, published_runtime=False):
    """Published interpretations must use scoring rules supported by this thesis."""
    atoms = {atom.id: atom for atom in value.requirement_atoms}
    mentions = {mention.id: mention for mention in value.mentions}

    def visit(node):
        from app.services.experience_scope import mixed_experience_choice
        require(allow_invalid_experience_scope or not mixed_experience_choice(node, atoms, {m.id:m for m in value.mentions}),
            'EXPERIENCE_SCOPE_CHOICE_INVALID', 'Duration cannot substitute for role or industry scope. Use a conjunction with a nested scope choice.', 422)
        require(node.type != 'AMBIGUOUS', 'AMBIGUOUS_REQUIREMENT',
            'Resolve ambiguous requirements before confirming or publishing.', 422)
        if node.type == 'ATOM':
            atom = atoms.get(node.atom_id)
            require(atom is not None, 'INVALID_REFERENCE', 'Unknown requirement atom.', 422)
            require(atom.unsupported_scope is None, 'UNSUPPORTED_SCORING_SCOPE',
                'Rewrite or bind this unsupported source scope before scoring, or explicitly make the clause non-scoring.', 422)
            require(not (atom.numeric_constraint is not None and atom.category != 'language'),
                'UNSUPPORTED_SCORING_CONSTRAINT',
                'This active constraint has no supported scorer. Retain it in draft, rewrite its scope, or explicitly make the clause non-scoring.', 422)
            if atom.skill_duration is not None:
                require(atom.category == 'technical' and atom.skill_duration.comparator in ('GTE','GT','BETWEEN','LT','LTE')
                    and atom.skill_duration.unit in ('year','years','month','months') and atom.skill_duration.value >= 0,
                    'UNSUPPORTED_SCORING_CONSTRAINT','Skill duration needs a nonnegative month/year bound on a technical atom.',422)
            if atom.category == 'experience' and atom.experience_constraint:
                duration = atom.experience_constraint.duration
                require(duration.comparator in ('GT', 'GTE', 'BETWEEN', 'LT', 'LTE'), 'EXPERIENCE_COMPARATOR_UNSUPPORTED',
                    'Experience must use a supported lower or upper bound.', 422)
                require((duration.unit or '').casefold() in ('year', 'years', 'month', 'months'),
                    'EXPERIENCE_UNIT_UNSUPPORTED', 'Experience requirements must use months or years.', 422)
                require(duration.value >= 0, 'EXPERIENCE_DURATION_INVALID',
                    'Experience duration must be nonnegative.', 422)
            targets = [mentions[mid] for mid in atom.mention_ids if mid in mentions]
            require(len(targets) == len(atom.mention_ids), 'INVALID_REFERENCE',
                'Scoring atom references an unknown mention.', 422)
            if atom.category == 'language' and atom.numeric_constraint is not None:
                tests = sum(target.entity_type == 'CERTIFICATION' for target in targets)
                languages = sum(target.entity_type == 'LANGUAGE' for target in targets)
                require(tests == 1 and languages <= 1 and len(targets) == tests + languages,
                    'LANGUAGE_PROFICIENCY_POLICY_UNSPECIFIED',
                    'A numeric language requirement needs one test and at most one language.', 422)
            if atom.category in ('technical', 'soft_skill', 'education', 'certification'):
                require(len(targets) == 1, 'ATOM_ENTITY_ASSOCIATION_UNSPECIFIED',
                    'A scoring criterion must reference exactly one target.', 422)
            blocker = unscorable_target(value, atom, targets)
            # The publish gate stays strict. At CV-processing time an already
            # published version is matched as published: an unconfirmed custom
            # target is scored by the matcher instead of failing every upload.
            if blocker and not published_runtime:
                require(False, blocker, 'The JD target has no supported scoring rule.', 422)
            component = 'degree' if atom.category == 'education' and any(
                m.id in atom.mention_ids and m.entity_type == 'DEGREE' for m in value.mentions) else 'major'
            return {(atom.category, component if atom.category == 'education' else None)}
        if node.type == 'AT_LEAST_N':
            if any(child.type!='ATOM' for child in node.children):
                from app.services.counted_fields import field_groups
                try:
                    groups=field_groups(node,atoms,{m.id:m for m in value.mentions})
                except ValueError as exc:
                    require(False,'COUNT_SCOPE_UNSUPPORTED',str(exc),422)
                require(groups and not node.accepted_concept_ids,'COUNT_SCOPE_UNSUPPORTED',
                        'Field counts require closed source-owned groups.',422)
                return {('technical',None)}
            require(all(child.type == 'ATOM' for child in node.children), 'COUNT_SCOPE_UNSUPPORTED',
                'Counted alternatives must be individual technical concepts.', 422)
            selected = [atoms[child.atom_id] for child in node.children]
            require(all(atom.category == 'technical' and len(atom.mention_ids) == 1 for atom in selected),
                'COUNT_SCOPE_UNSUPPORTED', 'Counted alternatives must be technical concepts.', 422)
            mention_map = {mention.id: mention for mention in value.mentions}
            concepts = [mention_map[atom.mention_ids[0]].concept_id for atom in selected]
            require(all(concepts) and len(set(concepts)) == len(concepts), 'COUNT_CONCEPTS_INVALID',
                'Counted alternatives need distinct approved concepts.', 422)
            require(len(node.accepted_concept_ids) == len(set(node.accepted_concept_ids)),
                'COUNT_SCOPE_UNSUPPORTED', 'Open count concepts must be distinct.', 422)
            return {('technical', None)}
        children = [visit(child) for child in node.children]
        kinds = set().union(*children) if children else set()
        if node.type in ('ANY_OF', 'OPEN_ANY_OF'):
            from app.services.qualification_choice import approved_choice
            if approved_choice(node,atoms,{m.id:m for m in value.mentions}):return {('experience',None)}
            require(all(len({category for category, _ in child}) == 1 for child in children),
                'CROSS_CATEGORY_CHOICE_UNSUPPORTED', 'Each alternative must resolve to one scoring category.', 422)
            require(len({component for category, component in kinds if category == 'education'}) <= 1,
                'CROSS_COMPONENT_CHOICE_UNSUPPORTED', 'Education alternatives must share one scoring component.', 422)
        return kinds

    scopes = {}
    from app.core.exceptions import WorkflowError
    for index,clause in enumerate(value.requirement_clauses):
        if clause.requiredness not in ('REQUIRED','PREFERRED'):continue
        try:scopes[clause.id]=visit(clause.expression)
        except WorkflowError as exc:
            if not exc.issues:exc.issues=[dict(path=['requirement_clauses',index],type=exc.code)]
            raise
    if value.requirement_tree:
        visit(value.requirement_tree)
    return scopes


def validate_positive_scoring_scope(value, config, importance_overrides=None, *, allow_invalid_experience_scope=False,
                                    published_runtime=False):
    scopes = validate_scoring_requirements(value, allow_invalid_experience_scope=allow_invalid_experience_scope,
                                           published_runtime=published_runtime)
    categories, components = {}, set()
    overrides = importance_overrides or {}
    for clause in value.requirement_clauses:
        if clause.requiredness not in ('REQUIRED', 'PREFERRED'):
            continue
        importance = overrides.get(clause.id) or clause.importance or (
            'NORMAL' if clause.requiredness == 'REQUIRED' else 'LOW')
        weight = getattr(config.importance_weights, importance.lower())
        for category, component in scopes[clause.id]:
            categories.setdefault(category, []).append(weight)
            if category == 'education':
                components.add(component)
    require(categories, 'NO_POSITIVE_SCORING_CRITERIA', 'JD needs at least one scoring criterion.', 422)
    require(all(sum(weights) > 0 for weights in categories.values()), 'ZERO_IMPORTANCE_DENOMINATOR',
        'Each JD category needs a positive importance denominator.', 422)
    if components:
        require(sum(getattr(config.education_weights, component) for component in components) > 0,
            'ZERO_EDUCATION_WEIGHT_DENOMINATOR', 'Active education components need a positive weight.', 422)
    require(sum(getattr(config.category_weights, category) for category in categories) > 0,
        'NO_POSITIVE_SCORING_CRITERIA', 'JD scoring categories need a positive weight.', 422)


def validate_count_taxonomy_scope(value, taxonomy):
    """An editable open count may only include reviewed DB platforms in its pinned release."""
    from app.services.jd_extractor.platforms import DATABASE_PLATFORMS
    from app.services.source_names import atom_proof as literal_proof,reserved_names
    literal_atoms=[(a,literal_proof(value,a)) for a in value.requirement_atoms]
    literal_atoms=[(a,p) for a,p in literal_atoms if p is not None]
    if literal_atoms:
        reserved=reserved_names(taxonomy.by_id)
        for atom,proof in literal_atoms:
            require(proof.key not in reserved,'SOURCE_LITERAL_TAXONOMY_CONFLICT','Resolve the known taxonomy identity instead of using a new literal.',422)

    def visit(node):
        if node.type == 'AT_LEAST_N':
            require(all((concept := taxonomy.by_id.get(identifier)) is not None
                and concept['entity_type'] == 'TECHNICAL_SKILL'
                and concept['canonical'] in DATABASE_PLATFORMS
                for identifier in node.accepted_concept_ids), 'COUNT_SCOPE_UNSUPPORTED',
                'Open count contains a concept that is not an approved database platform.', 422)
        for child in node.children:
            visit(child)

    for clause in value.requirement_clauses:
        visit(clause.expression)
