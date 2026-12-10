"""Text-only IT subset selection and fresh extraction, without using gold to filter."""
import argparse,asyncio,hashlib,json,re,time
from collections import Counter,defaultdict
from pathlib import Path
from scripts.rjdb_experiment import ROOT,write_new,append,file_hash,fingerprint
from scripts import skillspan_experiment as ss
from scripts import green_dotin_experiment as gd

OUT=ROOT/'artifacts/it-subset-experiment-20261016'
ROLE=re.compile(r'\b(?:software|web|mobile|frontend|front.end|backend|back.end|full.stack|devops|cloud|data|machine learning|network|systems?|database|security|qa|test|automation)\s+(?:engineer|developer|architect|administrator|scientist)|\b(?:programmer|software development|web development|information technology|computer science|cybersecurity|data engineering)\b',re.I)
TERMS={
 'python':r'\bpython\b','java':r'\bjava\b','javascript':r'\b(?:javascript|typescript)\b',
 'dotnet':r'\b(?:\.net|asp\.net|c#)\b','cpp':r'(?<!\w)c\+\+(?!\w)',
 'web-framework':r'\b(?:react(?:js)?|angular(?:js)?|vue(?:js)?|django|flask|spring boot|node\.?js)\b',
 'sql':r'\b(?:sql|mysql|postgresql|postgres|mongodb|oracle database|sql server)\b',
 'cloud':r'\b(?:aws|azure|gcp|amazon web services|google cloud)\b',
 'containers':r'\b(?:docker|kubernetes|terraform|ansible)\b',
 'os':r'\b(?:linux|unix)\b','source-control':r'\b(?:git|github|gitlab)\b',
 'ml':r'\b(?:machine learning|deep learning|tensorflow|pytorch|natural language processing)\b',
 'programming':r'\b(?:programming|coding|restful|rest api|microservices|algorithm|algorithms)\b',
 'network':r'\b(?:tcp/ip|ccna|ccnp|cisco|firewall|firewalls)\b',
 'testing':r'\b(?:selenium|junit|cypress|pytest|test automation)\b',
 'mobile':r'\b(?:android|ios|swift|kotlin|flutter)\b',
 'php':r'\bphp\b','ruby':r'\bruby\b','scala':r'\bscala\b'}
PATTERNS={k:re.compile(v,re.I) for k,v in TERMS.items()}

def reason(text):
    hits=sorted(k for k,p in PATTERNS.items() if p.search(text))
    role=bool(ROLE.search(text))
    return {'selected':role or len(hits)>=2,'role_signal':role,'technology_families':hits}

def inputs():
    raw=ss.load('test');groups=defaultdict(list)
    for i,r in enumerate(raw):groups[(r['source'],r['idx'])].append((i,r))
    rows=[];selection=[]
    for (source,idx),members in groups.items():
        decision=reason('\n'.join(ss.reconstruct(r['tokens'])[0] for _,r in members))
        for i,r in members:
            text,offsets=ss.reconstruct(r['tokens'])
            selection.append({'dataset':'skillspan','id':f'skillspan-test-{i}','row':i,'source':source,
                'source_idx':idx,'selection_unit':'source_idx_group',**decision})
            if decision['selected']:rows.append({'dataset':'skillspan','id':f'skillspan-test-{i}',
                'row':i,'text':text,'labels':sorted(ss.gold_spans(r,offsets))})
    for dataset,records in [('green',gd.green('test')),('dotin',gd.dotin('test'))]:
        for r in records:
            decision=reason(r['text'])
            if dataset=='green':
                # A single explicit technology is meaningful in a short sentence;
                # full documents require two families to avoid incidental mentions.
                decision['selected']=decision['role_signal'] or bool(decision['technology_families'])
            selection.append({'dataset':dataset,'id':r['id'],'selection_unit':'sentence' if dataset=='green' else 'document',**decision})
            if decision['selected']:rows.append({'dataset':dataset,**r})
    return rows,selection

