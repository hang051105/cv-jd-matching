"""Frozen rapid external ranking, sensitivity and repeatability evaluation.

Only evaluation artifacts are written. Never writes production Mongo or app/.
"""
import argparse,asyncio,csv,gzip,hashlib,json,math,os,platform,statistics,time
from collections import Counter,defaultdict
from datetime import date,datetime,timezone
from decimal import Decimal
from pathlib import Path
from scripts import rjdb_experiment as rj
from scripts import evaluation_integrity as integrity
from scripts.evaluation_integrity import require

ROOT=rj.ROOT
OUT=ROOT/'artifacts/basic-rapid-thesis-evaluation-20261022'
MULTI=ROOT/'artifacts/evaluation-data-20261010/external-test/multiview-labelled-pairs.json'
TAX=ROOT/'data/taxonomy_runtime/taxonomy_v4.1.0.json'
SEED=20261016
FIELDS=['technical','experience','education','soft_skill','language','certification']

def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
 Path(path).parent.mkdir(parents=True,exist_ok=True)
 Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str),encoding='utf-8')
def norm(text):return rj.normalize(text)
def stable(text):return hashlib.sha256(norm(text).encode()).hexdigest()
def freeze():
 m=read(OUT/'manifest.json')
 integrity.verify_manifest(m)
 if m.get('model_hashes'):
  require(integrity.model_hashes(m['embedding_local_path'])==m['model_hashes'],'Embedding model bytes changed')
 require(m['code_fingerprint']==rj.fingerprint()[0], 'Production code changed after freeze')
 require(m['taxonomy_sha256']==rj.file_hash(TAX), 'Evaluation invariant violated')
 require(m['source_hashes']['multiview']==rj.file_hash(MULTI), 'Evaluation invariant violated')
 require(m['source_hashes']['rjdb_test']==rj.file_hash(rj.SOURCE/'test.jsonl'), 'Evaluation invariant violated')
 require(m['source_hashes']['rjdb_dev']==rj.file_hash(rj.SOURCE/'dev.jsonl'), 'Evaluation invariant violated')
 return m

def flatten(value):
 if value is None:return ''
 if isinstance(value,str):return '' if value.strip().casefold() in {'none','null','nan','[]','{}'} else value.strip()
 if isinstance(value,list):return '\n'.join(filter(None,(flatten(x) for x in value)))
 if isinstance(value,dict):return '\n'.join(f'{k}: {flatten(v)}' for k,v in value.items() if flatten(v))
 return str(value)

def multiview():
 d=read(MULTI);jobs={str(x['job_id']):x for x in d['jobs']};cvs={str(x['cv_id']):x for x in d['cvs']}
 pairs=defaultdict(list)
 for p in d['pairs']:pairs[str(p['job_id'])].append((str(p['cv_id']),int(p['is_good_fit'])))
 headings=[('about_me','Summary'),('work_experience','Work Experience'),('education','Education'),('skills','Skills'),('certificates','Certifications'),('projects','Projects'),('languages','Languages'),('other','Additional Information')]
 rows=[]
 for jid,j in jobs.items():
  # Only explicit source fields become headings; original text is unchanged.
  text='Job title: '+j['job_title']+'\n\n'+j['text']
  candidates=[]
  for cid,label in sorted(pairs[jid]):
   cv=cvs[cid];body='\n\n'.join(title+'\n'+flatten(cv.get(field)) for field,title in headings if flatten(cv.get(field)))
   if not body.strip():raise ValueError('Empty CV source')
   candidates.append({'id':cid,'text':body,'label':label})
  rows.append({'dataset':'multiview','id':'multiview-'+jid,'jd':text,'candidates':candidates})
 return sorted(rows,key=lambda x:(stable(x['jd']),x['id']))

def rjdb():
 return sorted([{'dataset':'rjdb','id':x['query_id'],'jd':x['jd'],'candidates':[{'id':x['query_id']+'-matched','text':x['positive'],'label':1},{'id':x['query_id']+'-unmatched','text':x['negative'],'label':0}]} for x in rj.load_split('test')],key=lambda x:(stable(x['jd']),x['id']))

def selected(dataset):
 m=freeze();rows=multiview() if dataset=='multiview' else rjdb();ids=set(m['selection'][dataset])
 return [r for r in rows if r['id'] in ids]

