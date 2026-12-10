"""Read-only full local IT JD diagnostic census. No application code or DB writes.

prepare scans raw JD columns and freezes a resumable input manifest.
run extracts requirements-first, retaining full source and per-JD evidence.
"""
import argparse, asyncio, csv, gzip, hashlib, json, os, re, sys, time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TAX=ROOT/'data/taxonomy_runtime/taxonomy_v4.2.0.json'
SOURCES={
 'vietjobs':('data/raw/vietjobs/dataset.csv','job_title','description','requirements_text'),
 'it_job_posting':('data/raw/it_job_posting/dataset.csv','title','description',None),
 'tinix':('data/raw/tinix/dataset.parquet','job_title','job_description','requirements')}
IT_TITLE=re.compile(r'(?i)\b(?:software|web|mobile|android|ios|flutter|backend|back.end|frontend|front.end|full.stack|devops|sre|cloud|database|data|network|cybersecurity|security|embedded|firmware|java|python|php|ruby|golang|react|angular|vue|sap|erp|crm|bi|etl|qa|qc|test|automation|unity|unreal|game|ui|ux|systems?|it|technical)\b|\.net|c#|c\+\+|lập trình|kiểm thử|công nghệ thông tin|an toàn thông tin|an ninh mạng|quản trị (?:hệ thống|mạng)|kỹ sư (?:phần mềm|dữ liệu)|phân tích (?:nghiệp vụ|dữ liệu)|thiết kế (?:ui|ux|giao diện)')
ROLE_HEAD=re.compile(r'(?i)developer|engineer|programmer|architect|admin|analyst|scientist|specialist|consultant|tester|designer|support|helpdesk|devops|sre|lập trình|kiểm thử|kỹ sư|chuyên viên|nhân viên|quản trị|phân tích')
STRONG_TECH_TITLE=re.compile(r'(?i)\b(?:python|java|javascript|typescript|golang|kotlin|flutter|devops|cybersecurity|frontend|backend|fullstack|salesforce|servicenow|sharepoint|sre|etl|ui/ux)\b|\.net|c#|c\+\+')
TECH_FAMILIES=[re.compile(p,re.I) for p in [r'\b(?:python|java|javascript|typescript|golang|csharp|php|ruby|kotlin|swift)\b|c#|c\+\+',r'\b(?:react|angular|vue|spring|django|laravel|node\.js|asp\.net)\b',r'\b(?:sql|mysql|postgresql|mongodb|redis|oracle database)\b',r'\b(?:docker|kubernetes|terraform|ci/cd)\b',r'\b(?:aws|azure|google cloud|gcp)\b',r'\b(?:selenium|cypress|playwright|junit|istqb|test case)\b',r'\b(?:tensorflow|pytorch|machine learning|deep learning)\b',r'\b(?:ccna|ccnp|cisco|active directory|windows server|linux server)\b']]
CORE_IT_BODY=re.compile(r'(?i)lập trình|phát triển phần mềm|software development|software engineer|developer|công nghệ thông tin|quản trị hệ thống|kiểm thử phần mềm|phát triển ứng dụng|computer science|information technology')
NOT_IT=re.compile(r'(?i)mechanical|civil engineer|construction|food|garment|production quality|sales|marketing|tuyển sinh|kinh doanh|bán hàng|nhân sự|nước thải|nhà máy|thực phẩm|may mặc|cơ khí|điện công nghiệp')
REQ_HEAD=re.compile(r'(?i)^(?:requirements?|qualifications?|required (?:skills|experience|qualifications)|candidate (?:requirements|qualifications)|your (?:skills(?: and| &) experience|profile)|skills and experience|must.have|nice.to.have(?:\s*\(plus\))?|preferred(?: qualifications| skills)?|yêu cầu(?: công việc| ứng viên| kỹ năng| tuyển dụng)?|ưu tiên(?: ứng viên)?|kỹ năng(?: yêu cầu| chuyên môn)?|kinh nghiệm(?: yêu cầu)?)\s*[:：]?$')
OTHER_HEAD=re.compile(r'(?i)^(?:job (?:title|summary|description)|description|responsibilities|duties|benefits|why you.ll love working here|top \d+ reasons to join us|about (?:us|the company)|mô tả(?: công việc)?|quyền lợi(?: được hưởng)?|phúc lợi|địa điểm(?: làm việc)?|thông tin liên hệ|cách thức ứng tuyển)\s*[:：]?$')

