"""Verify identical benchmark records and publish the extraction fix comparison."""
import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from scripts.rjdb_experiment import ROOT, file_hash, write_new, fingerprint
from scripts.skillspan_experiment import counts, metrics
from scripts.green_dotin_experiment import green, dotin, SKILLS

OUT=ROOT/'artifacts/extraction-trace-20261016-complete'
PAIRS=[('skillspan-experiment-20261015','skillspan-extraction-fix-20261016'),
       ('green-dotin-experiment-20261015','green-dotin-extraction-fix-20261016')]

def load(path):
    return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]

def spans(row):
    if 'predicted' in row:
        return set(map(tuple,row['predicted'])),set(map(tuple,row['gold']))
    kinds={'SKILL'} if row['dataset']=='green' else {'Tech Tools','Soft Skills','Job Specific Skills'}
    return {(m['start'],m['end']) for m in row['mentions'] if m['type'] in SKILLS},{(a,b) for k,a,b in row['gold'] if k in kinds}

def aggregate(rows):
    c=Counter(tp=0,fp=0,fn=0)
    for row in rows:c.update(counts(*spans(row)))
    return metrics(c)

def main():
    comparisons={};hashes={};total=0;errors=[]
    originals={r['id']:r for split in ('dev','test') for r in green(split)}
    originals.update({r['id']:r for split in ('train','test') for r in dotin(split)})
    for old,new in PAIRS:
        oldroot,newroot=ROOT/'artifacts'/old,ROOT/'artifacts'/new
        assert {p.name for p in oldroot.glob('*.jsonl')}=={p.name for p in newroot.glob('*.jsonl')}
        for path in sorted(oldroot.glob('*.jsonl')):
            target=newroot/path.name
            a,b=load(path),load(target)
            identity=lambda r:r.get('id',(r.get('split'),r.get('row')))
            ai,bi={identity(r):r for r in a},{identity(r):r for r in b}
            assert len(ai)==len(a)==len(b)==len(bi) and ai.keys()==bi.keys()
            changes=Counter()
            for key,row in bi.items():
                before=ai[key]
                assert spans(row)[1]==spans(before)[1]
                oldpred,gold=spans(before);newpred,_=spans(row)
                changes.update(tp_added=len((newpred-oldpred)&gold),tp_removed=len((oldpred-newpred)&gold),
                    fp_added=len((newpred-oldpred)-gold),fp_removed=len((oldpred-newpred)-gold))
                if 'predicted' in row:
                    assert row['text']==before['text'] and row['offsets']==before['offsets']
                    length=len(row['text'])
                else:
                    assert row['text_sha256']==before['text_sha256']
                    length=len(originals[row['id']]['text'])
                    assert row['text_length']==length
                assert all(0<=start<end<=length for start,end in spans(row)[0]|spans(row)[1])
                if row['status']=='error':errors.append({'file':path.name,'id':str(key)})
            key=new+'/'+path.stem
            comparisons[key]={'samples':len(b),'before':aggregate(a),'after':aggregate(b),'changed_spans':dict(changes)}
            total+=len(b)
            for p in (path,target):hashes[str(p.relative_to(ROOT))]=file_hash(p)
    assert total==18822 and len(comparisons)==16
    dedup=load(ROOT/'artifacts/green-dotin-extraction-fix-20261016/dotin-test-document-semantic.jsonl')
    dedup=[r for r in dedup if r['id']!='dotin-test-Kaggle_24']
    assert len(dedup)==49
    result={'records_verified':total,'conditions':comparisons,'execution_errors':errors,
            'dotin_semantic_test_excluding_train_duplicate':aggregate(dedup),'input_output_hashes':hashes,
            'source_fingerprint':fingerprint()[0]}
    write_new(OUT/'before-after.json',result)
    lines=['# Truy vết và sửa lỗi trích xuất kỹ năng — 16/10/2026','',
        '## Phạm vi và kết luận','',
        'Đã kiểm kê tự động từng FP/FN trên toàn bộ 18.822 bản ghi dự đoán dev/test, 16 điều kiện của SkillSpan, Green và Dotin. '
        'Đây là toàn bộ kết quả trích xuất đã chạy, không phải toàn bộ dữ liệu train hay benchmark xếp hạng RJDB. '
        'Đã đọc các ca đại diện và truy ngược logic cho những nguyên nhân dưới đây. Nhãn phân loại tự động trong audit là dấu hiệu quan sát, không tự chứng minh nguyên nhân từng lỗi.','',
        '## Các lỗi đã xác nhận và sửa','',
        '| Lỗi | Nguyên nhân và sửa chung | Tệp |','|---|---|---|',
        '| Từ thường như one/she/if/as bị coi là kỹ năng | Nhánh X or Y chấp nhận quá rộng. Chặn từ chức năng; chỉ giữ ngữ cảnh kỹ thuật rõ hoặc hai tên có hình thức định danh. Vẫn giữ tên công nghệ chưa có taxonomy để rà soát. | app/services/source_candidates.py |',
        '| Danh sách kỹ thuật viết thường bỏ sót SQL/Go | Guard thuật ngữ ngắn thiếu ngữ cảnh danh sách. Cho phép danh sách ngắn có ít nhất hai neo kỹ thuật trong taxonomy, vẫn chặn câu văn thông thường. | app/services/jd_extractor/mentions.py |',
        '| iOS bị bỏ sót dù là canonical | Guard phân biệt iOS/Cisco IOS đòi thêm ngữ cảnh mobile. Chấp nhận cách viết canonical iOS đã duyệt khi không có tín hiệu networking; giữ guard xung đột. | app/services/taxonomy_normalization.py |',
        '| Named\\nEntity Recognition, Defect\\nManagement mất cụm hoặc quan hệ fact | CV bị tách dòng trước khi nhận cụm. Nối dòng liền nhau khi cụm taxonomy thực sự đi qua ranh giới; có guard section, bullet, date, heading, page/column nếu có block. Không sửa văn bản gốc hoặc offset. | app/services/cv_extractor/structure.py; app/services/cv_extractor/extractor.py |','',
        'Phiên bản: JD 3.5.3; CV 3.2.2; normalization 1.2.11. Không sửa taxonomy JSON, trọng số chấm điểm hoặc ngưỡng semantic. '
        'Đây là sửa logic dùng chung, không thêm các đáp án của benchmark làm trường hợp cá biệt.','',
        '## Kết quả trước–sau','',
        'P/R/F1 là micro exact span của hợp nhóm kỹ năng, hiển thị %. ΔF1 là điểm phần trăm. Không diễn giải như accuracy tuyển dụng.','',
        '| Điều kiện | Số mẫu | TP/FP/FN cũ | TP/FP/FN mới | P mới | R mới | F1 cũ | F1 mới | ΔF1 |',
        '|---|---:|---|---|---:|---:|---:|---:|---:|']
    for key,value in comparisons.items():
        a,b=value['before'],value['after'];name=key.split('/')[-1]
        triple=lambda x:'/'.join(str(x[k]) for k in ('tp','fp','fn'))
        lines.append(f"| {name} | {value['samples']} | {triple(a)} | {triple(b)} | {100*b['precision']:.2f} | {100*b['recall']:.2f} | {100*a['f1']:.2f} | {100*b['f1']:.2f} | {100*(b['f1']-a['f1']):+.2f} |")
    d=result['dotin_semantic_test_excluding_train_duplicate']
    audit=json.loads((OUT/'summary.json').read_text(encoding='utf-8'))
    lines += ['',f"Dotin test loại đúng 1 CV trùng train còn 49 CV: semantic P={100*d['precision']:.2f}%, R={100*d['recall']:.2f}%, F1={100*d['f1']:.2f}%. Không nhầm 2 bản train trùng thành 2 CV test.",'',
        '## Vì sao vẫn còn nhiều lỗi','',
        'Dấu hiệu trong kết quả cũ (các nhóm có thể giao nhau; không cộng chúng thành tổng):','',
        '| Cấu hình semantic test | FP | FN | FP có overlap gold | FN có overlap prediction | FN chưa phân loại trực tiếp |',
        '|---|---:|---:|---:|---:|---:|']
    for key,c in audit['conditions'].items():
        if key.endswith('semantic-test') or key.endswith('green-test-raw-semantic') or key.endswith('dotin-test-document-semantic'):
            lines.append(f"| {key.split('/')[-1]} | {c['fp']} | {c['fn']} | {c.get('FP:BOUNDARY_OVERLAP',0)} | {c.get('FN:BOUNDARY_OVERLAP',0)} | {c.get('FN:NO_DIRECT_EVIDENCE_CLASSIFICATION',0)} |")
    lines += ['',
        'Overlap chỉ cho thấy hai bên chạm nhau nhưng khác ranh giới; cần xem từng ca để quyết định hệ thống cắt sai hay cách gán nhãn khác. '
        'Nhóm chưa phân loại trực tiếp lớn nên không thể tuyên bố đã truy ra nguyên nhân chắc chắn cho mọi FN. '
        'Trong Dotin cũ, 181/2.000 FP semantic giao vùng tên cá nhân/công ty/trường/địa điểm/email; đây là nhóm cần thêm kiểm soát ngữ cảnh, không nên xóa bằng gold tại inference.','',
        '## Kiểm chứng và giới hạn','',
        f"- Kiểm chứng {total:,} bản ghi: cùng tập ID, gold, văn bản/hash nguồn, và offset hợp lệ giữa hai lần chạy; {len(errors)} lỗi thực thi ở bản mới.",
        '- Chạy dev trước: cả 8 điều kiện dev cải thiện F1; sau đó mới chạy đầy đủ test, không sửa tiếp thuật toán trong lúc chạy.',
        '- Kiểm thử hồi quy: 1.880 đạt, 2 thất bại trong discovery (đã thấy trước bản sửa). Không công bố toàn bộ kiểm thử đều đạt. Chi tiết: regression-tests.txt; kiểm thử mới: tests/unit/test_prose_skill_extraction.py.',
        '- Đã dùng kết quả test cũ để phân tích lỗi: test chạy lại là đánh giá hồi quy sau sửa, không còn là holdout chưa từng được xem. Cần tập độc lập nếu muốn kết luận tổng quát hóa.',
        '- Mức cải thiện còn hạn chế. Chưa giải quyết toàn bộ cụm năng lực diễn đạt dài, thuật ngữ ngoài taxonomy, ranh giới span khác gold, hoặc kỹ năng nằm trong tên công ty/trường. Không tự động xóa mọi prediction không có nhãn gold vì đó chưa chắc là lỗi ngôn ngữ.',
        '- Semantic chuẩn hóa/đối sánh ứng viên đã sinh; không đảm bảo phát hiện mọi span bị bỏ sót. Vì vậy bật semantic có thể không đổi F1 trích xuất.',
        '- Chưa chạy lại RJDB sau bản sửa này; không suy ra chất lượng xếp hạng tăng. Đây là engine offline trên văn bản, không đánh giá PDF/OCR hoặc MongoDB đang triển khai.','',
        '## Tự thao tác','',
        'Mở terminal tại E:\\CV_JD_MATCHING. Các thư mục kết quả hiện tại được giữ làm bằng chứng; chạy lại sẽ resume, không tạo thí nghiệm độc lập. Muốn thí nghiệm mới, đổi SKILL/GREEN trong một bản sao wrapper sang thư mục mới rồi prepare. Không sửa mã engine giữa prepare và report.','',
        '```powershell',
        '.\\.venv\\Scripts\\python.exe -m scripts.extraction_benchmark_rerun prepare',
        '.\\.venv\\Scripts\\python.exe -m scripts.extraction_benchmark_rerun run --phase dev --method lexical',
        '.\\.venv\\Scripts\\python.exe -m scripts.extraction_benchmark_rerun run --phase dev --method semantic',
        '# Đọc kết quả dev trước khi chạy test',
        '.\\.venv\\Scripts\\python.exe -m scripts.extraction_benchmark_rerun run --phase all --method lexical',
        '.\\.venv\\Scripts\\python.exe -m scripts.extraction_benchmark_rerun run --phase all --method semantic',
        '.\\.venv\\Scripts\\python.exe -m scripts.extraction_benchmark_rerun report',
        '```','',
        'Trong thư mục audit này: errors.jsonl chứa từng FP/FN có ngữ cảnh đã che vùng cá nhân; summary.json tổng hợp dấu hiệu; before-after.json là so sánh đã kiểm chứng; source-snapshot.zip lưu mã liên quan. '
        'Thư mục extraction-trace-20261016 (không có hậu tố complete) là lần kiểm kê dở, không dùng làm báo cáo.']
    with (OUT/'BAO_CAO_SUA_LOI.md').open('x',encoding='utf-8') as stream:
        stream.write('\n'.join(lines)+'\n')
    changed=['app/services/source_candidates.py','app/services/jd_extractor/mentions.py',
        'app/services/jd_extractor/structure.py','app/services/taxonomy_normalization.py',
        'app/services/cv_extractor/structure.py','app/services/cv_extractor/extractor.py',
        'tests/unit/test_prose_skill_extraction.py','scripts/trace_extraction_errors.py',
        'scripts/extraction_benchmark_rerun.py','scripts/extraction_comparison_report.py',
        'scripts/skillspan_experiment.py','scripts/green_dotin_experiment.py']
    with ZipFile(OUT/'source-snapshot.zip','x',ZIP_DEFLATED) as z:
        for name in changed:z.write(ROOT/name,name)
    verification={str(p.relative_to(ROOT)):file_hash(p) for p in OUT.iterdir() if p.is_file()}
    write_new(OUT/'verification-final.json',{'status':'PASS','records':total,'conditions':16,'execution_errors':len(errors),'sha256':verification})
    print(json.dumps({'records':total,'conditions':16,'errors':len(errors),'report':str(OUT/'BAO_CAO_SUA_LOI.md')}))

if __name__=='__main__':main()
