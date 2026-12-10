"""Measure real pool/rerank loops against synthetic in-memory persistence only.

No application DB, uploads, labels, extraction, model inference or network. Logical
repository calls and Python tracemalloc peaks are not Mongo queries/RSS or
production latency. Setup is excluded. Existing N+1 reads are measured unchanged.
"""
import argparse
import asyncio
import copy
import json
import math
import platform
import statistics
import time
import tracemalloc
from collections import Counter
from datetime import date,datetime,timezone
from pathlib import Path
from types import SimpleNamespace as NS

from app.domain.requirement import JDExtractionResult,RequirementAtom,RequirementClause,RequirementExpression
from app.domain.scoring import ScoringConfig
from app.models.application import Application,ApplicationSubmission,ProcessingStatus
from app.models.candidate import CVExtraction
from app.models.job import Job,JobVersion
from app.models.matching_result import MatchingResult
from app.services.cv_extractor.structure import EXTRACTOR_VERSION as CV_VERSION
from app.services.matching.models import MatchingDraft,MATCHER_VERSION
from app.services.processing.engine_pipeline import RUNTIME_RESOLUTION_POLICY
from app.services.processing.scoring_workflow import ScoringWorkflow
from app.services.ranking import RankingService
from app.services.ranking.context import RankingContext
from app.services.ranking.pool import project_pool
from app.services.scoring.models import ScoringDraft,CategoryScoreDraft,SCORER_VERSION
from app.services.workflow.coordination import job_guard


class MemoryRepository:
    def __init__(self):self.rows={};self.calls=Counter()
    async def get(self,model,identifier):
        self.calls['get:'+model.__name__]+=1
        return copy.deepcopy(self.rows[model,str(identifier)])
    async def find(self,model,query,*,limit=100,offset=0):
        self.calls['find:'+model.__name__]+=1
        return [copy.deepcopy(row) for (kind,_),row in self.rows.items() if kind is model
            and all(getattr(row,k)==v for k,v in query.items())][offset:offset+limit]
    async def transition(self,row,expected,values):
        self.calls['transition:'+type_name(row)]+=1
        stored=next(value for (_,identifier),value in self.rows.items() if identifier==str(row.id))
        if any(getattr(stored,k)!=v for k,v in expected.items()):raise RuntimeError('Synthetic CAS conflict')
        for key,value in values.items():setattr(stored,key,copy.deepcopy(value))
        return copy.deepcopy(stored)
    async def active_scoring(self,job_id):
        self.calls['active_scoring']+=1
        return copy.deepcopy(self.config)


def type_name(row):return getattr(row,'_kind','unknown')


class MemoryMatching:
    def __init__(self,repo):self.repo=repo
    async def get_active_matching_result(self,submission,version):
        self.repo.calls['matching:one']+=1
        return copy.deepcopy(self.by_submission[str(submission)])
    async def get_active_matching_results_for_job(self,job,company):
        self.repo.calls['matching:job']+=1
        return [copy.deepcopy(v) for v in self.by_submission.values()]


