from fastapi import APIRouter, Depends

from app.core.dependencies import actor, services
from app.schemas.workflow import ObjectIdText, ScoringUpdate, ImportanceUpdate
from .responses import view

router = APIRouter(prefix='/jobs', tags=['scoring'])


@router.get('/{job_id}/scoring-config')
async def current_config(job_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return view(await container.scoring.get(who, job_id))


@router.put('/{job_id}/scoring-config')
async def scoring_config(job_id: ObjectIdText, payload: ScoringUpdate, who=Depends(actor), container=Depends(services)):
    return view(await container.scoring.update(who, job_id, config=payload.config))


@router.patch('/{job_id}/importance')
async def importance(job_id: ObjectIdText, payload: ImportanceUpdate, who=Depends(actor), container=Depends(services)):
    return view(await container.scoring.update(who, job_id, importance=payload.importance_overrides))
