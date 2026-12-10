"""Frozen Green sentence / Dotin document skill-span benchmarks; no training."""
import argparse
import asyncio
from collections import Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import zipfile
from scripts.rjdb_experiment import ROOT, fingerprint, file_hash, write_new, append, normalize
from scripts.skillspan_experiment import reconstruct, metrics, counts

DATA=ROOT/'artifacts/extraction-datasets-20261015'
TAXONOMY=ROOT/'data/taxonomy_runtime/taxonomy_v3.9.0.json'
SKILLS={'TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY'}


def trim_span(text,a,b):
    while a<b and text[a].isspace():a+=1
    while b>a and text[b-1].isspace():b-=1
    return (a,b) if a<b else None


def xml_document(payload):
    if b'<!DOCTYPE' in payload.upper() or b'<!ENTITY' in payload.upper():
        raise ValueError('XML DTD/entities unsupported')
    root=ET.fromstring(payload)
    if root.tag!='cv':raise ValueError('Unexpected XML schema')
    pieces,spans=[],[]
    position=0
    def add(value):
        nonlocal position
        pieces.append(value or '')
        position+=len(value or '')
    def walk(node):
        start=position
        add(node.text)
        for child in node:
            walk(child)
            add(child.tail)
        if node.tag=='label':spans.append((node.attrib['type'],start,position))
    walk(root)
    text=''.join(pieces)
    assert text==''.join(root.itertext())
    labels=[]
    for kind,a,b in spans:
        trimmed=trim_span(text,a,b)
        if trimmed:labels.append((kind,*trimmed))
    return text,labels


def typed_bio(tags,offsets):
    if len(tags)!=len(offsets):raise ValueError('Token/tag length mismatch')
    result=[]
    current,start=None,None
    orphan=0
    for i,tag in enumerate([*tags,'O']):
        if tag=='O':prefix,kind='O',None
        elif tag.startswith(('B-','I-')):prefix,kind=tag.split('-',1)
        else:raise ValueError('Invalid typed BIO')
        if current is not None and (prefix!='I' or kind!=current):
            result.append((current,offsets[start][0],offsets[i-1][1]))
            current,start=None,None
        if prefix=='B' or prefix=='I' and current is None:
            orphan+=prefix=='I'
            current,start=kind,i
    return result,orphan


def green(split):
    rows=[]
    for i,line in enumerate((DATA/'green/huggingface'/f'{split}.json').read_text(encoding='utf-8').splitlines()):
        raw=json.loads(line)
        text,offsets=reconstruct(raw['tokens'])
        labels,orphan=typed_bio(raw['tags_skill'],offsets)
        rows.append({'id':f'green-{split}-{i:05d}','text':text,'labels':labels,'offsets':offsets,'orphan_I':orphan})
    return rows


def dotin(split):
    name='545_cvs_train_v2.zip' if split=='train' else 'set_aside_test_v2_50cvs.zip'
    rows=[]
    with zipfile.ZipFile(DATA/'dotin'/name) as archive:
        members=sorted(n for n in archive.namelist() if n.endswith('.xml') and not n.startswith('__MACOSX/'))
        for member in members:
            if archive.getinfo(member).file_size>2_000_000:raise ValueError('Oversized XML')
            text,labels=xml_document(archive.read(member))
            rows.append({'id':f'dotin-{split}-{Path(member).stem}','member':member,'text':text,'labels':labels})
    return rows


def source_paths():
    return [DATA/'green/huggingface'/f'{split}.json' for split in ('train','dev','test')]+[
        DATA/'dotin'/name for name in ('545_cvs_train_v2.zip','set_aside_test_v2_50cvs.zip')]