def dump(path,value):
 path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')

def digest(text):return hashlib.sha256(text.encode('utf8')).hexdigest()

def raw_rows(source):
 path,title,description,requirements=SOURCES[source];path=ROOT/path
 columns=[title,description]+([requirements] if requirements else [])
 if path.suffix=='.csv':
  csv.field_size_limit(32*1024*1024)
  with path.open(encoding='utf-8-sig',newline='') as stream:
   for index,row in enumerate(csv.DictReader(stream)):
    yield index,row.get(title) or '',row.get(description) or '',row.get(requirements) or '' if requirements else ''
 else:
  import pyarrow.parquet as pq
  index=0
  for batch in pq.ParquetFile(path).iter_batches(batch_size=4096,columns=columns):
   for row in batch.to_pylist():
    yield index,row.get(title) or '',row.get(description) or '',row.get(requirements) or ''
    index+=1

def primary_input(description,requirements):
 from data_pipeline.corpus_text import clean_text
 if requirements and requirements.strip():
  text=clean_text(requirements) or ''
  return text,'REQUIREMENTS','SOURCE_REQUIREMENTS_FIELD',[]
 full=clean_text(description) or ''
 ranges=[];offset=0;start=None
 for raw in full.splitlines(keepends=True):
  label=re.sub(r'^\s*(?:#{1,6}|[-*•]|\d+[.)])\s*','',raw.strip()).strip(' *#')
  if REQ_HEAD.fullmatch(label):
   if start is None:start=offset
  elif OTHER_HEAD.fullmatch(label) and start is not None:
   if full[start:offset].strip():ranges.append((start,offset))
   start=None
  offset+=len(raw)
 if start is not None:ranges.append((start,len(full)))
 if ranges:
  return '\n\n'.join(full[a:b].rstrip() for a,b in ranges),'REQUIREMENTS','EXPLICIT_REQUIREMENT_SECTIONS',ranges
 return full,'AUTO','FULL_DOCUMENT_FALLBACK',[]