def prepare():
 OUT.mkdir(exist_ok=True)
 if (OUT/'manifest.json').exists():raise FileExistsError('Preserve existing run')
 from app.core.config import Settings
 from app.domain.scoring import ScoringConfig
 from app.services.jd_extractor.structure import EXTRACTOR_VERSION as jd
 from app.services.cv_extractor.structure import EXTRACTOR_VERSION as cv
 from app.services.matching.models import MATCHER_VERSION
 from app.services.scoring.models import SCORER_VERSION
 from pymongo import MongoClient
 settings=Settings();client=MongoClient(settings.mongo_uri.get_secret_value(),serverSelectionTimeoutMS=5000)
 db=client[settings.mongo_db_name]
 tax=db.taxonomy_versions.find_one({'is_default':True},{'_id':0,'version':1,'status':1,'is_default':1,'runtime_hash':1,'concept_count':1,'alias_count':1})
 release=read(TAX);require(tax['version']==release['version'] and tax['runtime_hash']==release['runtime_hash'] and tax['status']=='PUBLISHED', 'Evaluation invariant violated')
 configs=list(db.scoring_configs.find({'is_active':True},{'_id':0,**{k:1 for k in ScoringConfig.model_fields},'version':1,'importance_overrides':1}))
 effective=[ScoringConfig.model_validate({k:x[k] for k in ScoringConfig.model_fields if k in x}).model_dump(mode='json') for x in configs]
 unique={json.dumps(x,sort_keys=True) for x in effective};require(len(unique)==1, 'Multiple effective runtime parameter sets; do not guess')
 require(all(not x.get('importance_overrides') for x in configs), 'Evaluation invariant violated')
 client.close()
 from huggingface_hub import snapshot_download
 model=snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',cache_dir=str(ROOT/'.semantic-cache'),local_files_only=True)
 import ctypes
 class MemoryStatus(ctypes.Structure):
  _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),*[(k,ctypes.c_ulonglong) for k in ['physical','available','pagefile','pageavailable','virtual','virtualavailable','extended']]]
 memory=MemoryStatus();memory.length=ctypes.sizeof(memory)
 ram=round(memory.physical/2**30,2) if hasattr(ctypes,'windll') and ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)) else None
 multi=multiview();rjd=rjdb();selection={'multiview':[r['id'] for r in multi[:60]],'rjdb':[r['id'] for r in rjd[:100]]}
 fingerprint,hashes=rj.fingerprint()
 m={'created_at':datetime.now(timezone.utc).isoformat(),'code_fingerprint':fingerprint,'code_hashes':hashes,'taxonomy_sha256':rj.file_hash(TAX),'taxonomy_runtime':tax,
 'versions':{'jd':jd,'cv':cv,'matcher':MATCHER_VERSION,'scorer':SCORER_VERSION},'scoring_config':effective[0],'active_mongo_configs':len(configs),'effective_parameter_sets':len(unique),
 'reference_date':'2026-10-16','embedding_revision':Path(model).name,'seed':SEED,'selection':selection,'source_hashes':{'multiview':rj.file_hash(MULTI),'rjdb_test':rj.file_hash(rj.SOURCE/'test.jsonl'),'rjdb_dev':rj.file_hash(rj.SOURCE/'dev.jsonl')},
 'source_counts':{'multiview_jobs':len(multi),'multiview_pairs':sum(len(r['candidates']) for r in multi),'rjdb_queries':len(rjd)},
 'selected_counts':{k:{'jobs':len(v),'pairs':sum(len(r['candidates']) for r in (multi if k=='multiview' else rjd) if r['id'] in set(v))} for k,v in selection.items()},
 'selection_policy':'First 60 Multiview and 100 RJDB jobs by SHA256(normalized JD), IDs break ties. No labels, score or engine success used for selection. Quick fixed sample, not full source test.',
 'tfidf_fit':'Only unselected Multiview job pools and official RJDB dev; test documents are transform-only.',
 'missingness_protocol':'Full original candidate pools only; candidate failures are reported as coverage, never survivor-pool metrics or fabricated zero scores.',
 'evaluation':'Automatic JD extraction with no invented recruiter review; disclose scope validation and missing scores. Full ranking pools only; never impute missing CV scores as zero.',
 'stability_policy':'500 independent +/-10% multiplicative group-weight perturbations then normalize; no optimizing weights. Only complete/rankable/scope-valid pools; tie tolerance 1e-9 in numerical perturbation analysis.',
 'environment':{'python':platform.python_version(),'platform':platform.platform(),'logical_cpus':os.cpu_count(),'ram_gib':ram},
 'runtime_note':'User selected latest workspace code. Docker currently has JD3.5.0/CV3.2.0; not redeployed or claimed equivalent to this evaluation.'}
 m['model_hashes']=integrity.model_hashes(model)
 m['embedding_local_path']=str(model)
 m['language_artifact_sha256']=rj.file_hash(ROOT/'data/reference/language_conversion_v1.json')
 integrity.seal_manifest(m)
 save(OUT/'manifest.json',m)
 print(json.dumps({'versions':m['versions'],'selected':m['selected_counts'],'runtime_taxonomy':tax,'effective_config_sets':len(unique)},ensure_ascii=False,indent=2),flush=True)

