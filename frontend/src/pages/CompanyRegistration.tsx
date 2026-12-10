import {useEffect,useState,type FormEvent} from 'react';
import {Link} from 'react-router-dom';
import {api} from '../api/services';
import {useAction} from '../hooks';
import {Field,ErrorAlert,Notice} from '../components/ui';
import {CompanyCode} from '../components/CompanyActions';
import {companySizes} from '../lib/companyApprovalEmail';
import {EntryLayout} from '../components/EntryLayout';
import {ArrowRight} from 'lucide-react';

export function CompanyRegistration(){
  const [receipt,setReceipt]=useState(()=>window.location.hash.slice(1));
  const [result,setResult]=useState<{status:string;company_code?:string|null;rejection_reason?:string|null}>();
  const action=useAction();
  const [checkFeedback,setCheckFeedback]=useState('');
  useEffect(()=>{if(receipt)void action.run(()=>api.companyRegistrationStatus(receipt),setResult);},[receipt]);
  const submit=(event:FormEvent<HTMLFormElement>)=>{
    event.preventDefault();
    const form=event.currentTarget;
    for(const input of Array.from(form.querySelectorAll<HTMLInputElement>('input[required]'))){
      input.setCustomValidity(input.value.trim()?'':'Vui lòng điền thông tin này.');
      if(!input.checkValidity()){input.reportValidity();return;}
    }
    const website=form.elements.namedItem('website') as HTMLInputElement;
    if(website.value.trim()){
      try{const url=new URL(website.value.trim());if(!['http:','https:'].includes(url.protocol)||url.username||url.password)throw new Error();}
      catch{website.setCustomValidity('Nhập website hợp lệ bắt đầu bằng http:// hoặc https://, không chứa thông tin đăng nhập.');website.reportValidity();return;}
    }
    const data=new FormData(form);
    const text=(name:string)=>String(data.get(name)||'').trim();
    const optional=(name:string)=>text(name)||null;
    void action.run(()=>api.requestCompany({name:text('name'),tax_number:text('tax_number'),address:text('address'),contact_name:text('contact_name'),contact_email:text('contact_email'),contact_phone:text('contact_phone'),note:text('note'),website:optional('website'),industry:optional('industry'),company_size:optional('company_size'),contact_position:optional('contact_position')}),value=>{
      window.history.replaceState(null,'',`#${value.receipt}`);setResult(value);setReceipt(value.receipt);
    });
  };
  return <EntryLayout kind="company"><div className="registration-form"><p className="entry-label">ĐĂNG KÝ CÔNG TY</p><h2>{receipt?'Yêu cầu đăng ký':'Đăng ký công ty'}</h2>{!receipt&&<p className="entry-subtitle">Gửi thông tin để được cấp không gian tuyển dụng.</p>}<hr className="entry-divider"/><ErrorAlert error={action.error}/>{receipt?<>
    <p className="registration-confirmation" role="status">Đã gửi yêu cầu. Quản trị viên sẽ liên hệ qua email sau khi duyệt.</p><details className="registration-tracking"><summary>Theo dõi qua liên kết</summary><p className="muted text-sm">Lưu liên kết riêng này để xem trạng thái đăng ký.</p><Field label="Liên kết theo dõi riêng" value={`${window.location.origin}/company-registration#${receipt}`} readOnly/>
    {result?.status==='APPROVED'?<><Notice>Công ty đã được phê duyệt.</Notice><p>Mã công ty của bạn</p><CompanyCode code={result.company_code!}/><p className="muted text-sm">Chỉ chia sẻ mã với thành viên được công ty cho phép sử dụng hệ thống.</p><p>Người đại diện đăng nhập bằng tài khoản quản trị viên bàn giao. Thành viên khác đăng ký bằng mã và chờ người quản lý duyệt.</p><Link className="button primary" to="/login">Đăng nhập</Link><Link className="button" to="/register">Đăng ký thành viên</Link></>:result?.status==='REJECTED'?<Notice>Yêu cầu bị từ chối: {result.rejection_reason}. Bạn có thể gửi yêu cầu đăng ký mới.</Notice>:null}
    <button className="mt-6" disabled={action.busy} onClick={()=>{setCheckFeedback('');void action.run(()=>api.companyRegistrationStatus(receipt),value=>{setResult(value);setCheckFeedback(value.status==='PENDING'?'Đã kiểm tra: yêu cầu vẫn đang chờ duyệt.':value.status==='APPROVED'?'Đã kiểm tra: công ty đã được phê duyệt.':'Đã kiểm tra: yêu cầu đã bị từ chối.');});}}>{action.busy?'Đang kiểm tra…':'Kiểm tra trạng thái'}</button>{checkFeedback&&<p className="registration-check-result" role="status">{checkFeedback}</p>}</details>
  </>:<form onSubmit={submit} onInput={e=>{if(e.target instanceof HTMLInputElement)e.target.setCustomValidity('');}}>
    <p className="registration-required-help">Các trường có dấu <span className="required-star">*</span> là bắt buộc.</p>
    <fieldset className="registration-section"><legend>Thông tin doanh nghiệp</legend><div className="registration-fields">
      <div className="registration-wide"><Field label="Tên công ty" name="name" required maxLength={200} autoComplete="organization"/></div>
      <div><Field label="Mã số thuế" name="tax_number" required maxLength={32} aria-describedby="tax-help"/><p id="tax-help" className="field-help">Giúp quản trị viên xác minh thông tin doanh nghiệp.</p></div>
      <Field label="Website" name="website" type="url" pattern="https?://[^\s]+" placeholder="https://congty.vn" maxLength={2048}/>
      <div className="registration-wide"><Field label="Địa chỉ công ty" name="address" required maxLength={500} autoComplete="street-address"/></div>
      <Field label="Lĩnh vực" name="industry" maxLength={150} placeholder="Ví dụ: Tài chính, sản xuất…"/>
      <label className="field"><span>Quy mô</span><select name="company_size" defaultValue=""><option value="">Chọn quy mô</option>{companySizes.map(size=><option key={size.value} value={size.value}>{size.label}</option>)}</select></label>
    </div></fieldset>
    <fieldset className="registration-section"><legend>Người đại diện công ty</legend><div className="registration-fields">
      <Field label="Họ và tên" name="contact_name" required maxLength={150} autoComplete="name"/>
      <Field label="Chức vụ" name="contact_position" maxLength={150} autoComplete="organization-title"/>
      <div><Field label="Email liên hệ" name="contact_email" type="email" pattern="[^\s@]+@[^\s@]+\.[^\s@]+" required maxLength={254} autoComplete="email" aria-describedby="email-help"/><p id="email-help" className="field-help">Email nhận thông báo phê duyệt và mã công ty.</p></div>
      <Field label="Số điện thoại" name="contact_phone" type="tel" required minLength={3} maxLength={40} autoComplete="tel"/>
    </div></fieldset>
    <fieldset className="registration-section"><legend className="sr-only">Nhu cầu sử dụng</legend><label className="field"><span>Nhu cầu sử dụng</span><textarea name="note" rows={3} maxLength={2000} placeholder="Mô tả ngắn nhu cầu tuyển dụng của công ty…"/></label></fieldset>
    <button className="primary entry-submit" disabled={action.busy}>{action.busy?'Đang gửi…':'Gửi yêu cầu đăng ký'}<ArrowRight size={22} aria-hidden="true"/></button>
  </form>}<div className="entry-footer"><p>Đã có mã công ty? <Link to="/register">Đăng ký nhà tuyển dụng</Link></p><Link to="/login">← Về đăng nhập</Link></div></div></EntryLayout>;
}