def prepare(args):
 import pyarrow.parquet as pq
 from scripts.evaluation_integrity import file_digest,source_fingerprint
 from scripts.remaining_jd_audit import title_of,classify_title
 args.output.mkdir(parents=True,exist_ok=False)
 baseline=pq.read_table(ROOT/'data/it_scope_v2/role_filter/final/selected_jobs.parquet',columns=['source_id','source_row_index']).to_pylist()
 accepted={(r['source_id'],r['source_row_index']) for r in baseline}
 pending=pq.read_table(ROOT/'data/it_scope_v2/role_filter/final/scope_review.parquet').to_pylist()
 review={(r['source_id'],r['source_row_index']) for r in pending}
 counts=defaultdict(Counter);seen={};records=[];index=[]
 def add(source,source_index,title,description,requirements,scope,reason,split=None):
  raw_hash=digest(json.dumps([title,description,requirements],ensure_ascii=False))
  text,context,adapter,ranges=primary_input(description,requirements)
  key=(source,raw_hash)
  ref=dict(source=source,row=source_index,scope=scope,reason=reason,split=split)
  if key in seen:
   seen[key]['references'].append(ref);counts[source]['duplicate_records']+=1;return
  identifier=source+'-'+raw_hash[:24]
  row=dict(id=identifier,source=source,title=title,scope=scope,reason=reason,split=split,
   source_sha256=raw_hash,text_sha256=digest(text),text=text,input_context=context,adapter=adapter,
   extracted_section_ranges=ranges,description_raw=description,requirements_raw=requirements,references=[ref])
  seen[key]=row;records.append(row);counts[source]['unique_selected']+=1;counts[source][scope]+=1
  counts[source][adapter]+=1
 for source in SOURCES:
  for n,title,desc,req in raw_rows(source):
   counts[source]['scanned_raw']+=1
   if (source,n) in accepted:scope,reason='CONFIRMED_IT_CORPUS','EXISTING_14_FAMILY_SCOPE'
   elif (source,n) in review:scope,reason='IT_SCOPE_REVIEW','EXISTING_PENDING_SCOPE'
   elif source=='it_job_posting':scope,reason='ADDITIONAL_SOURCE_IT','IT_JOB_POSTING_SOURCE_NOT_PRESELECTED'
   elif (IT_TITLE.search(title) and ROLE_HEAD.search(title)) or STRONG_TECH_TITLE.search(title):
    scope,reason=('IT_SCOPE_REVIEW','TITLE_IT_WITH_NON_IT_SIGNAL') if NOT_IT.search(title) else ('ADDITIONAL_TITLE_IT','TITLE_ROLE_AND_TECH_SIGNAL')
   elif CORE_IT_BODY.search(desc+'\n'+req) and sum(bool(p.search(desc+'\n'+req)) for p in TECH_FAMILIES)>=2:
    scope,reason=('IT_SCOPE_REVIEW','BODY_IT_WITH_NON_IT_TITLE') if NOT_IT.search(title) else ('ADDITIONAL_BODY_IT','CORE_IT_BODY_AND_TWO_TECH_FAMILIES')
   else:continue
   counts[source]['selected_raw']+=1;add(source,n,title,desc,req,scope,reason)
  print(source,dict(counts[source]),flush=True)
 for split in ['dev','test']:
  path=ROOT/f'artifacts/evaluation-data-20261010/sources/rjdb/data/{split}.jsonl'
  with path.open(encoding='utf8') as stream:
   for n,line in enumerate(stream):
    if not line.strip():continue
    # Access only JD; do not inspect CV, Skills, Experiments or relevance fields.
    text=json.loads(line)['Job-Description'];title=title_of(text);decision,reason=classify_title(title)
    source='rjdb';counts[source]['scanned_raw']+=1;counts[source]['selected_raw']+=1
    if decision=='INCLUDE':scope='RJDB_TITLE_IT'
    elif decision=='EXCLUDE':scope='NON_IT_CONTROL'
    elif IT_TITLE.search(title) and ROLE_HEAD.search(title) and not NOT_IT.search(title):scope='ADDITIONAL_TITLE_IT'
    else:scope='IT_SCOPE_REVIEW'
    add(source,n,title,text,'',scope,reason,split)
 print('rjdb',dict(counts['rjdb']),flush=True)
 with gzip.open(args.output/'inputs.jsonl.gz','wt',encoding='utf8') as stream:
  for row in records:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
 for row in records:index.append({k:v for k,v in row.items() if k not in {'text','description_raw','requirements_raw'}})
 dump(args.output/'inventory.json',dict(counts={k:dict(v) for k,v in counts.items()},records=index))
 inputs=[ROOT/v[0] for v in SOURCES.values()]+[ROOT/f'artifacts/evaluation-data-20261010/sources/rjdb/data/{s}.jsonl' for s in ['dev','test']]+[args.taxonomy]
 fingerprint,code=source_fingerprint(ROOT)
 dump(args.output/'manifest.json',dict(kind='FULL_LOCAL_IT_DEVELOPMENT_DIAGNOSTIC_NOT_GOLD_OR_RANKING',
  source_fingerprint=fingerprint,code_hashes=code,taxonomy=str(args.taxonomy.resolve()),
  input_hashes={str(p.relative_to(ROOT)):file_digest(p) for p in inputs},records=len(records),
  prepared_input_sha256=file_digest(args.output/'inputs.jsonl.gz'),
  policy='All existing 14-family IT selections, pending scope, broad additional IT titles and body-confirmed generic titles, entire IT Job Posting and entire RJDB with scope strata; no success-based filtering. Requirements fields preferred; otherwise explicit requirement sections; AUTO full-document fallback.',
  rjdb_test_disposition='INSPECTED_FOR_DIAGNOSTICS_NOT_UNTOUCHED_HOLDOUT',condition='LEXICAL_NO_MODEL',
  scoring='No CV matching or ranking; published scope validation only; no invented recruiter confirmations. Taxonomy 4.2 is a local VALIDATED candidate, not deployed Mongo default.'))
 print('PREPARED',len(records),flush=True)

