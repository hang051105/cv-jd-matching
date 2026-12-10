import type {AdminRow} from '../api/types';

export const companySizes = [
  {value:'1-10',label:'1–10 nhân viên'}, {value:'11-50',label:'11–50 nhân viên'},
  {value:'51-200',label:'51–200 nhân viên'}, {value:'201-500',label:'201–500 nhân viên'},
  {value:'501-1000',label:'501–1000 nhân viên'}, {value:'1000+',label:'Trên 1000 nhân viên'},
];
export const companySizeLabel = (value?:string|null) => companySizes.find(size=>size.value===value)?.label || 'Chưa cung cấp';
export function buildCompanyApprovalEmail(company:AdminRow, origin:string) {
  const recipient=company.contact_email?.trim();
  if (company.registration_status==='REJECTED') {
    if(!recipient || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(recipient))return null;
    const subject=`[CV Match] Đăng ký công ty bị từ chối – ${company.name||'Công ty'}`;
    const body=`Kính gửi ${company.contact_name||'người đại diện công ty'},\nYêu cầu đăng ký ${company.name||'công ty'} đã bị từ chối.\nLý do: ${company.rejection_reason||'Vui lòng liên hệ quản trị viên.'}\nBạn có thể bổ sung thông tin và gửi yêu cầu đăng ký mới.`;
    return {recipient,subject,body,href:`mailto:${encodeURIComponent(recipient)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`};
  }
  if (!recipient || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(recipient) || !/^[0-9]{8}$/.test(company.company_code||'')) return null;
  const root=new URL(origin).origin;
  const subject=`[CV Match] Đăng ký công ty đã được phê duyệt – ${company.name||'Công ty'}`;
  let body=`Kính gửi Anh/Chị ${company.contact_name||'đại diện công ty'},

Cảm ơn Anh/Chị đã đăng ký thông tin doanh nghiệp trên CV Match – Hệ thống hỗ trợ tuyển dụng và đối chiếu CV với yêu cầu công việc.

Chúng tôi xin thông báo rằng yêu cầu đăng ký của ${company.name||'Công ty'} đã được quản trị viên xem xét và PHÊ DUYỆT thành công.

THÔNG TIN DOANH NGHIỆP
────────────────────────────────
Tên công ty: ${company.name||'Công ty'}
Mã số thuế: ${company.tax_number||'Chưa cung cấp'}
Lĩnh vực: ${company.industry||'Chưa cung cấp'}
Website: ${company.website||'Chưa cung cấp'}
Trạng thái: Đã phê duyệt
────────────────────────────────

MÃ CÔNG TY

${company.company_code}

Mã công ty được sử dụng để liên kết tài khoản Nhà tuyển dụng với ${company.name||'Công ty'} trên hệ thống CV Match.

Vui lòng lưu lại mã này và chỉ chia sẻ cho những thành viên được doanh nghiệp cho phép đăng ký tài khoản Nhà tuyển dụng.

CÁC BƯỚC TIẾP THEO

1. Truy cập trang đăng ký Nhà tuyển dụng:
${root}/register

2. Nhập mã công ty:
${company.company_code}

3. Điền thông tin cá nhân và tạo tài khoản Nhà tuyển dụng.

4. Sau khi đăng ký, chờ người quản lý công ty duyệt tài khoản rồi đăng nhập vào CV Match để:
   - tạo và quản lý vị trí tuyển dụng;
   - xây dựng yêu cầu công việc;
   - tiếp nhận hồ sơ ứng viên;
   - xem kết quả đối chiếu CV – JD;
   - theo dõi và quản lý quá trình tuyển dụng.

LƯU Ý

Mã công ty được cấp riêng cho ${company.name||'Công ty'}. Anh/Chị không nên công khai mã này hoặc chia sẻ cho người không thuộc doanh nghiệp.

Nếu thông tin doanh nghiệp chưa chính xác hoặc Anh/Chị cần hỗ trợ trong quá trình sử dụng hệ thống, vui lòng liên hệ Ban quản trị CV Match.

Thông tin đăng ký được gửi tới:
cvmatcher.hang@gmail.com

Chúng tôi rất vui được đồng hành cùng ${company.name||'Công ty'} trong quá trình tuyển dụng.

Trân trọng,

BAN QUẢN TRỊ CV MATCH
CV–JD Matching System
Hệ thống hỗ trợ tuyển dụng
${root}`;
  if(company.initial_credentials)body=`Kính gửi ${company.contact_name||'người đại diện công ty'},\nCông ty ${company.name||''} đã được phê duyệt.\nMã công ty: ${company.company_code}\nEmail đăng nhập: ${company.initial_credentials.email}\nMật khẩu tạm: ${company.initial_credentials.temporary_password}\nĐăng nhập tại ${root}/login và đổi mật khẩu tạm trước khi sử dụng.\nThành viên khác đăng ký bằng mã công ty và chờ bạn duyệt.`;
  return {recipient,subject,body,href:`mailto:${encodeURIComponent(recipient)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`};
}