def baseline(method):
 m=freeze();multi=multiview();chosen=set(m['selection']['multiview']) | set(m.get('fit_exclude_multiview', []))
 tests=selected('multiview')+selected('rjdb')
 fit=[t for r in multi if r['id'] not in chosen for t in [r['jd'],*[c['text'] for c in r['candidates']]]]
 fit += [r[k] for r in rj.load_split('dev') if r['query_id'] not in set(m.get('fit_exclude_rjdb_dev', [])) for k in ('jd','positive','negative')]
 fit=list(dict.fromkeys(map(norm,fit)))
 texts=[t for r in tests for t in [r['jd'],*[c['text'] for c in r['candidates']]]]
 test_texts=set(map(norm,texts))
 fit=[text for text in fit if text not in test_texts]
 begun=time.perf_counter()
 import numpy as np
 if method=='tfidf':
  from sklearn.feature_extraction.text import TfidfVectorizer
  vectorizer=TfidfVectorizer(analyzer='char_wb',ngram_range=(3,5),sublinear_tf=True,lowercase=False,preprocessor=norm,norm='l2')
  vectorizer.fit(fit);vec=vectorizer.transform(texts)
  meta={'fit_unique_documents':len(fit),'vocabulary':len(vectorizer.vocabulary_),'normalized_test_fit_overlap':len(set(map(norm,texts))&set(fit))}
 else:
  import torch
  from sentence_transformers import SentenceTransformer
  from huggingface_hub import snapshot_download
  torch.set_num_threads(1)
  local=snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',cache_dir=str(ROOT/'.semantic-cache'),local_files_only=True)
  require(Path(local).name==m['embedding_revision'], 'Evaluation invariant violated')
  model=SentenceTransformer(local,device='cpu',local_files_only=True,trust_remote_code=False)
  # Small batches retain the exact token-weighted chunk aggregation while
  # limiting peak memory and producing progress during a long encoding run.
  pieces=[]
  for start in range(0,len(texts),60):
   pieces.append(rj.encode_documents(texts[start:start+60],model))
   print('BASELINE minilm documents',min(start+60,len(texts)),'/',len(texts),flush=True)
  vec=np.concatenate(pieces);meta={'model_revision':Path(local).name,'aggregation':'token-weighted normalized nonoverlapping chunks; renormalized','max_seq_length':model.max_seq_length}
 cursor=0;records=[]
 for r in tests:
  n=len(r['candidates'])
  scores=(vec[cursor+1:cursor+1+n]@vec[cursor].T).toarray().ravel() if method=='tfidf' else vec[cursor+1:cursor+1+n]@vec[cursor]
  records.append({'dataset':r['dataset'],'id':r['id'],'method':method,'scope':'BASELINE_NO_STRUCTURED_JD_GATE','candidates':[{'id':c['id'],'label':c['label'],'status':'success','score':float(s),'keys':[float(s)]} for c,s in zip(r['candidates'],scores)]})
  cursor+=n+1
 save(OUT/f'{method}.json',{'metadata':{**meta,'seconds':time.perf_counter()-begun},'records':records})
 print(method,'COMPLETE',len(records),flush=True)