def replay(args):
 """Freeze identical historical inputs under current code; never mix resumptions."""
 import shutil
 from scripts.evaluation_integrity import file_digest, source_fingerprint, runtime_context
 source=args.from_run.resolve()
 manifest=json.loads((source/'manifest.json').read_text(encoding='utf8'))
 assert file_digest(source/'inputs.jsonl.gz')==manifest['prepared_input_sha256'], 'Historical inputs changed'
 rows=[json.loads(line) for line in gzip.open(source/'inputs.jsonl.gz','rt',encoding='utf8')]
 assert len(rows)==len({r['id'] for r in rows})==manifest['records']
 assert all(digest(r['text'])==r['text_sha256'] for r in rows)
 assert all(file_digest(ROOT/p)==h for p,h in manifest['input_hashes'].items()), 'Historical source/taxonomy changed'
 args.output.mkdir(parents=True,exist_ok=False)
 for name in ('inputs.jsonl.gz','inventory.json'):
  shutil.copyfile(source/name,args.output/name)
 from app.services.jd_extractor.structure import EXTRACTOR_VERSION
 from app.services.taxonomy_normalization import NORMALIZATION_VERSION
 from app.services.matching.models import MATCHER_VERSION
 from app.services.scoring.models import SCORER_VERSION
 fingerprint,code=source_fingerprint(ROOT)
 original_taxonomy=Path(manifest['taxonomy'])
 hashes=dict(manifest['input_hashes'])
 if args.taxonomy.resolve()!=original_taxonomy.resolve():
  hashes.pop(str(original_taxonomy.relative_to(ROOT)),None)
  hashes[str(args.taxonomy.resolve().relative_to(ROOT))]=file_digest(args.taxonomy)
 updated={**manifest,'source_fingerprint':fingerprint,'code_hashes':code,
  'input_hashes':hashes,'taxonomy':str(args.taxonomy.resolve()),'runtime':runtime_context(),
  'parent_manifest_sha256':file_digest(source/'manifest.json'),
  'frozen_replay':True,'reference_date':None,'seed':None,
  'command':sys.argv,'condition':'LEXICAL_NO_MODEL',
  'versions':{'extractor':EXTRACTOR_VERSION,'normalizer':NORMALIZATION_VERSION,'matcher':MATCHER_VERSION,'scorer':SCORER_VERSION},
  'comparison':'Same IDs, adapted text hashes, raw source hashes, strata and adapter; no re-selection.'}
 dump(args.output/'manifest.json',updated)
 print('FROZEN_REPLAY',len(rows),flush=True)

_ENGINE=None;_OUT=None

def initialize(taxonomy,output):
 global _ENGINE,_OUT
 os.environ['OMP_NUM_THREADS']='1';os.environ['MKL_NUM_THREADS']='1'
 from scripts.benchmark_extraction import taxonomy_from
 from app.services.jd_extractor import JDExtractor
 _ENGINE=JDExtractor(asyncio.run(taxonomy_from(Path(taxonomy))));_OUT=Path(output)

