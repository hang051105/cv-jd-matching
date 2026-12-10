"""Post-collection diagnostics, provisional root-cause groups and approval handoff."""
import csv
import gzip
import json
from collections import Counter,defaultdict
from pathlib import Path
from uuid import uuid4
from .journal import Journal,atomic,load,now,sha

def create_report(run):
    run=Path(run).resolve();m=load(run/'manifest.json');journal=Journal(run,m['context_hash'])
    try:latest,bad=journal.scan()
    finally:journal.close()
    rows={r['id']:r for r in map(json.loads,gzip.decompress((run/'inputs.jsonl.gz').read_bytes()).decode().splitlines())}
    state=load(run/'state.json') if (run/'state.json').exists() else {'state':'NOT_STARTED'}
    collection_finished=state['state']=='COMPLETE' and all(latest.get((mode,identifier),{}).get('result',{}).get('technical_status') in ('SUCCESS','ERROR') for mode in m['modes'] for identifier in rows) and all(item.get('recovered_by_attempt') for item in bad)
    stamp=now().replace(':','-')+'-'+uuid4().hex[:6];out=run/'reports'/stamp;out.mkdir(parents=True)
    totals={};groups={};vocabulary=Counter();pairs=[];mode_values={}
    def group(key,category,record,example,hypothesis,affected,priority):
        g=groups.setdefault(key,dict(id=key,category=category,status='INVESTIGATION_SIGNAL_NOT_CONFIRMED_BUG',expected=None,confirmed=False,hypothesis=hypothesis,affected_components=affected,priority=priority,ids=set(),examples=[],proposal='Inspect source/evidence and confirm expected semantics before any business patch.',regression_tests=['Confirmed positive cases for this component','Minimal negative/ambiguous counterpart','Cross-category and neighboring-clause controls']))
        g['ids'].add(record['jd_id'])
        if len(g['examples'])<3:g['examples'].append(example)
    for mode in m['modes']:
        records=[r for (which,_),r in latest.items() if which==mode];terminal=[r for r in records if r['result']['technical_status'] in ('SUCCESS','ERROR')]
        status=Counter(r['result']['technical_status'] for r in records);gate=Counter(r['result'].get('primary','NO_GATE') for r in terminal if r['result']['technical_status']=='SUCCESS')
        totals[mode]=dict(expected=len(rows),terminal=len(terminal),pending=len(rows)-len(terminal),technical_status=dict(status),gate_diagnostics=dict(gate),sources={},scopes={})
        for field,dest in [('source','sources'),('scope','scopes')]:
            for value in sorted({r[field] for r in rows.values()}):
                selected=[r for r in terminal if rows[r['jd_id']][field]==value]
                totals[mode][dest][value]=dict(total=sum(row[field]==value for row in rows.values()),terminal=len(selected),technical_errors=sum(r['result']['technical_status']=='ERROR' for r in selected),gate=dict(Counter(r['result'].get('primary','NO_GATE') for r in selected if r['result']['technical_status']=='SUCCESS')))
        mode_values[mode]={r['jd_id']:r for r in records}
        for record in records:
            result=record['result'];row=rows[record['jd_id']];d=json.loads(gzip.decompress((run/record['detail']).read_bytes()))
            base=dict(jd_id=row['id'],mode=mode,input=row['text'][:1400],detail=record['detail'],detail_sha256=record['detail_sha256'],expected=None,expected_status='UNCONFIRMED',actual_technical_status=result['technical_status'])
            if result['technical_status']!='SUCCESS':
                category='parser_or_input' if result.get('technical_stage')=='canonicalize' else 'runtime' if result.get('error') in ('WORKER_LOST','JD_TIMEOUT') else 'extraction_logic'
                group('TECH:'+mode+':'+str(result.get('technical_stage','worker'))+':'+str(result.get('error',result.get('system_error'))),category,record,dict(base,actual=result), 'Technical error signature; traceback/stage identifies a component, not a proven root cause.',[category],0)
                continue
            if not collection_finished:continue  # Phase 2 quality triage waits for the complete collection.
            audit=d.get('audit',{});ex=d.get('extraction',{})
            for clause in audit.get('active_clauses',[]):
                for code in clause.get('all_blockers',[]):
                    category='context' if 'CHOICE' in code or 'AMBIGUOUS' in code else 'extraction_logic_or_context'
                    group('GATE:'+mode+':'+code,category,record,dict(base,actual=clause),'Validation/review gate signal; do not equate it with an incorrect extraction.', ['context','expression/review','normalization'],2)
            for mention in d.get('unknown_active',[]):
                vocabulary[(mode,mention['entity_type'],mention['surface'])]+=1
                group('UNKNOWN:'+mode+':'+mention['entity_type'],'taxonomy_alias_normalization_or_context',record,dict(base,actual=mention),'Unresolved mention may reflect missing taxonomy, alias arbitration, context or a boundary error; no cause is presumed.', ['taxonomy','alias','normalization','regex/boundary','context'],2)
            for probe in d.get('probes',[]):
                group('PROBE:'+mode+':'+probe['code'],'regex_boundary_or_context',record,dict(base,actual=probe),'Mechanical probe requiring a source-level check; expected output is not inferred from the current output.', ['regex','parser/segmentation','context'],2)
    if len(m['modes'])==2:
        for identifier in rows:
            a=mode_values[m['modes'][0]].get(identifier);b=mode_values[m['modes'][1]].get(identifier)
            pairs.append(dict(jd_id=identifier,text_sha256=rows[identifier]['text_sha256'],source=rows[identifier]['source'],scope=rows[identifier]['scope'],left_status=a['result']['technical_status'] if a else 'PENDING',right_status=b['result']['technical_status'] if b else 'PENDING',left_gate=a['result'].get('primary') if a else None,right_gate=b['result'].get('primary') if b else None,changed_fields=','.join(key for key in (a or {}).get('field_hashes',{}) if (a or {}).get('field_hashes',{}).get(key)!=(b or {}).get('field_hashes',{}).get(key)),correctness='NOT_ESTABLISHED'))
    grouped=[]
    for g in groups.values():
        g['jd_ids']=sorted(g.pop('ids'));g['affected_jds']=len(g['jd_ids']);grouped.append(g)
    grouped.sort(key=lambda g:(g['priority'],-g['affected_jds'],g['id']))
    state=load(run/'state.json') if (run/'state.json').exists() else {'state':'NOT_STARTED'}
    complete=state['state']=='COMPLETE' and all(v['pending']==0 for v in totals.values()) and all(item.get('recovered_by_attempt') for item in bad)
    event_corruptions=[]
    for path in (run/'events').glob('*.jsonl'):
        for number,line in enumerate(path.read_text(encoding='utf8').splitlines(),1):
            try:json.loads(line)
            except ValueError:event_corruptions.append(dict(path=path.relative_to(run).as_posix(),line=number,disposition='PRESERVED_EVENTS_NOT_COMMIT_AUTHORITY'))
    summary=dict(time=now(),context_hash=m['context_hash'],source_fingerprint=m['source_fingerprint'],backend=m['backend'],collection_kind=(m.get('historical_input_manifest') or {}).get('kind','FIXTURE'),reporter_sha256=sha(Path(__file__)),complete=complete,state=state,modes=totals,corrupt_commits_preserved=bad,event_corruptions_preserved=event_corruptions,groups=len(grouped),quality_accuracy='NOT_MEASURED_NO_INDEPENDENT_GOLD',handoff='AWAIT_BUSINESS_FIX_APPROVAL' if complete else 'COLLECTION_INCOMPLETE_NO_BUSINESS_FIX',business_mutations_authorized=False)
    atomic(out/'summary.json',summary);atomic(out/'groups.json',grouped)
    with (out/'per-jd.csv').open('w',encoding='utf-8-sig',newline='') as f:
        columns=list(pairs[0]) if pairs else ['jd_id'];w=csv.DictWriter(f,fieldnames=columns);w.writeheader();w.writerows(pairs)
    with (out/'vocabulary-signals.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['mode','entity_type','surface','mentions','confirmed_issue'])
        for key,count in vocabulary.most_common():w.writerow([*key,count,False])
    return finalize_report(run,m,out,summary,grouped)


def finalize_report(run,m,out,summary,grouped):
    """Finish exports from already persisted aggregates, without re-extraction.

    This also permits recovery after a formatting/export failure. Collection
    fingerprints and the original aggregate reporter provenance stay intact.
    """
    run=Path(run);out=Path(out)
    if summary['context_hash']!=m['context_hash'] or summary['source_fingerprint']!=m['source_fingerprint']:
        raise RuntimeError('Cannot finalize aggregates from another collection context')
    complete=summary['complete'];totals=summary['modes']
    # Expected contracts are derived from explicit policies or the frozen dictionary,
    # never from previous PASS/current extraction. They are partial contracts, not gold JDs.
    contracts=[]
    if complete and m['backend']=='production':
        taxonomy=load(run/'snapshot'/m.get('taxonomy_path','data/taxonomy_runtime/taxonomy_v4.2.0.json'))
        python=next(c for c in taxonomy['concepts'] if c['canonical']=='Python' and c['entity_type']=='TECHNICAL_SKILL')
        contracts.append(dict(id='exact-python-dictionary',text='Python',expected=dict(surface='Python',entity_type='TECHNICAL_SKILL',concept_id=python['concept_id'],start=0,end=6),provenance=dict(kind='FROZEN_DICTIONARY_EXACT_LABEL',taxonomy_sha256=m['taxonomy_sha256']),label_scope='MENTION_ONLY_NOT_COMPLETE_JD_GOLD'))
        contracts.append(dict(id='user-skill-upper-cap',text='Python dưới 2 năm',expected=dict(skill_duration={'comparator':'LT','value':2,'unit':'years'}),provenance=dict(kind='EXPLICIT_USER_POLICY',decision='Apply a hard maximum; linked employment duration is used for skill duration.'),label_scope='CONSTRAINT_ONLY_NOT_COMPLETE_JD_GOLD'))
    atomic(out/'regression-confirmed-contracts.json',dict(cases=contracts,note='Only partial dictionary/policy contracts. Existing agent assertions and historical PASS are not promoted into gold.'))
    atomic(out/'regression-review-queue.json',dict(cases=[dict(group=g['id'],examples=g['examples'],expected=None,status='AWAIT_CONFIRMED_EXPECTATION') for g in grouped],independent_annotators='NOT_AVAILABLE_PER_USER'))
    lines=['# Báo cáo thu thập JD'+(' — chờ duyệt sửa nghiệp vụ' if complete else ' — Giai đoạn 1 chưa hoàn tất'),'',f"Context: `{m['context_hash']}`. Hoàn thành: **{complete}**. Backend: **{m['backend']}**. Scope: `{summary['collection_kind']}`.",'','| Điều kiện | JD | Thành công kỹ thuật | Lỗi kỹ thuật | Pending | Validation PASS |','|---|---:|---:|---:|---:|---:|']
    for mode,v in totals.items():lines.append(f"| {mode} | {v['expected']} | {v['technical_status'].get('SUCCESS',0)} | {v['technical_status'].get('ERROR',0)} | {v['pending']} | {v['gate_diagnostics'].get('PASS',0)} |")
    lines+=['','PASS/blocked là diagnostics của gate, không là nhãn đúng/sai. Không đo accuracy, precision/recall hoặc ranking quality.','', '## Baseline và giới hạn','', 'Snapshot giữ nguyên code và cấu hình lúc freeze. Các lượt cũ không bị sửa/xóa hoặc nối vào context mới. Không MongoDB/OCR/Docker trong lượt JD văn bản. Điều kiện thực chạy: '+', '.join(totals)+'. Model/worker và các giới hạn thực tế được pin trong manifest; không fallback semantic thành lexical.','', '## Nhóm cần điều tra và thứ tự đề xuất','', '| Nhóm | Số JD | Mức ưu tiên điều tra | Giả thuyết |','|---|---:|---:|---|']
    for g in grouped:lines.append(f"| {g['id']} | {g['affected_jds']} | P{g['priority']} | {g['category']} |")
    lines+=['','Chi tiết input, output, evidence, expected (nếu chưa xác nhận là null), nguyên nhân dự kiến và test đối chứng nằm trong groups.json. Ưu tiên lỗi kỹ thuật/mất dữ liệu trước; các tín hiệu chất lượng chưa có nhãn phải xác nhận nguồn trước khi sửa. Taxonomy/alias không được thêm hàng loạt chỉ để giảm unknown.','', '## Hồi quy và điểm dừng','', 'regression-confirmed-contracts.json chỉ chứa projection có căn cứ từ taxonomy cố định hoặc policy người dùng. regression-review-queue.json giữ các ca chưa có expected xác nhận. Không dùng output cũ làm đáp án.','', '**Dừng ở Giai đoạn 4. Bước báo cáo không tự sửa logic nghiệp vụ.** Các sửa tiếp cần phạm vi được duyệt và expected có căn cứ; kiểm thử hồi quy theo nhóm, không dùng PASS làm nhãn đúng.']
    if not complete:
        lines+=['','**Giai đoạn 1 chưa hoàn tất: chưa thực hiện tổng hợp lỗi chất lượng hoặc chuẩn bị nhãn hồi quy từ kết quả thiếu.** Các nhóm hiện có chỉ là lỗi kỹ thuật; cần tiếp tục cùng context bằng resume. Chưa chuyển sang Giai đoạn 4.']
        lines=[line for line in lines if not line.startswith('**Dừng ở Giai đoạn 4.')]
    (out/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8');atomic(run/'latest-report.json',dict(report=str(out.relative_to(run)),summary=summary));return out,summary

def compare(before,after):
    before=Path(before);after=Path(after);a=load(before/'manifest.json');b=load(after/'manifest.json')
    if a['input_sha256']!=b['input_sha256'] or a['ids_sha256']!=b['ids_sha256']:raise RuntimeError('Paired comparison requires identical frozen inputs and IDs')
    indexes=[]
    for root,m in [(before,a),(after,b)]:
        j=Journal(root,m['context_hash'])
        try:indexes.append(j.scan()[0])
        finally:j.close()
    return [dict(mode=key[0],jd_id=key[1],before=indexes[0].get(key,{}).get('result'),after=indexes[1].get(key,{}).get('result'),correctness='NOT_INFERRED_FROM_AGREEMENT') for key in sorted(set(indexes[0])|set(indexes[1]))]
