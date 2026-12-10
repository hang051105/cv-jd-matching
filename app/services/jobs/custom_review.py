"""Bind recruiter confirmation to source, category, and owning clause semantics."""
import hashlib
import json
from app.core.exceptions import require
from app.models.base import utc_now

CUSTOM = 'RECRUITER_CONFIRMED_CUSTOM'


def partition_review(value):
    # Reuse the established AND-only category projection after an explicit
    # category edit. Cross-category alternatives remain whole.
    from app.services.jd_extractor.clause_partition import partition_clauses
    from app.domain.requirement import RequirementExpression
    items = [item for item in value.review_items if not item.message.startswith('CROSS_CATEGORY_CHOICE_REVIEW_REQUIRED:')]
    value.requirement_clauses = partition_clauses(value.requirement_clauses, value.requirement_atoms, items)
    value.review_items = list({item.id: item for item in items}.values())
    active = [c.expression for c in value.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')]
    value.requirement_tree = active[0] if len(active) == 1 else RequirementExpression(type='ALL_OF', children=active) if active else None
    return value


def atom_ids(node):
    return [node.atom_id] if node.type == 'ATOM' else [i for child in node.children for i in atom_ids(child)]


def fingerprint(value, atom, *, legacy=False):
    fields = atom.model_dump(mode='json', exclude={'resolution_status', 'reviewed_by', 'reviewed_at', 'review_fingerprint'})
    owners = [c.model_dump(mode='json',exclude={'scope'} if c.scope is None else set()) for c in value.requirement_clauses if atom.id in atom_ids(c.expression)]
    if not legacy:
        def own_scope(node):
            if node['type']=='ATOM':return node if node['atom_id']==atom.id else None
            if node['type']!='ALL_OF':
                # OR/count siblings affect the meaning of this selection.
                return node if atom.id in atom_ids_dict(node) else None
            children=[scoped for child in node['children'] if (scoped:=own_scope(child)) is not None]
            return children[0] if len(children)==1 else {**node,'children':children} if children else None
        def atom_ids_dict(node):
            return [node['atom_id']] if node['type']=='ATOM' else [i for child in node['children'] for i in atom_ids_dict(child)]
        for owner in owners:
            owner['expression']=own_scope(owner['expression'])
    mentions = [m.model_dump(mode='json', exclude={'concept_id', 'canonical_name', 'normalization_method', 'normalization_score', 'semantic_suggestions', 'detection_reasons', 'detection_metadata'}) for m in value.mentions if m.id in atom.mention_ids]
    return hashlib.sha256(json.dumps([fields, owners, mentions], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def stamp_custom(value, actor, previous=None):
    for item in value.review_items:
        if item.resolved and item.details.get('review_status') in ('ACCEPTED','REJECTED','MODIFIED'):
            old = next((r for r in previous.review_items if r.id==item.id),None) if previous else None
            if old and old.resolved and old.details.get('review_status')==item.details['review_status']:
                item.details['reviewed_by']=old.details.get('reviewed_by',str(actor.id))
                item.details['reviewed_at']=old.details.get('reviewed_at',utc_now().isoformat())
            else:
                item.details['reviewed_by']=str(actor.id)
                item.details['reviewed_at']=utc_now().isoformat()
    for atom_index, atom in enumerate(value.requirement_atoms):
        require(atom.resolution_status in (None, 'UNRESOLVED', 'RESOLVED', CUSTOM),
                'INVALID_RESOLUTION', 'Unknown requirement resolution.', 422)
        selected = atom.resolution_status == 'RESOLVED' and atom.selected_concept_id is not None
        if atom.resolution_status == CUSTOM:
            require(atom.category in ('technical', 'soft_skill'), 'CUSTOM_CATEGORY_UNSUPPORTED',
                'Confirm a technical or soft-skill category before custom review.', 422)
            require(not atom.selected_concept_id and all(m.concept_id is None for m in value.mentions if m.id in atom.mention_ids),
                'CUSTOM_CONCEPT_CONFLICT', 'A custom requirement has no global concept.', 422)
        if atom.resolution_status != CUSTOM and not selected:
            atom.reviewed_by = atom.reviewed_at = atom.review_fingerprint = None
            continue
        old = next((a for a in previous.requirement_atoms if a.id == atom.id), None) if previous else None
        if old and old.resolution_status in (CUSTOM, 'RESOLVED') and atom.reviewed_at is not None:
            if confirmed(previous, old) and fingerprint(value, atom) == fingerprint(previous, old):
                atom.reviewed_by, atom.reviewed_at, atom.review_fingerprint = old.reviewed_by, old.reviewed_at, fingerprint(value, atom)
            else:
                atom.resolution_status = 'UNRESOLVED'
                atom.reviewed_by = atom.reviewed_at = atom.review_fingerprint = None
            continue
        require(len(atom.mention_ids) == 1 and (selected or (atom.category in ('technical', 'soft_skill')
                and atom.numeric_constraint is None and atom.experience_constraint is None)),
                'CUSTOM_CATEGORY_UNSUPPORTED', 'Custom review needs a supported skill scoring category.', 422,path=['requirement_atoms',atom_index])
        mention = next(m for m in value.mentions if m.id == atom.mention_ids[0])
        require(selected or mention.concept_id is None, 'CUSTOM_CONCEPT_CONFLICT', 'A custom requirement has no global concept.', 422)
        atom.reviewed_by, atom.reviewed_at = str(actor.id), utc_now()
        atom.review_fingerprint = fingerprint(value, atom)
    from .review_reconciliation import reconcile
    return reconcile(value)


def confirmed(value, atom):
    return (atom.resolution_status in (CUSTOM, 'RESOLVED') and bool(atom.reviewed_by and atom.reviewed_at)
            and (atom.resolution_status != CUSTOM or atom.category in ('technical', 'soft_skill'))
            and atom.review_fingerprint in (fingerprint(value, atom), fingerprint(value, atom, legacy=True)))


async def resolve_selections(value, taxonomy):
    from app.domain.entity import EntityType, NormalizationMethod
    allowed = {'technical': {'TECHNICAL_SKILL', 'CAPABILITY'}, 'soft_skill': {'SOFT_SKILL'},
        'experience': {'ROLE', 'INDUSTRY'}, 'education': {'DEGREE', 'MAJOR'},
        'certification': {'CERTIFICATION'}, 'language': {'LANGUAGE'}}
    for atom_index, atom in enumerate(value.requirement_atoms):
        if not atom.selected_concept_id:
            continue
        require(len(atom.mention_ids) == 1, 'INVALID_SELECTION', 'Choose one term per atom.', 422)
        concept = taxonomy.get_concept(atom.selected_concept_id)
        require(concept is not None and concept['entity_type'] in allowed[atom.category.value],
                'INVALID_SELECTION', 'Choose a published concept in the selected category.', 422,path=['requirement_atoms',atom_index])
        mention = next(m for m in value.mentions if m.id == atom.mention_ids[0])
        mention.concept_id, mention.canonical_name = concept['concept_id'], concept['canonical']
        mention.entity_type = EntityType(concept['entity_type'])
        mention.normalization_method = NormalizationMethod.RECRUITER_SELECTED
        atom.resolution_status = 'RESOLVED'
