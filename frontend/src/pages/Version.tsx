import {useEffect,useState} from 'react';
import {Link,useParams} from 'react-router-dom';
import {JDValidation,reviewProblems,type JDProblem} from '../components/JDValidation';
import {api} from '../api/services';
import type {Interpretation} from '../api/types';
import {useLoad,useAction} from '../hooks';
import {Header,ErrorAlert,Loading,Badge,Notice} from '../components/ui';
import {RequirementReview,interpretation,hasBlockingReview,prepareInterpretation} from '../components/RequirementReview';

export function Version(){
  const {jobId='',version=''}=useParams();
  const query=useLoad(()=>api.version(jobId,version),`${jobId}:${version}`,data=>['DRAFT','EXTRACTING'].includes(data.status));
  const [draft,setDraft]=useState<Interpretation>();
  const [dirty,setDirty]=useState(false);
  const [problems,setProblems]=useState<JDProblem[]>([]);
  const [revision,setRevision]=useState<number>();
  const action=useAction();

  useEffect(()=>{if(query.data){setDraft(interpretation(query.data));setRevision(query.data.content_revision);setDirty(false);}},[query.data]);
  useEffect(()=>{if(!dirty)return;const guard=(e:BeforeUnloadEvent)=>{e.preventDefault();};window.addEventListener('beforeunload',guard);return()=>window.removeEventListener('beforeunload',guard);},[dirty]);

  if(query.loading)return <Loading/>;
  if(query.error)return <ErrorAlert error={query.error}/>;
  if(!draft)return <Loading/>;

  const current=query.data!;
  const editable=current.status==='NEEDS_REVIEW';
  const blocking=hasBlockingReview(draft);
  const save=async()=>{
    const prepared=prepareInterpretation(draft);
    const saved=await api.patchVersion(jobId,version,prepared,revision!);
    setDraft(interpretation(saved));
    setRevision(saved.content_revision);
    setDirty(false);
    return saved;
  };
  const confirm=async()=>{
    // Saving stamps confirmations and reconciles source coverage on the
    // server. Do not block that save using the pre-save review-item flags.
    const saved=dirty?await save():undefined;
    const reviewed=saved?interpretation(saved):prepareInterpretation(draft);
    const issues=reviewProblems(reviewed);setProblems(issues);
    if(issues.length)return false;
    const reviewedRevision=saved?.content_revision??revision!;
    await api.versionAction(jobId,version,'confirm',reviewedRevision);
    try{return await api.versionAction(jobId,version,'publish');}
    finally{query.reload();}
    return true;
  };

  return <>
    <Header title={`JD · Phiên bản ${current.version_number}`} actions={<Link to={`/jobs/${jobId}`}>Về việc làm</Link>}/>
    <div className="actions mb-6"><Badge value={current.status}/><button disabled={action.busy} onClick={query.reload}>Tải lại</button></div>
    {['DRAFT','EXTRACTION_FAILED'].includes(current.status)&&<button disabled={action.busy} onClick={()=>void action.run(()=>api.retryJD(jobId,current.version_number,current.status),query.reload)}>Chạy lại trích xuất JD</button>}{current.status==='EXTRACTING'&&<Notice>JD chưa trích xuất hoàn tất. Nếu trạng thái không thay đổi sau một lúc, hãy liên hệ quản trị viên.</Notice>}<JDValidation error={action.error} value={draft} problems={problems}/>{action.success&&<Notice>{action.success}</Notice>}
    {['DRAFT','EXTRACTING'].includes(current.status)&&<Notice>Đang đọc và trích xuất JD. Kết quả sẽ tự hiển thị khi hoàn tất.</Notice>}
    {current.status==='EXTRACTION_FAILED'&&<Notice>Chưa thể trích xuất tài liệu này. Tạo phiên bản mới với nguồn JD phù hợp.</Notice>}
    {!editable&&current.status!=='CONFIRMED'&&<Notice>Phiên bản đang chỉ đọc. Chỉnh nội dung bằng một phiên bản JD mới.</Notice>}
    {blocking&&editable&&<Notice>Còn nội dung bắt buộc cần rà soát. Xử lý các mục được đánh dấu trước khi xác nhận.</Notice>}

    <RequirementReview taxonomyVersion={current.taxonomy_version} value={draft} readOnly={!editable||action.busy} onChange={value=>{setDraft(value);setDirty(true);setProblems(previous=>previous.length?[]:previous);}}/>

    {editable&&<div className="sticky-actions"><span>{dirty?'Có thay đổi chưa lưu':blocking?'Cần hoàn tất rà soát':'Sẵn sàng công bố'}</span><button type="button" disabled={action.busy||!dirty} onClick={()=>void action.run(save,()=>action.setSuccess('Đã lưu bản diễn giải.'))}>Lưu</button><button type="button" className="primary" disabled={action.busy} onClick={()=>void action.run(confirm,published=>{if(published){query.reload();action.setSuccess('Đã công bố JD.');}})}>{dirty?'Lưu & công bố JD':'Công bố JD'}</button></div>}

    {current.status==='CONFIRMED'&&<div className="sticky-actions"><p>Nội dung đã sẵn sàng. Công bố để mở trang ứng tuyển.</p><button className="primary" disabled={action.busy} onClick={()=>void action.run(()=>api.versionAction(jobId,version,'publish'),()=>{query.reload();action.setSuccess('Đã công bố JD. Trang ứng tuyển đã sẵn sàng nếu việc làm đang mở.');})}>Công bố JD</button></div>}
  </>;
}

