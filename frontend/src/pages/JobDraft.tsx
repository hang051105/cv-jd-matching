import {JDValidation} from '../components/JDValidation';
import {useRef,useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {api} from '../api/services';
import type {Interpretation,JDInputContext} from '../api/types';
import {useAction} from '../hooks';
import {Header,Card,Field,ErrorAlert,Notice} from '../components/ui';
import {RequirementReview,interpretation,prepareInterpretation} from '../components/RequirementReview';

type Source=FormData|{raw_jd_text:string;taxonomy_version?:string;title?:string;input_context?:JDInputContext};
export function JobDraft({jobId}:{jobId?:string}){
  const navigate=useNavigate();const action=useAction();
  const [mode,setMode]=useState('TEXT');
  const inputContext:JDInputContext='AUTO';
  const [preview,setPreview]=useState<Interpretation & {taxonomy_version:string}>();
  const [source,setSource]=useState<Source>();const [title,setTitle]=useState('');
  const [error,setError]=useState('');const savedJob=useRef(jobId);
  async function save(){
    if(!source||!preview)return;
    const id=savedJob.current||(await api.createJob({title})).id;
    savedJob.current=id;
    const edited=prepareInterpretation(interpretation(preview));
    let body:FormData|{raw_jd_text:string;taxonomy_version?:string;input_context?:JDInputContext;interpretation:Interpretation};
    if(source instanceof FormData){body=new FormData();source.forEach((v,k)=>body instanceof FormData&&body.append(k,v));body.set('interpretation',JSON.stringify(edited));}
    else body={...source,interpretation:edited};
    const version=await api.savePreview(id,body);
    navigate('/jobs/'+id+'/versions/'+version.version_number);
  }
  return <><Header title={jobId?'Tạo phiên bản JD':'Tạo việc làm'}/>
    <Card><JDValidation error={action.error} value={preview}/>{error&&<Notice>{error}</Notice>}
      {preview&&<><Notice>Chỉnh sửa yêu cầu bên dưới rồi nhấn Lưu. Bản JD chưa được lưu cho đến khi bạn xác nhận.</Notice>
        <RequirementReview taxonomyVersion={preview.taxonomy_version} value={preview} readOnly={action.busy} onChange={edited=>setPreview({...preview,...edited})}/>
        <div className="actions jd-preview-actions"><button disabled={action.busy} onClick={()=>{setPreview(undefined);setSource(undefined);setError('');}}>Quay lại sửa nguồn JD</button>
        <button className="primary" disabled={action.busy} onClick={()=>void action.run(save)}>{action.busy?'Đang lưu…':'Lưu'}</button></div>
      </>}
      <form hidden={!!preview} className="form-width" onSubmit={e=>{
        e.preventDefault();setError('');const form=new FormData(e.currentTarget);
        let body:Source;
        if(mode==='TEXT')body={raw_jd_text:String(form.get('raw_jd_text')),input_context:inputContext};
        else{
          const file=form.get('file');
          if(!(file instanceof File)||!file.size||!(/\.(pdf|docx)$/i.test(file.name))){setError('Chọn file JD PDF hoặc DOCX không rỗng.');return;}
          body=new FormData();body.set('file',file);body.set('input_context',inputContext);
        }
        void action.run(async()=>{const roleTitle=jobId?(await api.job(jobId)).title:title;if(roleTitle){if(body instanceof FormData)body.set('title',roleTitle);else body.title=roleTitle;}return api.previewJD(body);},result=>{
          // Save pins the same taxonomy used for this preview.
          if(body instanceof FormData)body.set('taxonomy_version',result.taxonomy_version);
          else body.taxonomy_version=result.taxonomy_version;
          setSource(body);setPreview(result);
        });
      }}>
        <fieldset disabled={action.busy}>
        {!jobId&&<Field label="Tên vị trí tuyển dụng" required value={title} disabled={!!savedJob.current} onChange={e=>setTitle(e.target.value)}/>}
        <div className="input-tabs" role="group" aria-label="Nguồn JD"><button type="button" aria-pressed={mode==='TEXT'} onClick={()=>setMode('TEXT')}>Dán nội dung JD</button><button type="button" aria-pressed={mode==='FILE'} onClick={()=>setMode('FILE')}>Tải file PDF/DOCX</button></div>
        {mode==='TEXT'?<label className="field"><span>Nội dung JD</span><textarea name="raw_jd_text" required rows={14}/></label>:<Field label="File JD (PDF / DOCX)" name="file" type="file" required accept=".pdf,.docx"/>}
        <button className="primary w-full" disabled={action.busy}>{action.busy?'Đang phân tích…':'Phân tích yêu cầu JD'}</button>
        </fieldset>
      </form>
    </Card></>;
}
