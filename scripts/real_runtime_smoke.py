"""Opt-in real cached-model/parser smoke on synthetic documents only.

Never opens application Mongo, datasets, labels, uploads, model APIs or downloads.
PDF/DOCX fixtures are generated in memory; no hiring-accuracy claim is made.
"""
import argparse
import asyncio
import io
import json
import math
import os
import platform
import time
from datetime import date,datetime,timezone
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
EXPECTED_REVISION='e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
SNAPSHOT=ROOT/'.semantic-cache/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/snapshots'/EXPECTED_REVISION


def offline_environment():
    os.environ['HF_HUB_OFFLINE']='1'
    os.environ['TRANSFORMERS_OFFLINE']='1'
    os.environ['HF_HUB_DISABLE_TELEMETRY']='1'


def pdf_bytes(text,*,raster=False):
    import fitz
    document=fitz.open()
    page=document.new_page()
    page.insert_textbox(fitz.Rect(48,48,560,790),text,fontsize=13,fontname='helv')
    if raster:
        pixmap=page.get_pixmap(dpi=200)
        image_document=fitz.open()
        image_page=image_document.new_page(width=page.rect.width,height=page.rect.height)
        image_page.insert_image(image_page.rect,stream=pixmap.tobytes('png'))
        value=image_document.tobytes(garbage=4,deflate=True);image_document.close()
    else:value=document.tobytes()
    document.close()
    return value


def docx_bytes(text):
    from docx import Document
    document=Document()
    for line in text.splitlines():document.add_paragraph(line)
    output=io.BytesIO();document.save(output)
    return output.getvalue()


def ocr_discovery():
    import fitz
    locations=[ROOT/'.venv/Lib/site-packages/pymupdf/tessdata',ROOT/'.venv/Lib/site-packages/fitz/tessdata',
        Path('C:/Program Files/Tesseract-OCR/tessdata'),Path('C:/Program Files (x86)/Tesseract-OCR/tessdata'),
        Path.home()/'AppData/Local/Programs/Tesseract-OCR/tessdata',Path(fitz.__file__).parent/'tessdata',
        Path('/usr/share/tesseract-ocr/5/tessdata'),Path('/usr/share/tesseract-ocr/4.00/tessdata'),
        Path('/usr/share/tessdata')]
    if os.environ.get('TESSDATA_PREFIX'):locations.append(Path(os.environ['TESSDATA_PREFIX']))
    rows=[]
    for folder in dict.fromkeys(locations):
        rows.append({'path':str(folder),'eng':(folder/'eng.traineddata').is_file(),'vie':(folder/'vie.traineddata').is_file()})
    chosen=next((row['path'] for row in rows if row['eng'] and row['vie']),None)
    return {'language':'eng+vie','bounded_locations':rows,'tessdata':chosen}


async def taxonomy_fixture():
    from app.services.taxonomy_service import TaxonomyService
    terms={'TECHNICAL_SKILL':['Python','Docker','SQL'],'ROLE':['Backend Developer']}
    rows=[dict(concept_id='synthetic:'+kind+':'+name,entity_type=kind,canonical=name,aliases=[],group=None)
        for kind,names in terms.items() for name in names]
    class Repository:
        async def get_version(self,version):return dict(version=version,status='PUBLISHED',runtime_hash='synthetic-runtime-fixture-v1')
        async def verify(self,metadata):return rows
    taxonomy=TaxonomyService(Repository())
    await taxonomy.refresh('synthetic-runtime-v1')
    return taxonomy


def failed(name,exc):
    return {'name':name,'status':'FAILED','exception':type(exc).__name__,'code':getattr(exc,'code',None),'detail':str(exc)[:350]}