def prepare(args):
    train,test=dotin('train'),dotin('test')
    test_hashes={normalize(r['text']) for r in test}
    eligible=[r for r in train if normalize(r['text']) not in test_hashes]
    dev=sorted(eligible,key=lambda r:hashlib.sha256(r['text'].encode()).hexdigest())[:20]
    from app.services.jd_extractor.structure import EXTRACTOR_VERSION as jd
    from app.services.cv_extractor.structure import EXTRACTOR_VERSION as cv
    from app.services.taxonomy_normalization import NORMALIZATION_VERSION
    manifest={'protocol':'GREEN_DOTIN_SKILL_SPANS_V1','prepared_at':datetime.now(timezone.utc).isoformat(),
        'code_fingerprint':fingerprint()[0],'runner_sha256':file_hash(__file__),
        'metric_helper_sha256':file_hash(ROOT/'scripts/skillspan_experiment.py'),
        'taxonomy_sha256':file_hash(TAXONOMY),'sources':{str(p.relative_to(ROOT)):file_hash(p) for p in source_paths()},
        'versions':{'jd':jd,'cv':cv,'normalization':NORMALIZATION_VERSION},
        'green_revision':'a3500da00e98b04ba7af65a230586f6432755bb7','dotin_revision':'052429f98489d0b9fc747d58e06db06cdeff2852',
        'green_counts':{s:len(green(s)) for s in ('dev','test')},
        'green_orphan_I':{s:sum(r['orphan_I'] for r in green(s)) for s in ('dev','test')},
        'dotin_train_count':len(train),'dotin_test_count':len(test),'dotin_dev_ids':[r['id'] for r in dev],
        'dotin_normalized_train_test_overlap':sum(normalize(r['text']) in test_hashes for r in train),
        'methods':['lexical','semantic'],
        'green_conditions':{'raw':'Each original sentence, no injected heading; primary',
            'requirements':'Same sentence with fixed Requirements heading; sensitivity only'},
        'dotin_condition':'Complete inline-XML text in original order; no added heading; trim only edge whitespace of annotation spans',
        'prediction_skill_types':sorted(SKILLS),'green_gold_skill_types':['SKILL'],
        'dotin_gold_skill_types':['Tech Tools','Soft Skills','Job Specific Skills'],
        'primary_metric':'Micro exact span P/R/F1 over class-agnostic union of skill spans',
        'secondary':'Character coverage P/R/F1, ignoring whitespace; not exact span F1',
        'diagnostic_mapping':{'green':{'OCCUPATION':['ROLE'],'DOMAIN':['INDUSTRY']},
            'dotin':{'Soft Skills':['SOFT_SKILL'],'Designation':['ROLE'],'Degree':['DEGREE']}},
        'excluded_from_scoring':['Green QUALIFICATION/EXPERIENCE: no verified one-to-one mapping to engine DTO spans.',
            'Dotin personal/contact/company/year entities: outside skill extraction task.'],
        'policy':['No model training, no threshold/weight/taxonomy tuning.',
            'Gold labels never passed to extractors; Green source idx is not a job-document id.',
            'Dotin dev: 20 hash-selected train docs excluding exact normalized test overlap.',
            'Orphan I starts a span; source files unchanged; raw and prefixed Green conditions both reported.',
            'Model/extraction failures remain in denominator as empty predictions.']}
    write_new(args.run/'manifest.json',manifest)
    print(json.dumps({k:v for k,v in manifest.items() if k in ('versions','green_counts','green_orphan_I','dotin_train_count','dotin_test_count','dotin_normalized_train_test_overlap')},indent=2),flush=True)


def verify(args):
    m=json.loads((args.run/'manifest.json').read_text(encoding='utf-8'))
    assert m['code_fingerprint']==fingerprint()[0],'App code changed'
    assert m['runner_sha256']==file_hash(__file__),'Runner changed'
    assert m['metric_helper_sha256']==file_hash(ROOT/'scripts/skillspan_experiment.py'),'Metric helper changed'
    assert m['taxonomy_sha256']==file_hash(TAXONOMY),'Taxonomy changed'
    for p,h in m['sources'].items():assert file_hash(ROOT/p)==h,p
    return m


