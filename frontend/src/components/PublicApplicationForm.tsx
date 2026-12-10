import {useRef,useState} from 'react';
import {api} from '../api/services';
import {ApiError} from '../api/client';
import {useAction} from '../hooks';
import {Card,Field,ErrorAlert,Notice} from './ui';
export function PublicApplicationForm({slug,onComplete}:{slug:string;onComplete:()=>void}){
  const action=useAction();const [receipt,setReceipt]=useState<string>();const [fileError,setFileError]=useState('');
  const [codes,setCodes]=useState<{update_token:string;tracking_token:string}>();
  const [file,setFile]=useState<File|null>(null);const input=useRef<HTMLInputElement>(null);
  const validPDF=(file:File)=>file.size>0&&file.name.toLowerCase().endsWith('.pdf')&&(!file.type||file.type==='application/pdf');
  function choose(file:File|null){setFile(file);setFileError(file&&!validPDF(file)?'Vui lòng chọn file CV PDF không rỗng.':'');}
  return <aside className="public-apply-panel" id="application-form"><Card title="Thông tin ứng tuyển">{receipt?<Notice>Hồ sơ đã được tiếp nhận.<br/>Mã hồ sơ: <strong className="receipt-code">{receipt}</strong>{codes&&<><p>Giữ mã riêng này để nộp lại CV cho cùng tin tuyển dụng:</p><input aria-label="Mã nộp lại CV" readOnly value={codes.update_token}/><p>Không chia sẻ mã với người khác.</p><a href={`/application-status#${codes.tracking_token}`}>Theo dõi xử lý hồ sơ</a></>}</Notice>:<>
    <p className="muted apply-form-intro">Điền thông tin liên hệ và đính kèm CV PDF. Các trường có dấu * là bắt buộc.</p><ErrorAlert error={action.error}/>{fileError&&<p role="alert" className="alert error">{fileError}</p>}
    <form onSubmit={e=>{e.preventDefault();const body=new FormData(e.currentTarget);setFileError('');if(!file||!validPDF(file)){setFileError('Vui lòng chọn file CV PDF không rỗng.');return;}body.set('cv',file);if(!String(body.get('update_token')||'').trim())body.delete('update_token');void action.run(()=>api.apply(slug,body),result=>{if(result.status!=='SUBMITTED'||!result.receipt)throw new ApiError(500,'INVALID_RECEIPT');setCodes(result);setReceipt(result.receipt);onComplete();});}}>
      <Field label="Họ tên" name="full_name" required autoComplete="name"/><Field label="Email" name="email" type="email" required autoComplete="email"/><Field label="Số điện thoại" name="phone" type="tel" required autoComplete="tel"/><Field label="Địa chỉ" name="address" required autoComplete="street-address"/>
      <Field label="Mã nộp lại CV (nếu đã nộp trước đó)" name="update_token" maxLength={128} autoComplete="off"/>
      <div className="cv-upload" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();const dropped=e.dataTransfer.files[0];if(dropped){choose(dropped);if(input.current)input.current.files=e.dataTransfer.files;}}}>
        <label htmlFor="public-cv-upload">File CV (PDF) <span aria-hidden="true">*</span></label>
        <p>Kéo thả CV vào đây hoặc chọn tệp PDF.</p>
        <button type="button" onClick={()=>input.current?.click()}>Chọn tệp PDF</button>
        <input id="public-cv-upload" aria-label="File CV (PDF)" ref={input} name="cv" type="file" accept="application/pdf,.pdf" required onChange={e=>choose(e.target.files?.[0]||null)}/>
        {file&&<div className="cv-upload-selection"><span>{file.name}<small>{(file.size/1024).toLocaleString('vi-VN',{maximumFractionDigits:1})} KB</small></span><button type="button" onClick={()=>{choose(null);if(input.current)input.current.value='';}}>Xóa tệp</button></div>}
      </div>
      <button disabled={action.busy} className="primary w-full">{action.busy?'Đang gửi hồ sơ…':'Gửi hồ sơ'}</button>
    </form></>}</Card></aside>;
}
