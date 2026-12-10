"""Load explicitly pinned runtime services; never mine/download at startup."""
from app.core.exceptions import require
from app.core.exceptions import WorkflowError
from data_pipeline.errors import PipelineError
from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.services.taxonomy_service import TaxonomyService
from app.services.document_parser.isolated import IsolatedDocumentParser
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.explanation import ExplanationService
from app.services.ranking import RankingService
from app.repositories.language_conversion_repository import LanguageConversionRepository


class RuntimeFactory:
    def __init__(self, database, *, language_version=None, semantic=None, ocr_enabled=False, automatic_jd=False,
                 parser_timeout_seconds=60, parser_processes=4, ocr_tessdata_dir=None):
        self.automatic_jd = automatic_jd
        self.repository = TaxonomyReleaseRepository(database)
        self.language_version, self.semantic = language_version, semantic
        self.cache = {}
        self.parser = IsolatedDocumentParser(ocr_enabled=ocr_enabled, timeout_seconds=parser_timeout_seconds,
            max_processes=parser_processes, tessdata=ocr_tessdata_dir)
        self.scorer, self.explainer, self.ranker = ScoringEngine(), ExplanationService(), RankingService()
        self.semantic_state={'state':'DISABLED' if semantic is None else 'NOT_PREPARED'}

    def semantic_health(self):
        if self.semantic is None:
            return {'state': 'DISABLED'}
        current = getattr(self.semantic, 'health_snapshot', None)
        if current:
            value={**self.semantic_state, **current(), 'model': self.semantic.model_name,
                'revision': self.semantic.model_revision}
            background=getattr(self,'background_semantic_health',None)
            if background is not None:
                value['background']=background
                if background.get('state') in ('UNAVAILABLE','RECOVERY_PENDING'):
                    value['state']=background['state']
            return value
        return {**self.semantic_state, **({'state': 'UNAVAILABLE'} if self.semantic.unavailable else {})}

    async def prepare_semantic(self):
        """Precompute public indexes before accepting interactive extraction."""
        import asyncio
        if self.semantic is None:return
        self.semantic_state={'state':'WARMING'}
        try:
            taxonomy=await self.taxonomy(await self.default_taxonomy_version())
            labels=[]
            for concept in sorted(taxonomy.by_id.values(),key=lambda c:c['concept_id']):
                if concept['entity_type'] in ('TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY'):
                    labels.extend(dict.fromkeys([concept['canonical'],*concept.get('aliases',[])]))
            from app.services.semantic.sections import JD_PROTOTYPES,CV_PROTOTYPES
            def warm():
                self.semantic.rank_many(['semantic warmup'],labels,cache_key=(taxonomy.version,'skill-normalization-v2'))
                major_labels=[label for c in sorted(taxonomy.by_id.values(),key=lambda c:c['concept_id']) if c['entity_type']=='MAJOR' for label in dict.fromkeys([c['canonical'],*c.get('aliases',[])])]
                self.semantic.rank_many(['major warmup'],major_labels,cache_key=(taxonomy.version,'major-normalization-v1'))
                for kind,prototypes in [('JD',JD_PROTOTYPES),('CV',CV_PROTOTYPES)]:
                    self.semantic.rank_many(['heading warmup'],[p for examples in prototypes.values() for p in examples],cache_key=('sections-v1',kind))
            await asyncio.to_thread(warm)
            self.semantic_state={'state':'UNAVAILABLE' if self.semantic.unavailable else 'READY',
                'taxonomy_version':taxonomy.version,'model':self.semantic.model_name,'revision':self.semantic.model_revision}
        except Exception:
            self.semantic_state={'state':'WAITING_FOR_TAXONOMY_OR_MODEL'}

    async def taxonomy(self, version):
        if version is None:
            version = await self.default_taxonomy_version()
        if version not in self.cache:
            loaded = TaxonomyService(self.repository)
            await loaded.refresh(version)
            self.cache[version] = loaded
        return self.cache[version]

    async def default_taxonomy_version(self):
        try:
            return await self.repository.default_version()
        except PipelineError as exc:
            raise WorkflowError('TAXONOMY_DEFAULT_UNAVAILABLE',
                'Exactly one explicit published default taxonomy is required.', 503) from exc

    async def jd_extractor(self, version):
        return JDExtractor(await self.taxonomy(version), semantic=self.semantic, automatic=self.automatic_jd)

    async def cv_extractor(self, version):
        return CVExtractor(await self.taxonomy(version), semantic=self.semantic)

    async def matcher(self, version):
        require(bool(self.language_version), 'LANGUAGE_VERSION_NOT_CONFIGURED',
            'An explicit published language conversion version is required by result persistence.', 503)
        table = await LanguageConversionRepository().get_version(self.language_version)
        require(table is not None and table.status == 'PUBLISHED', 'LANGUAGE_VERSION_UNAVAILABLE',
            'Configured language conversion version is not published.', 503)
        return MatchingEngine(await self.taxonomy(version), language_table=table, semantic=self.semantic)
