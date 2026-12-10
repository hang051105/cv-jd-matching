import {useState} from 'react';
import {Mail,Copy} from 'lucide-react';
import type {AdminRow} from '../api/types';
import {Badge,date} from './ui';
import {DetailDialog} from './Management';
import {buildCompanyApprovalEmail,companySizeLabel} from '../lib/companyApprovalEmail';

export function CompanyEmailAction({company,approval=false}:{company:AdminRow;approval?:boolean}) {
  const email=buildCompanyApprovalEmail(company,window.location.origin);
  const tooltip=!company.contact_email?'Chưa có email liên hệ':!company.company_code&&company.registration_status!=='REJECTED'?'Duyệt công ty để gửi email phê duyệt':!email?'Email liên hệ không hợp lệ':approval?'Gửi email phê duyệt':'Gửi email';
  const props={className:'utility-action',title:tooltip,'aria-label':`Gửi email cho ${company.name||'công ty'}`};
  return email?<a {...props} href={email.href}><Mail size={17} aria-hidden="true"/></a>:<button {...props} type="button" disabled><Mail size={17} aria-hidden="true"/></button>;
}
export function CompanyCode({code}:{code:string}) {
  const [status,setStatus]=useState('');
  return <div className="company-code-block"><div className="company-code-line"><strong className="company-code">{code}</strong><button className="utility-action" type="button" title="Sao chép mã công ty" aria-label="Sao chép mã công ty" onClick={()=>{if(!navigator.clipboard){setStatus('Bạn có thể chọn mã để sao chép thủ công.');return;}void navigator.clipboard.writeText(code).then(()=>setStatus('Đã sao chép mã công ty')).catch(()=>setStatus('Không thể sao chép. Bạn có thể chọn mã để sao chép thủ công.'));}}><Copy size={17} aria-hidden="true"/></button></div><span className="copy-feedback" role="status">{status}</span></div>;
}
export function CompanyApprovalSuccess({company,onClose}:{company:AdminRow;onClose:()=>void}) {
  const [copyStatus,setCopyStatus]=useState('');
  return <DetailDialog title="Đã phê duyệt công ty" onClose={onClose}><p className="approval-company-name">{company.name}</p><p className="muted">Mã công ty</p><CompanyCode code={company.company_code!}/><p className="muted text-sm">Chỉ chia sẻ mã với thành viên được công ty cho phép sử dụng hệ thống.</p>{company.initial_credentials&&<section><h3>Tài khoản người đại diện</h3><p>Email đăng nhập: {company.initial_credentials.email}</p><p>Mật khẩu tạm: <code>{company.initial_credentials.temporary_password}</code></p><p role="status">Thông tin này chỉ hiển thị một lần. Hãy sao chép trước khi đóng; người đại diện phải đổi mật khẩu khi đăng nhập.</p><button onClick={()=>{if(!navigator.clipboard){setCopyStatus('Hãy chọn thông tin để sao chép thủ công.');return;}void navigator.clipboard.writeText(`Email: ${company.initial_credentials!.email}\nMật khẩu tạm: ${company.initial_credentials!.temporary_password}`).then(()=>setCopyStatus('Đã sao chép tài khoản')).catch(()=>setCopyStatus('Không thể sao chép. Hãy chọn thông tin để sao chép thủ công.'));}}>Sao chép tài khoản</button><p role="status">{copyStatus}</p></section>}<div className="approval-email-actions"><CompanyEmailAction company={company} approval/><p className="muted text-sm">Mở ứng dụng mail với nội dung phê duyệt soạn sẵn. Kiểm tra nội dung và gửi từ ứng dụng mail.</p></div></DetailDialog>;
}
const value=(text?:string|null)=>text||'Chưa cung cấp';
export function CompanyReviewDetails({company}:{company:AdminRow}) {
  return <div className="company-review-details"><section><h3>Thông tin doanh nghiệp</h3><dl className="facts"><dt>Tên công ty</dt><dd>{company.name}</dd><dt>Mã số thuế</dt><dd>{value(company.tax_number)}</dd><dt>Địa chỉ</dt><dd>{value(company.address)}</dd><dt>Website</dt><dd>{value(company.website)}</dd><dt>Lĩnh vực</dt><dd>{value(company.industry)}</dd><dt>Quy mô</dt><dd>{companySizeLabel(company.company_size)}</dd></dl></section><section><h3>Người đại diện công ty</h3><dl className="facts"><dt>Họ tên</dt><dd>{value(company.contact_name)}</dd><dt>Chức vụ</dt><dd>{value(company.contact_position)}</dd><dt>Email</dt><dd className="contact-email-action"><span>{value(company.contact_email)}</span><CompanyEmailAction company={company}/></dd><dt>Điện thoại</dt><dd>{value(company.contact_phone)}</dd></dl></section><section><h3>Thông tin đăng ký</h3><dl className="facts"><dt>Ngày đăng ký</dt><dd>{date(company.created_at)}</dd><dt>Trạng thái</dt><dd><Badge value={company.registration_status||'APPROVED'}/></dd>{company.rejection_reason&&<><dt>Lý do từ chối</dt><dd>{company.rejection_reason}</dd></>}<dt>Nhu cầu sử dụng</dt><dd className="registration-note">{value(company.registration_note)}</dd></dl>{company.company_code&&<><p className="muted text-sm">Mã công ty</p><CompanyCode code={company.company_code}/></>}</section></div>;
}
