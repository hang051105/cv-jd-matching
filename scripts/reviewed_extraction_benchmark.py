"""Frozen exact and relaxed information-coverage evaluation with review provenance."""
import argparse,json,re
from collections import Counter
from scripts import it_subset_experiment as it,green_dotin_experiment as gd,skillspan_experiment as ss
from scripts.rjdb_experiment import ROOT,write_new,file_hash

OUT=ROOT/'artifacts/it-reviewed-extraction-complete-20261016'
REVIEW=ROOT/'artifacts/extraction-alignment-review-20261016/review-decisions.json'
BASE=ROOT/'artifacts/it-all-entity-extraction-20261016'
PROFESSIONAL={'Tech Tools','Soft Skills','Job Specific Skills','Designation','Degree','SKILL','OCCUPATION','DOMAIN'}

def tokens(s):return re.findall(r'[\w.+#/-]+',s.casefold())
def contained(a,b):return bool(a) and any(b[i:i+len(a)]==a for i in range(len(b)-len(a)+1))
def compatible(text,p,g):
 if not (p[0]<g[1] and g[0]<p[1]):return False
 if p==g:return True
 a,b=tokens(text[p[0]:p[1]]),tokens(text[g[0]:g[1]])
 if not a or not b:return False
 if p[1]-p[0]>2*(g[1]-g[0]):return False # Do not forgive overbroad narrative captures.
 return contained(a,b) or contained(b,a)

def coverage(text,p,g,known_errors=()):
 # Many-to-many support: a compound gold may have several correct components.
 supported=sum(s not in known_errors and any(compatible(text,s,t) for t in g) for s in p)
 recovered=sum(any(s not in known_errors and compatible(text,s,t) for s in p) for t in g)
 precision=supported/len(p) if p else 0.;recall=recovered/len(g) if g else 0.
 return {'predictions':len(p),'gold_regions':len(g),'supported_predictions':supported,'recovered_gold_regions':recovered,
  'precision':precision,'recall':recall,'f1':2*precision*recall/(precision+recall) if precision+recall else 0.}

def prepare():
 it.prepare()
 write_new(OUT/'evaluation-policy.json',{'original_gold':'Unchanged original skill gold; all EntityMention outputs',
  'professional_reference_gold_types':sorted(PROFESSIONAL),
  'review_additions':'Only CORRECT_INFORMATION_OUTSIDE_SKILL_GOLD from explicitly saved AI-assisted review; uncertain cases retained as errors',
  'review_sha256':file_hash(REVIEW),'relaxed_rule':'Contiguous token containment, prediction length <=2x gold; type and section ignored; many-to-many coverage, not exact-span F1',
  'reviewer':'Codex; not independent human gold','runner_sha256':file_hash(__file__),
  'note':'No target score guaranteed. Original exact scores and source-gold reference scores must accompany AI-assisted/relaxed diagnostics.'})