def run(args):
    manifest=verify(args)
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    from app.services.cv_extractor import CVExtractor
    from app.domain.document import ParsedDocument
    taxonomy=asyncio.run(taxonomy_from(TAXONOMY))
    provider=None
    if args.method=='semantic':
        from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
        from app.services.semantic.sections import JD_PROTOTYPES,CV_PROTOTYPES
        provider=SentenceTransformerProvider(cache_dir=str(ROOT/'.semantic-cache'),offline=True)
        labels=[label for c in sorted(taxonomy.by_id.values(),key=lambda c:c['concept_id'])
            if c['entity_type'] in SKILLS for label in dict.fromkeys([c['canonical'],*c.get('aliases',[])])]
        provider.rank_many(['warmup'],labels,cache_key=(taxonomy.version,'skill-normalization-v2'))
        for kind,prototypes in [('JD',JD_PROTOTYPES),('CV',CV_PROTOTYPES)]:
            provider.rank_many(['warmup'],[p for group in prototypes.values() for p in group],cache_key=('sections-v1',kind))
        if provider.unavailable:raise RuntimeError('Semantic unavailable')
    extractors={'green':JDExtractor(taxonomy,semantic=provider),'dotin':CVExtractor(taxonomy,semantic=provider)}
    dev_ids=set(manifest['dotin_dev_ids'])
    jobs=[('green',split,condition,green(split)) for split in ('dev','test') for condition in ('raw','requirements')]
    jobs += [('dotin','dev','document',[r for r in dotin('train') if r['id'] in dev_ids]),('dotin','test','document',dotin('test'))]
    print('READY '+args.method,flush=True)
    for dataset,split,condition,rows in jobs:
        path=args.run/f'{dataset}-{split}-{condition}-{args.method}.jsonl'
        previous=[json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []
        done={r['id'] for r in previous}
        assert len(done)==len(previous) and done<={r['id'] for r in rows}
        for i,row in enumerate(rows,1):
            if row['id'] in done:continue
            text=row['text'];prefix='Requirements\n' if condition=='requirements' else ''
            started=time.perf_counter()
            record={'id':row['id'],'dataset':dataset,'split':split,'condition':condition,'method':args.method,
                'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'text_length':len(text)}
            try:
                result=extractors[dataset].extract(ParsedDocument(canonical_text=prefix+text,parsing_method='TEXT'),document_id=row['id'])
                mentions=[]
                for mention in result.mentions:
                    a,b=mention.evidence.start-len(prefix),mention.evidence.end-len(prefix)
                    if not 0<=a<b<=len(text) or text[a:b]!=mention.surface:raise ValueError('Invalid prediction offset')
                    span=trim_span(text,a,b)
                    if span:mentions.append({'type':mention.entity_type.value,'start':span[0],'end':span[1],'resolved':mention.concept_id is not None})
                record.update(status='success',mentions=mentions)
            except Exception as exc:
                record.update(status='error',mentions=[],error=type(exc).__name__,detail=str(exc)[:200])
            record.update(gold=row['labels'],seconds=time.perf_counter()-started)
            append(path,record)
            if provider and provider.unavailable:raise RuntimeError('Provider failed; checkpoint retained')
            if i%100==0 or i==len(rows) or dataset=='dotin' and i%10==0:
                print(f'{args.method} {dataset} {split} {condition} {i}/{len(rows)}',flush=True)
    metadata=args.run/f'{args.method}-metadata.json'
    if not metadata.exists():write_new(metadata,{'model_revision':provider.model_revision if provider else None,
        'effective_torch_threads':2 if provider else None,'offline':True})


def report(args):
    manifest=verify(args)
    results={};errors=[]
    for path in sorted(args.run.glob('*.jsonl')):
        rows=[json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
        dataset,split,condition,method=path.stem.split('-')
        originals=green(split) if dataset=='green' else (dotin('test') if split=='test' else [r for r in dotin('train') if r['id'] in manifest['dotin_dev_ids']])
        by_id={r['id']:r for r in originals}
        assert len(rows)==len(by_id) and {r['id'] for r in rows}==set(by_id),'Incomplete checkpoint'
        values=Counter(tp=0,fp=0,fn=0);character=Counter(tp=0,fp=0,fn=0);diagnostics={}
        boundary=Counter(fp_overlap=0,fp_no_overlap=0,fn_overlap=0,fn_no_overlap=0)
        kinds={'SKILL'} if dataset=='green' else {'Tech Tools','Soft Skills','Job Specific Skills'}
        mapping=manifest['diagnostic_mapping'][dataset]
        for row in rows:
            original=by_id[row['id']];text=original['text']
            assert hashlib.sha256(text.encode()).hexdigest()==row['text_sha256']
            pred={(m['start'],m['end']) for m in row['mentions'] if m['type'] in SKILLS}
            gold={(a,b) for kind,a,b in row['gold'] if kind in kinds}
            values.update(counts(pred,gold))
            coverage=lambda spans:{i for a,b in spans for i in range(a,b) if not text[i].isspace()}
            p,g=coverage(pred),coverage(gold)
            character.update(tp=len(p&g),fp=len(p-g),fn=len(g-p))
            for a,b in pred-gold:boundary['fp_overlap' if any(a<y and x<b for x,y in gold) else 'fp_no_overlap']+=1
            for a,b in gold-pred:boundary['fn_overlap' if any(a<y and x<b for x,y in pred) else 'fn_no_overlap']+=1
            for kind,types in mapping.items():
                p={(m['start'],m['end']) for m in row['mentions'] if m['type'] in types}
                g={(a,b) for label,a,b in row['gold'] if label==kind}
                diagnostics.setdefault(kind,Counter(tp=0,fp=0,fn=0)).update(counts(p,g))
            if row['status']=='error':errors.append({'id':row['id'],'condition':condition,'method':method,'error':row.get('error')})
        results[path.stem]={'samples':len(rows),'execution_errors':sum(r['status']=='error' for r in rows),
            'exact_skill_spans':metrics(values),'character_coverage':metrics(character),'boundary_errors':dict(boundary),
            'diagnostic_entities':{k:metrics(v) for k,v in diagnostics.items()},'sum_sample_seconds':sum(r['seconds'] for r in rows)}
    assert len(results)==12,'Both methods and all conditions required'
    write_new(args.run/'metrics.json',results)
    write_new(args.run/'execution-errors.json',errors)
    percent=lambda x:f'{100*x:.2f}%'
    lines=['# Benchmark Green và Dotin','',
        '## Phương pháp','',
        'Giữ nguyên engine và taxonomy 3.9.0. Không huấn luyện hoặc chỉnh trọng số/ngưỡng theo nhãn benchmark. '
        'Green: JDExtractor trên câu nguyên bản là cấu hình chính; thêm Requirements chỉ là cấu hình kiểm tra độ nhạy. '
        'Không ghép các câu Green theo idx vì đó là ID câu, không có ranh giới JD. '
        'Dotin: CVExtractor trên văn bản tài liệu được tái dựng đúng thứ tự từ XML inline; không thêm heading. '
        'Gold được đọc ở adapter và không truyền cho extractor. Tất cả vị trí dự đoán phải khớp lát cắt văn bản nguồn.', '',
        'Chỉ số chính: micro exact span P/R/F1 không phân biệt loại trong hợp nhóm kỹ năng. '
        'Green gold=SKILL; Dotin gold=Tech Tools ∪ Soft Skills ∪ Job Specific Skills. '
        'Prediction=TECHNICAL_SKILL ∪ SOFT_SKILL ∪ CAPABILITY, gồm cả mention chưa chuẩn hóa. '
        'Chỉ cắt whitespace ở hai đầu span nguồn/dự đoán; không sửa nội dung hoặc nối/tách nhãn để khớp prediction. '
        'Nhãn I thiếu B được đọc như bắt đầu span mới, có số lượng trong manifest. '
        'Lỗi thực thi được tính prediction rỗng và giữ nguyên gold trong mẫu số.', '',
        '## Dữ liệu','',
        'Green: [bản HF](https://huggingface.co/datasets/jjzha/green), [bài LREC 2022](https://aclanthology.org/2022.lrec-1.128/). '
        '964 câu dev, 335 câu test. Có 5 loại nhãn, nhưng benchmark chính chỉ đo SKILL; OCCUPATION/DOMAIN được báo riêng như chẩn đoán. '
        'Không gộp QUALIFICATION/EXPERIENCE vào skill.', '',
        'Dotin: [repository nguồn](https://github.com/dotin-inc/resume-dataset-NER-annotations). '
        '310 XML train trong file tên 545_cvs_train_v2.zip, 50 XML test. Dev gồm 20 tài liệu train chọn bằng hash text, '
        'loại trùng chính xác với test khỏi nhóm có thể chọn dev. Không chọn mẫu theo điểm hoặc nhãn. '
        f"Số train trùng test sau chuẩn hóa: {manifest['dotin_normalized_train_test_overlap']}.", '',
        '## Kết quả','',
        '| Dataset | Split | Đầu vào | Phương pháp | Mẫu | TP | FP | FN | Precision | Recall | F1 exact | Lỗi thực thi |',
        '|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for key,r in results.items():
        dataset,split,condition,method=key.split('-');m=r['exact_skill_spans']
        lines.append(f"| {dataset} | {split} | {condition} | {method} | {r['samples']} | {m['tp']} | {m['fp']} | {m['fn']} | {percent(m['precision'])} | {percent(m['recall'])} | {percent(m['f1'])} | {r['execution_errors']} |")
    lines+=['','## Diễn giải và giới hạn','',
        'lexical dùng luật/taxonomy; semantic dùng thêm MiniLM theo đường xử lý hiện có. '
        'Các cấu hình khác nhau ở provider và ngữ cảnh đầu vào, không thay đổi nhãn. '
        'Character coverage là chỉ số phụ nới điều kiện biên, không thay thế exact span F1. '
        'Đếm FP/FN có giao span chuẩn giúp phân biệt lỗi ranh giới và bỏ sót; xem metrics.json.', '',
        'Các nhóm nguồn không tương ứng hoàn toàn với taxonomy của dự án. Job Specific Skills có thể bao gồm nhiệm vụ nghề nghiệp ngoài CNTT; '
        'không coi tất cả là kỹ năng công nghệ đã chuẩn hóa. Những chẩn đoán ROLE/INDUSTRY/DEGREE không phải toàn bộ chất lượng trích xuất có cấu trúc. '
        'Không dùng kết quả này chứng minh CV assertion, thời gian kinh nghiệm, OCR hoặc độ đúng điểm CV–JD. '
        'Green vẫn theo câu, Dotin là XML text chứ không phải PDF gốc. Chưa có benchmark tiếng Việt. '
        'Không so trực tiếp các F1 giữa Green, Dotin và SkillSpan như cùng một nhiệm vụ.', '',
        '## Tái lập','',
        'Mã: scripts/green_dotin_experiment.py. Manifest lưu SHA-256 dữ liệu/mã/taxonomy, phiên bản, mapping và ID dev. '
        'Prediction từng mẫu nằm trong các file JSONL; không ghi văn bản cá nhân hoặc tên/email vào báo cáo. '
        'Chạy trong thư mục mới để giữ nguyên kết quả cũ:', '',
        '```powershell',"Set-Location 'E:\\CV_JD_MATCHING'","$run = 'artifacts/green-dotin-my-rerun-01'",
        '.venv\\Scripts\\python.exe -m scripts.green_dotin_experiment prepare --run $run',
        '.venv\\Scripts\\python.exe -m scripts.green_dotin_experiment run --run $run --method lexical',
        '.venv\\Scripts\\python.exe -m scripts.green_dotin_experiment run --run $run --method semantic',
        '.venv\\Scripts\\python.exe -m scripts.green_dotin_experiment report --run $run','```','',
        'Run bị ngắt có thể tiếp tục cùng lệnh run, cùng mã nguồn và cấu hình. prepare/report không ghi đè file kết quả đã có.']
    with (args.run/'BAO_CAO_GREEN_DOTIN.md').open('x',encoding='utf-8') as f:f.write('\n'.join(lines)+'\n')
    write_new(args.run/'verification.json',{'status':'PASS','frozen_inputs_unchanged':True,'conditions':12,
        'files':{p.name:file_hash(p) for p in args.run.iterdir() if p.is_file() and p.name!='verification.json'}})
    print(json.dumps(results,indent=2),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['prepare','run','report'])
    parser.add_argument('--run',type=Path,default=ROOT/'artifacts/green-dotin-experiment-20261015')
    parser.add_argument('--method',choices=['lexical','semantic'],default='semantic')
    args=parser.parse_args();args.run.mkdir(parents=True,exist_ok=True)
    {'prepare':prepare,'run':run,'report':report}[args.command](args)


if __name__=='__main__':main()
