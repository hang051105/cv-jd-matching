from fastapi import APIRouter, Depends, Query

from app.core.dependencies import actor, services
from app.core.exceptions import require
from app.schemas.taxonomy_admin import DraftCreate, ConceptEdit, ConceptMerge, ProposalReview

router = APIRouter(prefix='/admin/taxonomy', tags=['taxonomy administration'])


@router.get('/overview')
async def overview(who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.call(who, 'overview')


@router.get('/proposals')
async def proposals(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_proposals.listing(who, offset, limit)


@router.post('/proposals/{identifier}/review')
async def review_proposal(identifier: str, payload: ProposalReview, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_proposals.review(who, identifier, payload)


@router.get('/proposals/{identifier}/suggestions')
async def proposal_suggestions(identifier: str, version: str, kind: str | None = Query(None,
        pattern='^(TECHNICAL_SKILL|SOFT_SKILL|ROLE|INDUSTRY|MAJOR|DEGREE|CERTIFICATION|LANGUAGE)$'),
        who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_proposals.suggestions(who, identifier, version, kind)


@router.get('/{version}/concepts')
async def concepts(version: str, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.call(who, 'snapshot', version)


@router.post('/draft', status_code=201)
async def clone(payload: DraftCreate, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.call(who, 'clone', payload.version, payload.base_version, str(who.id), payload.change_note)


@router.post('/{version}/concepts', status_code=201)
async def add(version: str, payload: ConceptEdit, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.concept(who, version, payload)


@router.put('/{version}/concepts/{concept_id}')
async def edit(version: str, concept_id: str, payload: ConceptEdit, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.concept(who, version, payload, concept_id)


@router.delete('/{version}/concepts/{concept_id}')
async def remove(version: str, concept_id: str, who=Depends(actor), container=Depends(services)):
    await container.taxonomy_admin.call(who, 'remove', version, concept_id)
    return {'status': 'removed_from_draft'}


@router.post('/{version}/merge')
async def merge(version: str, payload: ConceptMerge, who=Depends(actor), container=Depends(services)):
    require(payload.equivalent_meaning_confirmed, 'INVALID_MERGE', 'Confirm equivalent meaning.', 422)
    await container.taxonomy_admin.call(who, 'merge', version, payload.survivor_id, payload.removed_id)
    return {'status': 'merged_in_draft'}


@router.post('/{version}/validate')
async def validate(version: str, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.call(who, 'validate', version)


@router.post('/{version}/publish')
async def publish(version: str, who=Depends(actor), container=Depends(services)):
    return await container.taxonomy_admin.call(who, 'publish', version)


@router.post('/{version}/discard')
async def discard(version: str, who=Depends(actor), container=Depends(services)):
    await container.taxonomy_admin.call(who, 'discard', version)
    return {'status': 'DELETED'}


@router.post('/{version}/default')
async def select_default(version: str, who=Depends(actor), container=Depends(services)):
    await container.taxonomy_admin.call(who, 'set_default', version)
    return {'version': version, 'is_default': True}
