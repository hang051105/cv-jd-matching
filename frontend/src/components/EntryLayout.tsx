import type {ReactNode} from 'react';
import {PublicNav} from '../pages/Landing';
export function EntryLayout({kind,children}:{kind:'login'|'register'|'company';children:ReactNode}){
 const company=kind==='company';
 const copy={login:['Chào mừng trở lại.','Tiếp tục công việc tuyển dụng.','Đăng nhập để quản lý vị trí tuyển dụng, đọc hồ sơ và xem kết quả đối chiếu có minh chứng.'],register:['Tham gia đội ngũ.','Cùng tuyển người phù hợp.','Đăng ký bằng mã công ty để quản lý vị trí tuyển dụng và làm việc cùng đội ngũ của bạn.'],company:['Kết nối đội ngũ.','Bắt đầu tuyển dụng cùng nhau.','Gửi thông tin công ty để quản trị viên xác minh và cấp mã truy cập cho đội ngũ tuyển dụng.']}[kind];
 const steps=company?[['Gửi thông tin','Thông tin doanh nghiệp và người đại diện'],['Chờ phê duyệt','Quản trị viên xem xét yêu cầu đăng ký'],['Nhận mã công ty','Mời thành viên tham gia bằng mã công ty']]:[['Yêu cầu tuyển dụng','Kỹ năng · Kinh nghiệm · Học vấn'],['Hồ sơ ứng viên','Tiếp nhận CV và thông tin ứng tuyển'],['Đối chiếu có giải thích','Xem điểm phù hợp cùng minh chứng']];
 return <div className="entry-page"><PublicNav/><main className="entry-layout"><section className="entry-intro"><p className="eyebrow">KHÔNG GIAN TUYỂN DỤNG</p><h1>{copy[0]}<br/><span>{copy[1]}</span></h1><p className="entry-description">{copy[2]}</p><ol className="entry-steps">{steps.map(([title,detail],i)=><li key={title}><span aria-hidden="true">0{i+1}</span><div><strong>{title}</strong><p>{detail}</p></div></li>)}</ol></section><section className="entry-card">{children}</section></main></div>;
}