def engine(method,worker,workers,*,automatic=False,reuse_cache=None,exclude_unresolved=False):
 m=freeze()
 import torch
 torch.set_num_threads(1)
 from scripts.benchmark_extraction import taxonomy_from
 from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
 from app.services.semantic.sections import JD_PROTOTYPES,CV_PROTOTYPES
 from app.services.jd_extractor import JDExtractor
 from app.services.cv_extractor import CVExtractor
 from app.services.matching import MatchingEngine
 from app.services.scoring import ScoringEngine
 from app.services.processing.engine_pipeline import resolve_runtime_scores,scoring_diagnostics
 from app.services.jobs.review_validation import validate_interpretation, validate_positive_scoring_scope
 from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection
 from app.services.document_parser import DocumentParserService
 from app.domain.document import ParsedDocument
 from app.domain.scoring import ScoringConfig
 from app.services.ranking import RankingService,RankingEntry
 from app.services.ranking.tie_breaker import ranking_key
 begun=time.perf_counter();taxonomy=asyncio.run(taxonomy_from(TAX));provider=None
 if method=='full':
  provider=SentenceTransformerProvider(cache_dir=str(ROOT/'.semantic-cache'),offline=True)
  labels=[label for c in sorted(taxonomy.by_id.values(),key=lambda x:x['concept_id']) if c['entity_type'] in ('TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY') for label in dict.fromkeys([c['canonical'],*c.get('aliases',[])])]
  provider.rank_many(['warmup'],labels,cache_key=(taxonomy.version,'skill-normalization-v2'))
  for kind,prototypes in [('JD',JD_PROTOTYPES),('CV',CV_PROTOTYPES)]:provider.rank_many(['warmup'],[p for group in prototypes.values() for p in group],cache_key=('sections-v1',kind))
  require(not provider.unavailable and provider.model_revision==m['embedding_revision'], 'Evaluation invariant violated')
 config=ScoringConfig.model_validate(m['scoring_config']);language=read(ROOT/'data/reference/language_conversion_v1.json')
 jdex=JDExtractor(taxonomy,semantic=provider);cvex=CVExtractor(taxonomy,semantic=provider)
 matcher=MatchingEngine(taxonomy,semantic=provider,language_table=language);scorer=ScoringEngine();parser=DocumentParserService()
 rows=selected('multiview')+selected('rjdb') if method=='full' else selected('multiview')
 rows=[r for i,r in enumerate(rows) if i%workers==worker]
 target=OUT/f'{method}-worker-{worker}.jsonl';done=set()
 if target.exists():done={r['id'] for r in map(json.loads,target.read_text(encoding='utf-8').splitlines())}
 print('ENGINE_READY',method,worker,'queries',len(rows),'warmup',round(time.perf_counter()-begun,2),flush=True)
 for index,r in enumerate(rows,1):
  if r['id'] in done:continue
  start=time.perf_counter();record={'dataset':r['dataset'],'id':r['id'],'method':method,'candidates':[],'jd_human_review':'NOT_PERFORMED'};cache={'jd':None,'candidates':[]};entries=[]
  record['partition'] = r.get('partition', 'development')
  try:
   document=parser.parse_text(r['jd']).document
   jd=jdex.extract(document,document_id=r['id'],automatic=automatic)
   if automatic:
    record['automatic_policy'] = next(x.details for x in jd.review_items if x.message.startswith('AUTOMATIC_SCORING_PROJECTION:'))
    validate_interpretation(jd,jd.document_id,document.canonical_text)
    cache['source_jd']=jd.model_dump(mode='json')
    jd,record['benchmark_scoring_scope']=benchmark_scoring_projection(jd,exclude_unresolved=exclude_unresolved)
   cache['jd']=jd.model_dump(mode='json')
   reusable = {}
   if reuse_cache:
    folders=reuse_cache if isinstance(reuse_cache,list) else [reuse_cache]
    for folder in folders:
     prior = Path(folder)/(r['id']+'.json.gz')
     if prior.exists():
      with gzip.open(prior,'rt',encoding='utf-8') as f:old_cache=json.load(f)
      old_cache=integrity.verify_cache(old_cache,integrity.cache_context(m,r['jd'],r['candidates'],method,automatic))
      if old_cache['jd']==jd.model_dump(mode='json'):
       reusable={c['id']:c['matching'] for c in old_cache['candidates']}
       if reusable:break
   record['jd_counts']={'mentions':len(jd.mentions),'atoms':len(jd.requirement_atoms),'clauses':len(jd.requirement_clauses)}
   record['mandatory_review_items']=[x.message.split(':')[0] for x in jd.review_items if x.mandatory and not x.resolved]
   try:validate_positive_scoring_scope(jd,config);record['scope']='PASS'
   except Exception as exc:record['scope']=getattr(exc,'code',type(exc).__name__)
   # Production gates JD publication before accepting scoring input. Once
   # this gate fails there is no eligible ranking; avoid needlessly scoring
   # every CV. Existing checkpoints retain already attempted CV diagnostics.
   if record['scope']!='PASS':
    record['candidates']=[{'id':c['id'],'label':c['label'],'status':'skipped_invalid_jd','score':None} for c in r['candidates']]
   for c in r['candidates'] if record['scope']=='PASS' else []:
    tick=time.perf_counter();v={'id':c['id'],'label':c['label']}
    try:
     if c['id'] in reusable:
      from app.services.matching.models import MatchingDraft
      matched=MatchingDraft.model_validate(reusable[c['id']])
      require(matched.jd_extractor_version==jd.extractor_version,'Cached extraction origin differs')
      v['reused_identical_jd_matching']=True
     else:
      cv=cvex.extract(integrity.text_document(c['text']),document_id='cv-'+c['id'])
      matched=matcher.match(jd,cv,reference_date=date.fromisoformat(m['reference_date']),scoring_config=config)
     scores=resolve_runtime_scores(scorer.score(matched,config,config_version='frozen-current-runtime-config',jd_metadata=jd))
     entry=RankingEntry(matching_result_id='m-'+c['id'],application_id='a-'+c['id'],submission_id=c['id'],candidate_id=c['id'],job_version_id=r['id'],scores=scores)
     v.update(status='success' if scores.final_score is not None else 'incomplete',score=str(scores.final_score) if scores.final_score is not None else None,
       categories=[x.model_dump(mode='json') for x in scores.category_scores],required_score=str(scores.required_score) if scores.required_score is not None else None,diagnostics=scoring_diagnostics(scores))
     if v['status']=='success':
      v['keys']=[str(x) if x is not None else None for x in ranking_key(entry)];entries.append(entry)
     if method=='full' and (r['dataset']=='multiview' or automatic):cache['candidates'].append({'id':c['id'],'label':c['label'],'matching':matched.model_dump(mode='json'),'scores':scores.model_dump(mode='json')})
    except Exception as exc:v.update(status='error',score=None,error=getattr(exc,'code',type(exc).__name__))
    v['seconds']=time.perf_counter()-tick;record['candidates'].append(v)
   if len(entries)==len(r['candidates']):
    try:record['production_ranking']=[{'id':x.candidate_id,'rank':x.rank} for x in RankingService().rank(entries)];record['rankable']=True
    except Exception as exc:record.update(rankable=False,ranking_error=str(exc))
   else:record['rankable']=False
  except Exception as exc:
   record.update(scope='JD_ERROR',rankable=False,error=getattr(exc,'code',type(exc).__name__))
   record['candidates']=[{'id':c['id'],'label':c['label'],'status':'error','score':None} for c in r['candidates']]
  record['query_seconds']=time.perf_counter()-start
  if provider and provider.unavailable:raise RuntimeError('Semantic unavailable; preserve checkpoint, do not switch method')
  if method=='full' and (r['dataset']=='multiview' or automatic):
   folder=OUT/'structured-cache';folder.mkdir(exist_ok=True)
   with gzip.open(folder/(r['id']+'.json.gz'),'wt',encoding='utf-8') as f:json.dump(integrity.seal_cache(cache,integrity.cache_context(m,r['jd'],r['candidates'],method,automatic)),f,ensure_ascii=False)
  rj.append(target,record)
  if index%2==0 or index==len(rows):print('ENGINE',method,worker,index,'/',len(rows),'last_seconds',round(record['query_seconds'],2),'scope',record['scope'],'rankable',record['rankable'],flush=True)
 print('ENGINE_COMPLETE',method,worker,flush=True)

