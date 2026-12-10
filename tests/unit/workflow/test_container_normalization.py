"""NORM04 production composition, real engines, synthetic in-memory persistence."""
import asyncio
from collections import defaultdict
from types import SimpleNamespace
import pytest
from pydantic import SecretStr
from app.domain.entity import EntityMention, CandidateMention
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression
from app.models.candidate import CVExtraction
from app.models.application import Application
from app.models.document import StoredDocument
from app.models.job import JobVersion
from app.services.matching import MatchingEngine
from app.services.workflow.container import create_services
from tests.unit.test_taxonomy_normalization import load, concept
from tests.unit.workflow.test_semantic_mapping_normalization import mention
from tests.unit.workflow.test_normalization_snapshots import StoredCollection
from tests.unit.workflow.test_application_processing import setup, submit

pytestmark=pytest.mark.usefixtures('offline_documents')


def test_production_normalization_wiring_builds_semantic_result_without_relabelling_source(tmp_path):
    taxonomy=load([concept('Communication',identifier='communication')])
    async def run():
        e=await setup(tmp_path);sub=await submit(e)
        settings=SimpleNamespace(semantic_enabled=False,ocr_enabled=False,upload_dir=tmp_path,
            language_conversion_version='test-lang',jwt_secret=SecretStr('synthetic-unused-secret'),jwt_expire_minutes=60)
        container=create_services(defaultdict(StoredCollection),settings)
        processor=container.processor
        processor.repo=e.repo
        assert processor.normalizations is container.queries.normalizations is container.scoring.normalizations
        async def pinned(version):
            assert version==taxonomy.version
            return taxonomy
        async def matcher(version):
            return MatchingEngine(await pinned(version),language_table={
                'version':'test-lang','source':'synthetic','status':'PUBLISHED','mappings':[]})
        processor.runtime.taxonomy=pinned;processor.runtime.matcher=matcher
        cm,jm=mention(CandidateMention),mention(EntityMention)
        cm.evidence.document_id=str(sub.cv_document_id)
        jm.evidence.document_id=str(e.version.source_document_id)
        atom=RequirementAtom(id='a',category='soft_skill',mention_ids=['m'],evidence=[jm.evidence])
        clause=RequirementClause(id='c',requiredness='REQUIRED',expression=RequirementExpression(type='ATOM',atom_id='a'),evidence=[jm.evidence])
        version=await e.repo.transition(e.version,{},dict(taxonomy_version=taxonomy.version,
            mentions=[jm],requirement_atoms=[atom],requirement_clauses=[clause]))
        for identifier in (sub.cv_document_id,e.version.source_document_id):
            doc=await e.repo.get(StoredDocument,identifier)
            await e.repo.transition(doc,{}, {'canonical_text':cm.surface,'raw_text':cm.surface,'parsing_method':'TEXT','parser_version':'synthetic'})
        app=await e.repo.get(Application,sub.application_id)
        extraction=await e.repo.insert(CVExtraction(document_id=sub.cv_document_id,candidate_id=app.candidate_id,
            taxonomy_version=taxonomy.version,extractor_version='synthetic',mentions=[cm]))
        config=await e.repo.active_scoring(e.job.id)
        result=await processor.build_result(app,sub,version,extraction,config)
        assert result.final_score is not None and result.final_score>0
        assert result.jd_normalization_id and result.cv_normalization_id
        assert result.explanation_snapshot['versions']['cv_extractor_version']=='synthetic'
        assert result.scoring_snapshot['runtime_resolution_policy']=='FIXED_JD_LOWER_BOUND_V2'
        assert (await e.repo.get(CVExtraction,extraction.id)).mentions[0]==cm
        assert (await e.repo.get(JobVersion,version.id)).mentions[0]==jm
    asyncio.run(run())