WORDS={'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10,'a':1,'an':1,'một':1,'hai':2,'ba':3,'bốn':4,'năm':5,'sáu':6,'bảy':7,'tám':8,'chín':9,'mười':10}
NUM=r'(?:\d+(?:[.,]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|an?|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)'
QUANTITY=re.compile(r'(?<!\w)(?P<n>'+NUM+r')(?:\s*(?:[-–—]|đến|to)\s*(?P<upper>'+NUM+r'))?\s*\+?\s*[-–]?\s*(?P<unit>years?|months?|năm|tháng)(?!\w)',re.I)

def number(s):return WORDS[s.casefold()] if s.casefold() in WORDS else float(s.replace(',','.'))

def quantity_probes(value,text):
 probes=[]
 for match in QUANTITY.finditer(text):
  n=number(match['n']);unit=match['unit'].casefold();months=n*(12 if unit in ('year','years','năm') else 1)
  a=text.rfind('\n',0,match.start())+1;b=text.find('\n',match.end());b=len(text) if b<0 else b
  line=text[a:b];suffix=text[match.end():min(b,match.end()+45)]
  professional=bool(re.search(r'(?i)kinh nghiệm|experience|lập trình|developer|engineer|Python|Java|\.NET|testing|kiểm thử',line))
  nonprofessional=bool(re.match(r'(?i)\s*(?:degree|old|of age|tuổi|đào tạo|thử việc|lương|salary|bonus|nghỉ phép)\b',suffix)) or n>70
  atoms=[];scoped=[]
  for atom in value.requirement_atoms:
   if not any(e.start<=match.start() and match.end()<=e.end for e in atom.evidence):continue
   constraints=[atom.skill_duration,atom.experience_constraint.duration if atom.experience_constraint else None]
   if any(c and abs(c.value*(12 if c.unit in ('year','years') else 1)-months)<1e-8 for c in constraints):atoms.append(atom.id)
   if atom.unsupported_scope:scoped.append(atom.id)
  state='NONPROFESSIONAL' if nonprofessional else 'STRUCTURED' if atoms else 'SCOPED_REVIEW' if scoped else 'UNBOUND_PROFESSIONAL' if professional else 'UNCLASSIFIED_QUANTITY'
  probes.append(dict(raw=match.group(),start=match.start(),end=match.end(),months=months,state=state,atom_ids=atoms,unsupported_ids=scoped,context=line[:1000]))
 return probes

def work(row):
 from scripts.evaluation_integrity import text_document
 from scripts.remaining_jd_audit import audit_extraction,atom_ids,descendants
 started=time.perf_counter();text=row['text'];record={k:row[k] for k in ['id','source','title','scope','adapter','text_sha256','source_sha256']}
 stage='canonicalize'
 try:
  document=text_document(text)
  stage='extract'
  value=_ENGINE.extract(document,document_id=row['id'],input_context=row['input_context'])
  stage='audit'
  audited=audit_extraction(value,text);audited.pop('quantities',None)
  audited['quantities']=quantity_probes(value,text)
  ids={i for c in value.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED') for i in atom_ids(c.expression)}
  atoms={a.id:a for a in value.requirement_atoms};mentions={m.id:m for m in value.mentions};mids={mid for aid in ids for mid in atoms[aid].mention_ids}
  unknown=[dict(surface=m.surface,entity_type=m.entity_type.value,start=m.evidence.start,end=m.evidence.end,
   reasons=m.detection_reasons) for m in value.mentions if m.id in mids and m.concept_id is None]
  issues=[]
  for c in value.requirement_clauses:
   if c.requiredness not in ('REQUIRED','PREFERRED'):continue
   source=' '.join(e.text for e in c.evidence);nodes=list(descendants(c.expression))
   if any(n.type=='AMBIGUOUS' and not n.children for n in nodes):issues.append(dict(code='EMPTY_AMBIGUOUS_OR_UNRECOGNIZED',clause_id=c.id,text=source))
   if any(n.type=='AMBIGUOUS' for n in nodes) and re.search(r'\([^)]*(?:,|\bor\b|hoặc)[^)]*\)',source,re.I):issues.append(dict(code='PARENTHETICAL_GROUP_PROBE',clause_id=c.id,text=source))
   if re.search(r'(?i)^\s*(?:không\s+(?:cần|yêu cầu|bắt buộc)|no\s+experience\b.*\brequired)|\b(?:is|are)\s+not\s+required\b',source):issues.append(dict(code='ACTIVE_EXEMPTION_PROBE',clause_id=c.id,text=source))
   for aid in atom_ids(c.expression):
    atom=atoms[aid]
    if atom.experience_constraint and atom.experience_constraint.role_mention_id is None and any(mentions[mid].entity_type=='ROLE' for mid in atom.mention_ids):issues.append(dict(code='MULTI_ROLE_DURATION_UNBOUND_PROBE',clause_id=c.id,text=source))
  for m in unknown:
   surface=m['surface']
   if re.search(r'(?i)https?://|www\.|\.(?:com|vn)\b',surface) or re.fullmatch(r'(?i)v\d+(?:\.\d+)*[.]?|v[.]?v[.]?',surface):issues.append(dict(code='UNKNOWN_METADATA_TOKEN_PROBE',mention=m,text=surface))
   if len(surface)>100 or re.search(r'[.!?]\s+[A-ZĐ]',surface):issues.append(dict(code='MENTION_BOUNDARY_PROBE',mention=m,text=surface))
  payload=dict(input=row,extraction=value.model_dump(mode='json'),audit=audited,unknown_active=unknown,probes=issues)
  record.update(primary=audited['primary'],clauses=len(audited['active_clauses']),blocked=sum(bool(c['all_blockers']) for c in audited['active_clauses']),
   blocker_counts=dict(Counter(code for c in audited['active_clauses'] for code in c['all_blockers'])),
   unknown=len(unknown),quantity_counts=dict(Counter(q['state'] for q in audited['quantities'])),probe_counts=dict(Counter(q['code'] for q in issues)))
 except Exception as exc:
  import traceback
  record.update(error=type(exc).__name__,message=str(exc),technical_stage=stage,traceback=traceback.format_exc());payload=dict(input=row,error=record)
 record['seconds']=round(time.perf_counter()-started,4)
 with gzip.open(_OUT/'details'/(row['id']+'.json.gz'),'wt',encoding='utf8',compresslevel=3) as stream:json.dump(payload,stream,ensure_ascii=False,separators=(',',':'))
 return record

def run(args):
 from scripts.evaluation_integrity import source_fingerprint,file_digest
 manifest=json.loads((args.output/'manifest.json').read_text(encoding='utf8'))
 assert source_fingerprint(ROOT)[0]==manifest['source_fingerprint'],'Source changed; create new frozen run'
 assert args.taxonomy.resolve()==Path(manifest['taxonomy']).resolve(), 'Taxonomy argument differs from frozen manifest'
 if 'runtime' in manifest:
  from scripts.evaluation_integrity import runtime_context
  assert runtime_context()==manifest['runtime'], 'Runtime changed; create new frozen run'
 assert file_digest(args.output/'inputs.jsonl.gz')==manifest['prepared_input_sha256']
 assert all(file_digest(ROOT/p)==h for p,h in manifest['input_hashes'].items())
 rows=[json.loads(line) for line in gzip.open(args.output/'inputs.jsonl.gz','rt',encoding='utf8')]
 if args.limit:rows=rows[:args.limit]
 (args.output/'details').mkdir(exist_ok=True)
 path=args.output/('pilot.jsonl' if args.limit else 'results.jsonl')
 old=[json.loads(s) for s in path.read_text(encoding='utf8').splitlines() if s.strip()] if path.exists() else []
 done={r['id'] for r in old};todo=iter(r for r in rows if r['id'] not in done)
 begun=time.perf_counter();count=len(done)
 with ProcessPoolExecutor(max_workers=args.workers,initializer=initialize,initargs=(str(args.taxonomy),str(args.output))) as pool,path.open('a',encoding='utf8',buffering=1) as stream:
  futures={}
  def fill():
   while len(futures)<args.workers*3:
    row=next(todo,None)
    if row is None:break
    futures[pool.submit(work,row)]=row['id']
  fill()
  while futures:
   ready,_=wait(futures,timeout=20,return_when=FIRST_COMPLETED)
   if not ready:print('HEARTBEAT',count,'/',len(rows),'elapsed',round(time.perf_counter()-begun),flush=True)
   for future in ready:
    result=future.result();futures.pop(future);stream.write(json.dumps(result,ensure_ascii=False)+'\n');count+=1
    if count%100==0 or count==len(rows):print('DONE',count,'/',len(rows),'elapsed',round(time.perf_counter()-begun),flush=True)
   fill()
 assert source_fingerprint(ROOT)[0]==manifest['source_fingerprint'],'Source changed during run'
 assert all(file_digest(ROOT/p)==h for p,h in manifest['input_hashes'].items())
 if not args.limit:
  records=[json.loads(s) for s in path.read_text(encoding='utf8').splitlines() if s.strip()]
  assert len(records)==len({r['id'] for r in records})==len(rows)
  report={}
  for source in SOURCES.keys()|{'rjdb'}:
   selected=[r for r in records if r['source']==source];strata={}
   for scope in sorted({r['scope'] for r in selected}):
    group=[r for r in selected if r['scope']==scope]
    strata[scope]=dict(jobs=len(group),passed=sum(r.get('primary')=='PASS' for r in group),errors=sum('error' in r for r in group),
     primary=dict(Counter(r.get('primary','EXTRACTION_ERROR') for r in group)),clauses=sum(r.get('clauses',0) for r in group),blocked=sum(r.get('blocked',0) for r in group),
     blockers=dict(sum((Counter(r.get('blocker_counts',{})) for r in group),Counter())),quantities=dict(sum((Counter(r.get('quantity_counts',{})) for r in group),Counter())),probes=dict(sum((Counter(r.get('probe_counts',{})) for r in group),Counter())))
   report[source]=strata
  dump(args.output/'report.json',dict(source_fingerprint=manifest['source_fingerprint'],total=len(records),sources=report,manifest_sha256=file_digest(args.output/'manifest.json'),complete=True))
 print('COMPLETE',count,flush=True)

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['prepare','replay','run'])
 parser.add_argument('--output',type=Path,required=True);parser.add_argument('--taxonomy',type=Path,default=TAX)
 parser.add_argument('--from-run',type=Path)
 parser.add_argument('--workers',type=int,default=4);parser.add_argument('--limit',type=int,default=0)
 args=parser.parse_args()
 if args.command=='prepare':prepare(args)
 elif args.command=='replay':replay(args)
 else:run(args)