def keys(c):return tuple(Decimal(str(x)) if x is not None else Decimal('-Infinity') for x in c['keys'])

def ranking_metrics(candidates):
 """Binary relevance, exact expectation under ties; no label-dependent tie break."""
 ranked=sorted(candidates,key=keys,reverse=True);n=len(ranked);total=sum(c['label'] for c in ranked)
 if not total:return {k:None for k in ['ndcg5','ndcg10','p5','map','mrr']}
 groups=[]
 for c in ranked:
  if not groups or groups[-1][0]!=keys(c):groups.append([keys(c),[]])
  groups[-1][1].append(c['label'])
 expected=[];ap=0.;offset=prior=0;mrr=None
 for _,labels in groups:
  q=len(labels);positive=sum(labels);prob=positive/q
  expected.extend([prob]*q)
  for j in range(q):
   expected_before=prior+(j*(positive-1)/(q-1) if q>1 else 0)
   ap+=prob*(expected_before+1)/(offset+j+1)
  if mrr is None and positive:
   denom=math.comb(q,positive)
   mrr=sum(math.comb(q-j-1,positive-1)/denom/(offset+j+1) for j in range(q-positive+1))
  offset+=q;prior+=positive
 def ndcg(k):
  actual=sum(v/math.log2(i+2) for i,v in enumerate(expected[:k]))
  ideal=sum(1/math.log2(i+2) for i in range(min(total,k)))
  return actual/ideal
 out={'ndcg5':ndcg(5),'ndcg10':ndcg(10),'p5':sum(expected[:5])/min(5,n),'map':ap/total,'mrr':mrr}
 if n==2 and total==1:
  positive=next(c for c in candidates if c['label']);negative=next(c for c in candidates if not c['label'])
  out['pairwise']=(1. if keys(positive)>keys(negative) else .5 if keys(positive)==keys(negative) else 0.)
 return out