def fixture(size):
    config=ScoringConfig()
    repo=MemoryRepository()
    repo.config=NS(id='config',version=1,importance_overrides={},**{k:getattr(config,k) for k in ScoringConfig.model_fields})
    evidence=[dict(document_id='jd',text='Python',start=0,end=6)]
    expression=RequirementExpression(type='ATOM',atom_id='skill')
    jd=JDExtractionResult(document_id='jd',taxonomy_version='synthetic',extractor_version='jd-synthetic',
        mentions=[dict(id='python',entity_type='TECHNICAL_SKILL',surface='Python',
            concept_id='synthetic-python',normalization_method='EXACT',evidence=evidence[0])],
        requirement_atoms=[RequirementAtom(id='skill',category='technical',mention_ids=['python'],evidence=evidence)],
        requirement_clauses=[RequirementClause(id='criterion',requiredness='REQUIRED',expression=expression,evidence=evidence)],requirement_tree=expression)
    version=NS(id='version',**{k:getattr(jd,k) for k in JDExtractionResult.model_fields})
    job=NS(id='job',_kind='Job',company_id='company',deleted_at=None,active_version_id='version',
        active_scoring_config_id='config',results_taxonomy_version='synthetic',workflow_token=None,
        pending_publication_id=None,ranking_ready=False,workflow_error=None)
    repo.rows[Job,'job']=job;repo.rows[JobVersion,'version']=version
    matching=MemoryMatching(repo);matching.by_submission={}
    for i in range(size):
        app_id,sub_id,result_id='application-'+str(i),'submission-'+str(i),'result-'+str(i)
        app=NS(id=app_id,job_id='job',candidate_id='candidate-'+str(i),deleted_at=None,current_submission_id=sub_id,result_error=None)
        sub=NS(id=sub_id,application_id=app_id,version_number=1,cv_extraction_id='extraction-'+str(i),
            cv_document_id='document-'+str(i),
            submitted_profile=NS(full_name='Synthetic '+str(i)),processing_status=ProcessingStatus.PROCESSED,
            processing_error=None,finalization_pending=False)
        common=dict(taxonomy_version='synthetic',jd_extractor_version='jd-synthetic',cv_extractor_version=CV_VERSION,
            matcher_version=MATCHER_VERSION,language_conversion_version='synthetic-language')
        match=MatchingDraft(requirement_matches=[],requirement_clauses=[],requirement_tree=None,audit={},reference_date=date(2026,10,22),**common)
        scores=ScoringDraft(requirement_scores=[],category_scores=[CategoryScoreDraft(category='technical',active=True,score='.5',effective_weight=1)],
            final_score=50,required_score=50,active_scoring_config_version='1',scoring_config=config,runtime_resolution_policy=RUNTIME_RESOLUTION_POLICY,**common)
        row=NS(id=result_id,_kind='MatchingResult',application_id=app_id,submission_id=sub_id,job_version_id='version',
            cv_extraction_id=sub.cv_extraction_id,is_active=True,rank=None,final_score=50,updated_at=datetime.now(timezone.utc),
            active_scoring_config_version=1,requirement_matches=[],matching_snapshot=match.model_dump(mode='json'),
            scoring_snapshot=scores.model_dump(mode='json'),scorer_version=SCORER_VERSION,**common)
        repo.rows[Application,app_id]=app;repo.rows[ApplicationSubmission,sub_id]=sub;repo.rows[MatchingResult,result_id]=row
        repo.rows[CVExtraction,sub.cv_extraction_id]=NS(id=sub.cv_extraction_id,candidate_id=app.candidate_id,
            document_id=sub.cv_document_id,extractor_version=CV_VERSION)
        matching.by_submission[sub_id]=row
    context=RankingContext('version',repo.config,'synthetic','jd-synthetic','synthetic-language')
    workflow=ScoringWorkflow(repo,matching,NS(runtime=NS(language_version='synthetic-language')),RankingService())
    return NS(repo=repo,matching=matching,job=job,context=context,workflow=workflow)


def quantile95(values):return sorted(values)[max(0,math.ceil(.95*len(values))-1)]


async def measure_case(size,repeats=7):
    env=fixture(size)
    projection_times=[];hold_times=[];peaks=[];projection_calls=[];rerank_calls=[]
    for _ in range(repeats):
        env.repo.calls.clear();tracemalloc.start();start=time.perf_counter()
        entries,_,_,_,counts=await project_pool(env.repo,env.matching,env.job,env.context)
        projection_times.append((time.perf_counter()-start)*1000)
        if len(entries)!=size or counts['ranked']!=size:raise RuntimeError('Synthetic pool lost valid rows')
        projection_calls.append(dict(env.repo.calls));tracemalloc.stop()
        env.repo.calls.clear();tracemalloc.start()
        async with job_guard(env.repo,env.job.id) as locked:
            start=time.perf_counter()
            ranked=await env.workflow.rerank_locked(locked,env.repo.config)
            hold_times.append((time.perf_counter()-start)*1000)
            if len(ranked)!=size:raise RuntimeError('Synthetic rerank lost rows')
        peaks.append(tracemalloc.get_traced_memory()[1]);tracemalloc.stop()
        rerank_calls.append(dict(env.repo.calls))
    return {'candidates':size,'repeats':repeats,'projection_logical_calls':projection_calls[0],
        'rerank_with_guard_logical_calls':rerank_calls[0],
        'calls_repeatable':all(x==projection_calls[0] for x in projection_calls) and all(x==rerank_calls[0] for x in rerank_calls),
        'projection_ms':{'median':statistics.median(projection_times),'p95_nearest_rank':quantile95(projection_times)},
        'rerank_guard_hold_ms':{'median':statistics.median(hold_times),'p95_nearest_rank':quantile95(hold_times)},
        'rerank_tracemalloc_peak_bytes':{'median':statistics.median(peaks),'max':max(peaks)}}


async def measure(sizes=(1,10,30),repeats=7):
    if repeats<1 or any(n<1 or n>100 for n in sizes):raise ValueError('Synthetic bounds: N 1..100, repeats >=1')
    return {'protocol':'SYNTHETIC_IN_MEMORY_WORKFLOW_V1','measured_at':datetime.now(timezone.utc).isoformat(),
        'environment':{'python':platform.python_version(),'platform':platform.platform()},
        'limits':['No Mongo query/network measurement; logical adapter calls only.','In-memory adapter scans/deepcopies are included.',
            'tracemalloc measures Python allocations during rerank, not process RSS or model memory.',
            'Guard hold starts after acquisition and ends before release; no contending worker.',
            'No parsing, extraction, semantic model, benchmark labels or production latency claim.'],
        'cases':[await measure_case(n,repeats) for n in sizes]}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repeats',type=int,default=7)
    args=parser.parse_args()
    value=asyncio.run(measure(repeats=args.repeats))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)
    print(json.dumps(value,ensure_ascii=False,indent=2))