def prepare():
    OUT.mkdir(exist_ok=True)
    rows,selection=inputs()
    source_files=[ss.SOURCE/'test.json',*gd.source_paths()]
    manifest={'protocol':'TEXT_ONLY_IT_SUBSET_V1','runner_sha256':file_hash(__file__),
        'code_fingerprint':fingerprint()[0],'taxonomy_sha256':file_hash(gd.TAXONOMY),
        'sources':{str(p.relative_to(ROOT)):file_hash(p) for p in source_files},
        'filter':{'role_regex':ROLE.pattern,'technology_family_regex':TERMS,'rule':'role signal OR >=2 distinct technology families for groups/documents; Green sentences need >=1 family; no gold/predictions used'},
        'selection':selection,'selected_counts':dict(Counter(r['dataset'] for r in rows)),
        'note':'SkillSpan groups by (source,idx) within test, retains all group sentences. Green only has sentence IDs, no document reconstruction. Dotin uses full text. Not human verified IT labels.'}
    write_new(OUT/'manifest.json',manifest)
    print(json.dumps(manifest['selected_counts']))

def verify():
    m=json.loads((OUT/'manifest.json').read_text(encoding='utf-8'))
    assert m['runner_sha256']==file_hash(__file__) and m['code_fingerprint']==fingerprint()[0]
    assert m['taxonomy_sha256']==file_hash(gd.TAXONOMY)
    assert all(file_hash(ROOT/p)==h for p,h in m['sources'].items())
    rows,selection=inputs();assert selection==m['selection']
    return rows,m

def prediction_spans(mentions,text,prefix,dataset,scope='skills'):
    """One union per source span, optionally independent of entity type."""
    if scope not in {'skills','all_mentions'}:raise ValueError('Unknown prediction scope')
    by_type=defaultdict(set)
    for mention in mentions:
        kind=mention.entity_type.value
        if scope=='skills' and kind not in gd.SKILLS:continue
        a,b=mention.evidence.start-len(prefix),mention.evidence.end-len(prefix)
        if b<=0:continue # Adapter-only heading, outside original source text.
        assert 0<=a<b<=len(text) and text[a:b]==mention.surface
        span=(a,b) if dataset=='skillspan' else gd.trim_span(text,a,b)
        if span:by_type[kind].add(span)
    return set().union(*by_type.values()) if by_type else set(),dict(by_type)