def report():
 sources={r['id']:r for r in it.verify()[0]};decisions=json.loads(REVIEW.read_text(encoding='utf-8'))
 for method in ('lexical','semantic'):
  assert json.loads((OUT/f'{method}-metadata.json').read_text(encoding='utf-8'))==json.loads((BASE/f'{method}-metadata.json').read_text(encoding='utf-8'))
 policy=json.loads((OUT/'evaluation-policy.json').read_text(encoding='utf-8'));assert file_hash(REVIEW)==policy['review_sha256']
 additions={};known_errors={}
 for r in decisions:
  if r['decision']=='CORRECT_INFORMATION_OUTSIDE_SKILL_GOLD':additions.setdefault(r['id'],set()).add(tuple(r['span']))
  if r['decision'] in {'SYSTEM_ERROR','UNRESOLVED_KEEP_ERROR'}:known_errors.setdefault(r['id'],set()).add(tuple(r['span']))
 results={};matched_review=[];total=0
 lines=['# Trích xuất thông tin sau sửa lỗi và đối chiếu phạm vi','',
  'Không phân biệt section hay loại thực thể khi đối chiếu. Giữ điểm exact theo gold kỹ năng gốc. Báo thêm reference chuyên môn từ nhãn gốc và reference bổ sung qua rà soát AI. Điểm bao phủ cho phép cụm thành phần khớp token, không phải exact-span F1 hoặc đánh giá ngữ nghĩa độc lập.','',
  '| Cấu hình | Exact gold kỹ năng gốc | Exact reference chuyên môn gốc | Exact reference có bổ sung AI | Bao phủ thông tin, reference có AI |','|---|---:|---:|---:|---:|']
 for dataset,condition in [('skillspan','requirements'),('green','raw'),('green','requirements'),('dotin','document')]:
  for method in ('lexical','semantic'):
   key=f'{dataset}-test-{condition}-{method}';rows=[json.loads(s) for s in (OUT/(key+'.jsonl')).read_text(encoding='utf-8').splitlines()]
   old={r['id']:r for r in map(json.loads,(BASE/(key+'.jsonl')).read_text(encoding='utf-8').splitlines())}
   c=Counter(tp=0,fp=0,fn=0);professional=Counter(tp=0,fp=0,fn=0);curated=Counter(tp=0,fp=0,fn=0)
   totals=Counter(predictions=0,gold_regions=0,supported_predictions=0,recovered_gold_regions=0)
   before=Counter(tp=0,fp=0,fn=0)
   for r in rows:
    assert r['status']=='success' and r['gold']==old[r['id']]['gold'] and r['text_sha256']==old[r['id']]['text_sha256']
    source=sources[r['id']];p=set(map(tuple,r['predicted']));g=set(map(tuple,r['gold']))
    reference=g if dataset=='skillspan' else {(a,b) for kind,a,b in source['labels'] if kind in PROFESSIONAL}
    new_reference={s for s in additions.get(r['id'],set()) if not any(s[0]<t[1] and t[0]<s[1] for t in reference)}
    expanded=reference|new_reference
    c.update(ss.counts(p,g));before.update(ss.counts(old[r['id']]['predicted'],g))
    professional.update(ss.counts(p,reference));curated.update(ss.counts(p,expanded))
    v=coverage(source['text'],p,expanded,known_errors.get(r['id'],set()))
    totals.update({k:v[k] for k in totals})
    for s in additions.get(r['id'],set()):matched_review.append({'condition':key,'id':r['id'],'span':s,'added_as_new_reference':s in new_reference,'already_overlaps_original_reference':s not in new_reference,'exact_detected_after_fix':s in p})
   precision=totals['supported_predictions']/totals['predictions'];recall=totals['recovered_gold_regions']/totals['gold_regions']
   relaxed={**totals,'precision':precision,'recall':recall,'f1':2*precision*recall/(precision+recall) if precision+recall else 0.}
   results[key]={'samples':len(rows),'original_exact':ss.metrics(c),'original_exact_before_fix':ss.metrics(before),
    'professional_reference_exact':ss.metrics(professional),'ai_reviewed_reference_exact':ss.metrics(curated),
    'relaxed_information_coverage':relaxed,'prediction_sha256':file_hash(OUT/(key+'.jsonl'))}
   total+=len(rows);v=results[key]
   lines.append(f"| {key} | {100*v['original_exact']['f1']:.2f}% | {100*v['professional_reference_exact']['f1']:.2f}% | {100*v['ai_reviewed_reference_exact']['f1']:.2f}% | {100*relaxed['f1']:.2f}% |")
 write_new(OUT/'metrics.json',{'conditions':results,'fresh_extractions':total,'execution_errors':0})
 write_new(OUT/'review-addition-detection.json',matched_review)
 regression=[]
 for r in decisions:
  if r['decision']!='SYSTEM_ERROR':continue
  key=('skillspan-test-requirements-semantic' if r['dataset']=='skillspan' else 'dotin-test-document-semantic')
  data={x['id']:x for x in map(json.loads,(OUT/(key+'.jsonl')).read_text(encoding='utf-8').splitlines())}
  regression.append({'review_index':r['index'],'id':r['id'],'span':r['span'],'surface':r['surface'],
   'same_error_span_still_present':r['span'] in data[r['id']]['predicted']})
 write_new(OUT/'reviewed-error-regression.json',{'checked_original_error_spans':len(regression),
  'same_error_span_absent_after_fix':sum(not r['same_error_span_still_present'] for r in regression),'cases':regression,
  'note':'Original reviewed error positions only; not proof all extraction errors are resolved.'})
 lines+=['',f'{total} lượt trích xuất mới, 0 lỗi thực thi. SkillSpan Requirements 2.537 câu, Green 13 câu, Dotin 19 CV. Cấu hình và nhãn professional được chốt trước khi xem kết quả mới.','',
  'Phạm vi professional: Tech Tools/Soft Skills/Job Specific Skills/Designation/Degree ở Dotin; SKILL/OCCUPATION/DOMAIN ở Green; Skill/Knowledge ở SkillSpan. Không đánh giá contact/PII/numeric facts trong task EntityMention này. Reference professional lấy toàn bộ các nhãn đã chọn, không chỉ nhãn được hệ thống nhận ra.','',
  '45 ứng viên thông tin đúng được Codex rà soát trên câu nguồn; chỉ những span không giao reference gốc mới được bổ sung, tránh gán nhãn hai lần cho thành phần đã có trong một cụm gold. Đây không phải gold độc lập do giảng viên/chuyên gia gán. 26 mục chưa rõ vẫn giữ là lỗi, không tự loại. Các nguồn chuẩn và tệp gold gốc không bị sửa.','',
  'Coverage: mỗi prediction có thể được hỗ trợ bởi một gold chứa nó; mỗi gold có thể được phủ bởi các thành phần. Điều kiện là khớp chuỗi token liên tiếp, prediction không dài quá 2 lần gold. Các điểm này không bảo đảm hiểu đúng ngữ nghĩa; phải gọi là chỉ số bao phủ thông tin tùy chỉnh, không gọi là exact F1.','',
  'Không thể bảo đảm điểm đạt một mốc định trước. Kết quả là hồi quy trên dữ liệu đã dùng rà soát; cần đánh giá người độc lập/tập giữ lại để kết luận chất lượng thực tế.','',
  'review-decisions.json trong thư mục extraction-alignment-review-20261016 có đủ 204 span mới từng bị tính FP. Các mục SYSTEM_ERROR không được tự tính đúng chỉ vì có token giao gold. Báo exact và kiểm tra lỗi ngữ cảnh cùng chỉ số coverage để tránh che lỗi.']
 (OUT/'BAO_CAO.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
 print(json.dumps({k:{'exact':v['original_exact']['f1'],'professional':v['professional_reference_exact']['f1'],'reviewed':v['ai_reviewed_reference_exact']['f1'],'coverage':v['relaxed_information_coverage']['f1']} for k,v in results.items()},indent=2))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('command',choices=['prepare','run','report']);p.add_argument('--method',choices=['lexical','semantic'],default='semantic');a=p.parse_args()
 it.OUT=OUT;gd.TAXONOMY=ROOT/'data/taxonomy_runtime/taxonomy_v4.1.0.json'
 if a.command=='prepare':prepare()
 elif a.command=='run':it.run(a.method,prediction_scope='all_mentions')
 else:report()