async def run():
    offline_environment()
    from app.services.document_parser.isolated import IsolatedDocumentParser
    from app.services.document_parser.quality import assess_reading
    from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
    from app.services.jd_extractor import JDExtractor
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    from app.services.explanation import ExplanationService
    from app.services.ranking import RankingService,RankingEntry
    from app.domain.scoring import ScoringConfig
    from app.services.jobs.review_validation import validate_positive_scoring_scope
    from app.core.exceptions import WorkflowError
    result={'protocol':'SYNTHETIC_REAL_LOCAL_RUNTIME_V1','created_at':datetime.now(timezone.utc).isoformat(),
        'python':platform.python_version(),'executable':os.sys.executable,'model_snapshot_exists':SNAPSHOT.is_dir(),
        'expected_model_revision':EXPECTED_REVISION,'reference_date':'2026-10-22',
        'scope':'Synthetic parser/extraction/normalization/matching/scoring/resolver/explanation/ranking runtime smoke; no accuracy benchmark.',
        'network':'HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1; provider offline=True; no model/API download.',
        'cases':[]}
    provider=SentenceTransformerProvider(cache_dir=str(ROOT/'.semantic-cache'),offline=True)
    started=time.perf_counter()
    similarity=provider.compare('Python programming and Docker containers','Developed backend services using Python and Docker')
    result['model']={'revision':provider.model_revision,'similarity_probe':similarity,'health':provider.health_snapshot(),'load_and_probe_seconds':time.perf_counter()-started}
    if similarity is None or not math.isfinite(similarity) or provider.model_revision!=EXPECTED_REVISION:
        result['cases'].append({'name':'real_model','status':'FAILED','code':'CACHED_MODEL_UNAVAILABLE_OR_REVISION_MISMATCH'})
        return result
    result['cases'].append({'name':'real_model','status':'PASSED'})
    taxonomy=await taxonomy_fixture()
    language={'version':'synthetic-runtime-language-v1','status':'PUBLISHED','source':'Synthetic empty conversion fixture; no conversions inferred','mappings':[]}
    result['fixture_context']={'taxonomy_version':taxonomy.version,'language':language,'labels':'NONE; operational assertions only'}
    discovery=ocr_discovery();result['ocr_discovery']=discovery
    parser=IsolatedDocumentParser(timeout_seconds=60,ocr_enabled=True,tessdata=discovery['tessdata'])
    jdextractor=JDExtractor(taxonomy,semantic=provider)
    cvextractor=CVExtractor(taxonomy,semantic=provider)
    matcher=MatchingEngine(taxonomy,semantic=provider,language_table=language)
    scorer=ScoringEngine();config=ScoringConfig()
    jdtext='Python and (Docker or SQL)'
    cvtexts=['Work Experience\nBackend Developer\n2020 - 2022\nTech stack: Python, Docker\nBuilt backend services and deployed reliable containerized applications.',
        'Skills\nPython, SQL\nSummary\nI maintain software development knowledge and practical programming skills.']
    formats=['TEXT','PDF','DOCX']
    if discovery['tessdata']:
        formats.append('SCANNED_PDF')
    else:
        result['cases'].append({'name':'pipeline_scanned_pdf','status':'NOT_VERIFIED','code':'ENG_VIE_DATA_NOT_CONFIRMED'})
    for format in formats:
        name='pipeline_'+format.lower()
        try:
            if format=='TEXT':parsed=parser.parse_text(jdtext)
            else:
                payload=pdf_bytes(jdtext,raster=format=='SCANNED_PDF') if format in ('PDF','SCANNED_PDF') else docx_bytes(jdtext)
                parsed=parser.parse_file(payload,document_type='JD',original_filename='synthetic.'+('pdf' if format=='SCANNED_PDF' else format.lower()))
            jd=jdextractor.extract(parsed.document,document_id='jd-'+format,input_context='REQUIREMENTS')
            validate_positive_scoring_scope(jd,config)
            entries=[];snapshots=[]
            for index,text in enumerate(cvtexts):
                cvparsed=parser.parse_file(pdf_bytes(text,raster=format=='SCANNED_PDF'),document_type='CV',original_filename='synthetic-cv.pdf')
                quality=assess_reading(cvparsed)
                if quality.status=='INSUFFICIENT':raise RuntimeError('Synthetic CV source is not readable')
                if format=='SCANNED_PDF' and cvparsed.document.parsing_method.value!='OCR':raise RuntimeError('Scanned CV bypassed OCR')
                cv=cvextractor.extract(cvparsed.document,document_id='cv-'+str(index))
                matched=matcher.match(jd,cv,reference_date=date(2026,10,22),scoring_config=config)
                score=resolve_runtime_scores(scorer.score(matched,config,config_version='synthetic',jd_metadata=jd))
                explanation=ExplanationService().explain(matched,score,jd=jd,cv=cv)
                repeat=resolve_runtime_scores(scorer.score(matched,config,config_version='synthetic',jd_metadata=jd))
                if score.final_score is None or repeat.final_score!=score.final_score:raise RuntimeError('Missing or nonrepeatable exact snapshot score')
                entries.append(RankingEntry(matching_result_id='result-'+str(index),application_id='app-'+str(index),
                    submission_id='sub-'+str(index),candidate_id='candidate-'+str(index),job_version_id='job-'+format,scores=score))
                snapshots.append({'candidate':index,'cv_parser':cvparsed.document.parsing_method.value,'quality':quality.status,
                    'mentions':len(cv.mentions),'employment_facts':len(cv.employments),'final_score':str(score.final_score),
                    'scoring_repeat_equal':True,'explanations':len(explanation.requirement_explanations),
                    'versions':{'jd':jd.extractor_version,'cv':cv.extractor_version,'matcher':matched.matcher_version,'scorer':score.scorer_version},
                    'diagnostics':score.diagnostics})
            ranked=RankingService().rank(entries)
            if len(ranked)!=len(cvtexts):raise RuntimeError('Ranking dropped synthetic candidates')
            result['cases'].append({'name':name,'status':'PASSED','jd_parser':parsed.document.parsing_method.value,
                'jd_mentions':len(jd.mentions),'jd_clauses':len(jd.requirement_clauses),'candidates':snapshots,
                'ranked':[{'candidate_id':entry.candidate_id,'rank':entry.rank} for entry in ranked]})
        except Exception as exc:result['cases'].append(failed(name,exc))
    try:
        supported=jdextractor.extract(parser.parse_text('3 years Python').document,document_id='supported',input_context='REQUIREMENTS')
        validate_positive_scoring_scope(supported,config)
        jd=jdextractor.extract(parser.parse_text('Exactly 3 years using Python').document,document_id='unsupported',input_context='REQUIREMENTS')
        if not any(atom.skill_duration for atom in jd.requirement_atoms):raise RuntimeError('Skill duration lost')
        try:validate_positive_scoring_scope(jd,config)
        except WorkflowError as exc:
            if exc.code!='UNSUPPORTED_SCORING_CONSTRAINT':raise
            result['cases'].append({'name':'skill_duration_publication_gate','status':'PASSED','supported_minimum_accepted':True,'unsupported_source':'Exactly 3 years using Python','rejection_code':exc.code})
        else:raise RuntimeError('Unsupported skill duration was accepted')
    except Exception as exc:result['cases'].append(failed('skill_duration_publication_gate',exc))
    try:
        ocrparser=IsolatedDocumentParser(timeout_seconds=60,ocr_enabled=True,tessdata=discovery['tessdata'])
        parsed=ocrparser.parse_file(pdf_bytes(cvtexts[0],raster=True),document_type='CV',original_filename='synthetic-scanned.pdf')
        if not discovery['tessdata']:
            result['cases'].append({'name':'native_ocr_eng_vie','status':'NOT_VERIFIED','code':'ENG_VIE_DATA_NOT_CONFIRMED',
                'parser_method':parsed.document.parsing_method.value,'warnings':parsed.document.warnings})
        else:
            if 'Python' not in parsed.document.canonical_text:raise RuntimeError('OCR did not recover synthetic Python text')
            result['cases'].append({'name':'native_ocr_eng_vie','status':'PASSED','parser_method':parsed.document.parsing_method.value,'warnings':parsed.document.warnings})
    except Exception as exc:result['cases'].append(failed('native_ocr_eng_vie',exc))
    result['model']['final_health']=provider.health_snapshot()
    result['limitations']=['No DB, HTTP/auth/persistence/queue concurrency or deployment test.',
        'Synthetic operational fixtures are not independent hiring labels or an NLP benchmark.',
        'OCR native eng+vie is verified only if both traineddata files and real OCR succeed.',
        'Only text-native JD DOCX is supported; production CV upload remains PDF-only.']
    return result


def write_report(output,value):
    output=Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)
    lines=['# Synthetic real local runtime smoke','',value['scope'],'',
        'Model revision: `'+str(value.get('model',{}).get('revision'))+'`. Offline; no model download/API/benchmark labels.','',
        '| Case | Result | Detail |','|---|---|---|']
    for row in value['cases']:lines.append('| '+row['name']+' | '+row['status']+' | '+str(row.get('code') or row.get('exception') or row.get('rejection_code') or '')+' |')
    lines+=['','## Limitations','',*['- '+item for item in value.get('limitations',[])],
        '- Scores/ranks are synthetic workflow outputs, not NLP accuracy or recruitment validity.']
    with output.with_suffix('.md').open('x',encoding='utf-8') as stream:stream.write('\n'.join(lines)+'\n')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output',type=Path,required=True)
    args=cli.parse_args()
    value=asyncio.run(run());write_report(args.output,value)
    print(json.dumps({'model':value.get('model'),'cases':[{'name':r['name'],'status':r['status'],'code':r.get('code'),'exception':r.get('exception')} for r in value['cases']]},indent=2))
    raise SystemExit(1 if any(row['status']=='FAILED' for row in value['cases']) else 0)