def records(method):
 if method in {'tfidf','minilm'}:return read(OUT/f'{method}.json')['records']
 rows=[]
 for path in sorted(OUT.glob(f'{method}-worker-*.jsonl')):rows += [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
 require(len(rows)==len({r['id'] for r in rows}), 'Evaluation invariant violated')
 return rows

def eligible(r):return r.get('scope')=='PASS' and r.get('rankable') and bool(r.get('candidates')) and all(c['status']=='success' for c in r['candidates'])

def summarize(rows):
 import numpy as np
 output={'queries':len(rows)}
 for name in ['ndcg5','ndcg10','p5','map','mrr','pairwise']:
  values=[x[name] for x in rows if x.get(name) is not None]
  if not values:continue
  a=np.asarray(values);rng=np.random.default_rng(SEED)
  ci=np.quantile(np.mean(rng.choice(a,size=(2000,len(a)),replace=True),axis=1),[.025,.975]).tolist()
  output[name]={'mean':float(a.mean()),'sd':float(a.std(ddof=1)) if len(a)>1 else None,'bootstrap95':ci,'defined_queries':len(a)}
 return output

def stability():
 m=freeze()
 import numpy as np
 from scipy.stats import kendalltau
 config=m['scoring_config'];base=np.asarray([config['category_weights'][k] for k in FIELDS]);rng=np.random.default_rng(SEED)
 weights=base*rng.uniform(.9,1.1,size=(500,len(base)));weights/=weights.sum(axis=1,keepdims=True)
 pools=[r for r in records('full') if eligible(r)]
 results=[];equal=[]
 def ordinal(cs):
  unique=sorted(set(keys(c) for c in cs));return [unique.index(keys(c)) for c in cs]
 for r in pools:
  cs=r['candidates'];values=[];active=[]
  for c in cs:
   by={x['category']:x for x in c['categories']}
   values.append([float(by[k]['score']) if by[k]['active'] else 0. for k in FIELDS]);active.append([by[k]['active'] for k in FIELDS])
  values=np.asarray(values);active=np.asarray(active)
  def scores(w):return 100*(values*active*w).sum(axis=1)/(active*w).sum(axis=1)
  require(np.allclose(scores(base),[float(c['score']) for c in cs],rtol=0,atol=1e-8), 'Evaluation invariant violated')
  def candidates(w):return [{**c,'keys':[round(float(s),9),*c['keys'][1:]],'score':float(s)} for c,s in zip(cs,scores(w))]
  original=candidates(base);ref=ordinal(original);refmetric=ranking_metrics(original)
  top={c['id'] for c in original if keys(c)==max(map(keys,original))}
  taus=[];unchanged=top_same=0;changes=[]
  for w in weights:
   current=candidates(w);order=ordinal(current)
   if len(set(ref))>1 and len(set(order))>1:taus.append(float(kendalltau(ref,order).statistic))
   unchanged+=order==ref;top_same+=top=={c['id'] for c in current if keys(c)==max(map(keys,current))}
   changes.append(ranking_metrics(current)['ndcg5']-refmetric['ndcg5'])
  eq=candidates(np.ones(6)/6);equal.append({'id':r['id'],'default':refmetric,'equal_weights':ranking_metrics(eq)})
  results.append({'id':r['id'],'dataset':r['dataset'],'tau_defined_trials':len(taus),'mean_kendall_tau_b':float(np.mean(taus)) if taus else None,'unchanged_order_rate':unchanged/500,'unchanged_top1_set_rate':top_same/500,'mean_ndcg5_change':float(np.mean(changes)),'min_ndcg5_change':min(changes),'max_ndcg5_change':max(changes)})
 def avg(k):
  v=[r[k] for r in results if r[k] is not None];return float(np.mean(v)) if v else None
 report={'trials':500,'scope_complete_queries':len(pools),'queries_by_dataset':dict(Counter(r['dataset'] for r in pools)),'sampling':'Independent uniform multiplicative perturbation [0.9,1.1], normalize across six group weights','summary':{k:avg(k) for k in ['mean_kendall_tau_b','unchanged_order_rate','unchanged_top1_set_rate','mean_ndcg5_change']},'per_query':results,'equal_vs_default':{'default':summarize([r['default'] for r in equal]),'equal':summarize([r['equal_weights'] for r in equal])},'note':'Fixed extraction/matching and category snapshots. Tests group weights only, not all evidence factors or semantic thresholds. All-tied tau is undefined, excluded from tau mean; RJDB pools have 2 CVs, not a top-10 retrieval experiment.'}
 save(OUT/'stability.json',report);save(OUT/'weight-perturbations.json',weights.tolist())
 print(json.dumps({k:v for k,v in report.items() if k not in ['per_query','equal_vs_default']},indent=2),flush=True)

def repeat():
 """Repeat a fixed 3 full-engine pools, keeping every candidate and no labels in input."""
 m=freeze()
 import torch;torch.set_num_threads(1)
 from scripts.benchmark_extraction import taxonomy_from
 from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
 from app.services.jd_extractor import JDExtractor
 from app.services.cv_extractor import CVExtractor
 from app.services.matching import MatchingEngine
 from app.services.scoring import ScoringEngine
 from app.services.processing.engine_pipeline import resolve_runtime_scores
 from app.services.document_parser import DocumentParserService
 from app.domain.document import ParsedDocument
 from app.domain.scoring import ScoringConfig
 from app.services.ranking import RankingEntry
 from app.services.ranking.tie_breaker import ranking_key
 provider=SentenceTransformerProvider(cache_dir=str(ROOT/'.semantic-cache'),offline=True);taxonomy=asyncio.run(taxonomy_from(TAX))
 jdex=JDExtractor(taxonomy,semantic=provider);cvex=CVExtractor(taxonomy,semantic=provider);matcher=MatchingEngine(taxonomy,semantic=provider,language_table=read(ROOT/'data/reference/language_conversion_v1.json'));scorer=ScoringEngine();parser=DocumentParserService();config=ScoringConfig.model_validate(m['scoring_config'])
 original={r['id']:r for r in records('full')};checks=[]
 repeat_rows=[r for r in selected('multiview')+selected('rjdb') if eligible(original[r['id']])][:3]
 for r in repeat_rows:
  from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection
  previous=original[r['id']]
  jd=jdex.extract(parser.parse_text(r['jd']).document,document_id=r['id'],automatic='automatic_policy' in previous)
  if 'benchmark_scoring_scope' in previous:
   jd,_=benchmark_scoring_projection(jd)
  old={c['id']:c for c in previous['candidates']}
  for c in r['candidates']:
   cv=cvex.extract(integrity.text_document(c['text']),document_id='cv-'+c['id'])
   matched=matcher.match(jd,cv,reference_date=date.fromisoformat(m['reference_date']),scoring_config=config)
   scored=resolve_runtime_scores(scorer.score(matched,config,config_version='frozen-current-runtime-config',jd_metadata=jd))
   value=str(scored.final_score) if scored.final_score is not None else None
   checks.append({'query_id':r['id'],'candidate_id':c['id'],'score_unchanged':value==old[c['id']]['score'],'numeric_comparison':value is not None,'absolute_score_difference':abs(float(value)-float(old[c['id']]['score'])) if value is not None and old[c['id']]['score'] is not None else None})
 print('REPEAT_COMPLETE',len(checks),flush=True)
 require(not provider.unavailable, 'Evaluation invariant violated')
 save(OUT/'repeatability.json',{'queries':len(repeat_rows),'candidate_checks':len(checks),'unchanged_scores_or_missing_states':sum(c['score_unchanged'] for c in checks),'numeric_checks':sum(c['numeric_comparison'] for c in checks),'checks':checks,'note':'First three eligible pools in the frozen hash order; conditional on score availability. Not a test of model retraining or different hardware.'})

def report():
 m=freeze();allrows={method:records(method) for method in ['tfidf','minilm','full','lexical']}
 results={};perquery=[]
 for dataset in ['multiview','rjdb']:
  methods=['tfidf','minilm','full','lexical'] if dataset=='multiview' else ['tfidf','minilm','full']
  maps={method:{r['id']:r for r in allrows[method] if r['dataset']==dataset} for method in methods}
  expected=set(m['selection'][dataset]);require(all(set(x)==expected for x in maps.values()), 'Evaluation invariant violated')
  common={rid for rid in expected if all(method in {'tfidf','minilm'} or eligible(maps[method][rid]) for method in methods)}
  integrity.comparable_pools(maps,expected)
  ablation_common=common&{rid for rid in expected if eligible(maps['lexical'][rid])} if dataset=='multiview' else set()
  for method in methods:
   pool=list(maps[method].values());valid=[r for r in pool if method in {'tfidf','minilm'} or eligible(r)]
   metrics=[{'id':r['id'],**ranking_metrics(r['candidates'])} for r in valid]
   headline=[{'id':rid,**ranking_metrics(maps[method][rid]['candidates'])} for rid in sorted(common)]
   for r in headline:perquery.append({'dataset':dataset,'method':method,**r})
   values={'headline':summarize(headline),'headline_query_ids':sorted(common),'coverage_conditional':summarize(metrics),'all_eligible':summarize(metrics),'selected_queries':len(pool),'eligible_queries':len(valid),'eligible_rate':len(valid)/len(pool),
    'same_full_engine_subset':summarize([ranking_metrics(maps[method][rid]['candidates']) for rid in sorted(common)]),
    'same_full_lexical_subset':summarize([ranking_metrics(maps[method][rid]['candidates']) for rid in sorted(ablation_common)]) if dataset=='multiview' else None,
    'scope_statuses':dict(Counter(r.get('scope') for r in pool)),'candidate_statuses':dict(Counter(c['status'] for r in pool for c in r['candidates']))}
   if method in {'full','lexical'}:
    values['query_seconds']={'p50':statistics.median(r['query_seconds'] for r in pool),'p95':float(__import__('numpy').quantile([r['query_seconds'] for r in pool],.95)),'note':'During concurrent offline evaluation; not controlled production latency.'}
   results[dataset+'-'+method]=values
 save(OUT/'ranking-metrics.json',results);save(OUT/'per-query-ranking-metrics.json',perquery)
 with (OUT/'ranking-table.csv').open('w',encoding='utf-8-sig',newline='') as f:
  writer=csv.writer(f);writer.writerow(['dataset','method','selected_queries','eligible_queries','headline_queries','NDCG@5','NDCG@10','P@5','MAP','MRR','pairwise_accuracy'])
  for k,v in results.items():writer.writerow([*k.rsplit('-',1),*[v[x] for x in ['selected_queries','eligible_queries']],len(v['headline_query_ids']),*[v['headline'].get(x,{}).get('mean') for x in ['ndcg5','ndcg10','p5','map','mrr','pairwise']]])
 print(json.dumps(results,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('command',choices=['prepare','baseline','engine','stability','repeat','report']);p.add_argument('--method',choices=['tfidf','minilm','full','lexical']);p.add_argument('--worker',type=int,default=0);p.add_argument('--workers',type=int,default=1);a=p.parse_args()
 if a.command=='prepare':prepare()
 elif a.command=='baseline':baseline(a.method)
 elif a.command=='engine':engine(a.method,a.worker,a.workers)
 elif a.command=='stability':stability()
 elif a.command=='repeat':repeat()
 else:report()