def run(method,*,prediction_scope='skills'):
    rows,m=verify()
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    from app.services.cv_extractor import CVExtractor
    from app.domain.document import ParsedDocument
    taxonomy=asyncio.run(taxonomy_from(gd.TAXONOMY));provider=None
    if method=='semantic':
        from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
        from app.services.semantic.sections import JD_PROTOTYPES,CV_PROTOTYPES
        provider=SentenceTransformerProvider(cache_dir=str(ROOT/'.semantic-cache'),offline=True)
        labels=[label for c in sorted(taxonomy.by_id.values(),key=lambda c:c['concept_id']) if c['entity_type'] in gd.SKILLS for label in dict.fromkeys([c['canonical'],*c.get('aliases',[])])]
        provider.rank_many(['warmup'],labels,cache_key=(taxonomy.version,'skill-normalization-v2'))
        for kind,prototypes in [('JD',JD_PROTOTYPES),('CV',CV_PROTOTYPES)]:
            provider.rank_many(['warmup'],[p for group in prototypes.values() for p in group],cache_key=('sections-v1',kind))
        if provider.unavailable:raise RuntimeError('Semantic unavailable')
    jd,cv=JDExtractor(taxonomy,semantic=provider),CVExtractor(taxonomy,semantic=provider)
    for dataset,condition in [('skillspan','requirements'),('green','raw'),('green','requirements'),('dotin','document')]:
        path=OUT/f'{dataset}-test-{condition}-{method}.jsonl'
        old=[json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []
        done={r['id'] for r in old};selected=[r for r in rows if r['dataset']==dataset]
        assert len(done)==len(old) and done<={r['id'] for r in selected}
        for i,r in enumerate(selected,1):
            if r['id'] in done:continue
            text=r['text'];prefix=ss.PREFIX if condition=='requirements' else '';started=time.perf_counter()
            record={'id':r['id'],'dataset':dataset,'condition':condition,'method':method,
                'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'text_length':len(text)}
            try:
                result=(cv if dataset=='dotin' else jd).extract(ParsedDocument(canonical_text=prefix+text,parsing_method='TEXT'),document_id=r['id'])
                spans,by_type=prediction_spans(result.mentions,text,prefix,dataset,prediction_scope)
                record.update(status='success',predicted=sorted(spans))
                if prediction_scope=='all_mentions':
                    record.update(prediction_scope=prediction_scope,predicted_by_type={k:sorted(v) for k,v in sorted(by_type.items())},
                        predicted_skill_only=sorted(set().union(*(v for k,v in by_type.items() if k in gd.SKILLS)) if any(k in gd.SKILLS for k in by_type) else set()))
            except Exception as e:record.update(status='error',predicted=[],error=type(e).__name__)
            kinds={'SKILL'} if dataset=='green' else {'Tech Tools','Soft Skills','Job Specific Skills'}
            gold=r['labels'] if dataset=='skillspan' else [(a,b) for k,a,b in r['labels'] if k in kinds]
            record.update(gold=sorted(set(map(tuple,gold))),seconds=time.perf_counter()-started)
            append(path,record)
            if provider and provider.unavailable:raise RuntimeError('Semantic failed')
            if i%100==0 or i==len(selected):print(f'{dataset} {condition} {method} {i}/{len(selected)}',flush=True)
    write_new(OUT/f'{method}-metadata.json',{'model_revision':provider.model_revision if provider else None,'offline':True})

def report():
    selected,m=verify();results={};total=0;errors=0
    lines=['# Benchmark tập test có dấu hiệu IT','',
        'Lọc bằng văn bản đầu vào: có tên vai trò/chuyên ngành IT rõ, hoặc ít nhất hai họ công nghệ trong nhóm câu/tài liệu; riêng câu ngắn Green chỉ cần một họ công nghệ rõ. Bộ quy tắc lưu ở manifest. Không dùng gold, prediction hay điểm số để chọn mẫu. Đây là tập có dấu hiệu IT theo luật, chưa được người gán nhãn xác nhận.','',
        'SkillSpan: chọn nhóm (source, idx) trong test rồi giữ mọi câu trong nhóm, bao gồm câu không có kỹ năng. Green: lọc câu vì không có ranh giới JD; kết quả chỉ đại diện câu có dấu hiệu IT rõ. Dotin: lọc toàn văn CV. Excel/Office đơn lẻ không đủ để chọn.','',
        '| Tập | Tổng test | Được chọn | Tỷ lệ |','|---|---:|---:|---:|']
    for dataset in ('skillspan','green','dotin'):
        n=sum(r['dataset']==dataset for r in m['selection']);s=m['selected_counts'].get(dataset,0)
        lines.append(f'| {dataset} | {n} | {s} | {100*s/n:.2f}% |')
    lines+=['','Đã gọi lại extractor trên từng mẫu được chọn. So sánh với prediction lưu từ lần chạy toàn bộ cùng bản mã; không huấn luyện hoặc chỉnh thuật toán sau lọc.','',
        '| Cấu hình | Mẫu | TP/FP/FN | P (%) | R (%) | F1 tập IT (%) | F1 toàn bộ test (%) |',
        '|---|---:|---|---:|---:|---:|---:|']
    for dataset,condition in [('skillspan','requirements'),('green','raw'),('green','requirements'),('dotin','document')]:
        for method in ('lexical','semantic'):
            key=f'{dataset}-test-{condition}-{method}';path=OUT/f'{key}.jsonl'
            rows=[json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
            assert len(rows)==len({r['id'] for r in rows})==m['selected_counts'][dataset]
            assert {r['id'] for r in rows}=={r['id'] for r in selected if r['dataset']==dataset}
            if dataset=='skillspan':
                base=ROOT/'artifacts/skillspan-extraction-fix-20261016'/f'{method}-test.jsonl'
                old={f"skillspan-test-{r['row']}":r for r in map(json.loads,base.read_text(encoding='utf-8').splitlines())}
            else:
                base=ROOT/'artifacts/green-dotin-extraction-fix-20261016'/f'{key}.jsonl'
                old={r['id']:r for r in map(json.loads,base.read_text(encoding='utf-8').splitlines())}
            from scripts.extraction_comparison_report import spans
            c=Counter(tp=0,fp=0,fn=0);full=Counter(tp=0,fp=0,fn=0);different=0
            for row in rows:
                p,g=spans(old[row['id']]);assert g==set(map(tuple,row['gold']))
                different+=p!=set(map(tuple,row['predicted']))
                c.update(ss.counts(row['predicted'],row['gold']))
            for row in old.values():full.update(ss.counts(*spans(row)))
            v=ss.metrics(c);f=ss.metrics(full);e=sum(r['status']=='error' for r in rows)
            total+=len(rows);errors+=e
            results[key]={'samples':len(rows),'subset':v,'full_test':f,'fresh_prediction_differences':different,'execution_errors':e,'prediction_sha256':file_hash(path)}
            lines.append(f"| {key} | {len(rows)} | {v['tp']}/{v['fp']}/{v['fn']} | {100*v['precision']:.2f} | {100*v['recall']:.2f} | {100*v['f1']:.2f} | {100*f['f1']:.2f} |")
    d=[json.loads(s) for s in (OUT/'dotin-test-document-semantic.jsonl').read_text(encoding='utf-8').splitlines()]
    d=[r for r in d if r['id']!='dotin-test-Kaggle_24'];c=Counter(tp=0,fp=0,fn=0)
    for r in d:c.update(ss.counts(r['predicted'],r['gold']))
    sensitivity={'samples':len(d),**ss.metrics(c)}
    lines+=['',f"Dotin semantic sau loại CV test trùng train (nếu nằm trong tập chọn): {len(d)} CV, F1={100*sensitivity['f1']:.2f}%.",'',
        f'Kiểm chứng: {total} lượt trích xuất mới; {errors} lỗi thực thi. Số khác biệt prediction so với lần chạy toàn bộ nằm trong metrics.json.',
        '', '## Cách diễn giải','',
        'Đây là phân tích theo miền sau khi đã xem kết quả test, không phải test độc lập mới. Bộ lọc có thể bỏ sót tài liệu IT ít từ khóa và chọn nhầm vai trò ngoài IT có nhiều công nghệ. Không chọn ngưỡng lọc theo F1. Green lọc từng câu có thể làm tập dễ hơn và không giữ các câu chung trong cùng JD. Không so trực tiếp kết quả này với các bài báo dùng toàn bộ dữ liệu. Các câu còn rỗng gold được giữ nguyên.',
        '', 'Chỉ số chính giữ nguyên micro exact span hợp nhóm kỹ năng. SkillSpan giữ tiền tố Requirements như benchmark trước; Green báo cả raw và Requirements; Dotin dùng văn bản XML đầy đủ, không thêm heading. Không chứng minh chất lượng xếp hạng CV–JD.',
        '', '## Tự chạy','', 'Tại E:\\CV_JD_MATCHING, dùng thư mục kết quả mới nếu muốn chạy độc lập (đổi OUT trong bản sao script):','',
        '```powershell','.\\.venv\\Scripts\\python.exe -m scripts.it_subset_experiment prepare',
        '.\\.venv\\Scripts\\python.exe -m scripts.it_subset_experiment run --method lexical',
        '.\\.venv\\Scripts\\python.exe -m scripts.it_subset_experiment run --method semantic',
        '.\\.venv\\Scripts\\python.exe -m scripts.it_subset_experiment report','```']
    write_new(OUT/'metrics.json',{'conditions':results,'dotin_dedup_sensitivity':sensitivity,'fresh_extractions':total,'execution_errors':errors})
    with (OUT/'BAO_CAO_IT.md').open('x',encoding='utf-8') as f:f.write('\n'.join(lines)+'\n')
    write_new(OUT/'verification.json',{'code_fingerprint':fingerprint()[0],'hashes':{p.name:file_hash(p) for p in OUT.iterdir() if p.is_file()},'records':total,'errors':errors})
    print(json.dumps(results,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['prepare','run','report']);p.add_argument('--method',choices=['lexical','semantic'],default='semantic');a=p.parse_args()
    {'prepare':prepare,'run':lambda:run(a.method),'report':report}[a.command]()
