import {useState} from 'react';
import {Link,useNavigate,useLocation} from 'react-router-dom';
import {useAuth} from '../auth';
import {api} from '../api/services';
import {useAction} from '../hooks';
import {Field,ErrorAlert,Notice} from '../components/ui';
import {EntryLayout} from '../components/EntryLayout';
import {ArrowRight} from 'lucide-react';
export function AuthPage({register=false}:{register?:boolean}){
  const {login}=useAuth();const navigate=useNavigate();const location=useLocation();const action=useAction();const [sent,setSent]=useState(false);const [notice]=useState(()=>{const value=sessionStorage.getItem('cvjd.authNotice');sessionStorage.removeItem('cvjd.authNotice');return value;});
  return <EntryLayout kind={register?'register':'login'}><p className="entry-label">{register?'ĐĂNG KÝ NHÀ TUYỂN DỤNG':'ĐĂNG NHẬP'}</p><h2>{register?'Đăng ký nhà tuyển dụng':'Vào không gian làm việc'}</h2>{register&&<p className="entry-subtitle">Tham gia không gian tuyển dụng của công ty.</p>}<hr className="entry-divider"/><ErrorAlert error={action.error}/>{(notice||location.state?.message)&&<Notice>{notice||location.state.message}</Notice>}{sent?<Notice>Đăng ký thành công. Vui lòng chờ người quản lý công ty phê duyệt tài khoản.</Notice>:<form onSubmit={e=>{e.preventDefault();const fields=new FormData(e.currentTarget);const email=String(fields.get('email')),password=String(fields.get('password'));void action.run(async()=>{
    if(register){await api.register({name:String(fields.get('name')),company_code:String(fields.get('company_code')),email,password});setSent(true);}
    else {const user=await login(email,password);const from=notice?undefined:location.state?.from;navigate(typeof from==='string'&&from.startsWith('/')&&!from.startsWith('//')?from:user.role==='ADMIN'?'/admin':'/jobs',{replace:true});}
  });}}>{register&&<><Field label="Họ tên" name="name" required autoComplete="name"/><Field label="Mã công ty" name="company_code" required inputMode="numeric" pattern="[0-9]{8}" minLength={8} maxLength={8} title="Mã công ty gồm đúng 8 chữ số"/><p className="company-code-help">Chưa có mã? <Link to="/company-registration">Đăng ký công ty</Link></p></>}<Field label="Email" name="email" type="email" required autoComplete="email" placeholder="ban@congty.vn"/><Field label="Mật khẩu" name="password" type="password" required maxLength={1024} autoComplete={register?'new-password':'current-password'} placeholder={register?'Tạo mật khẩu của bạn':'••••••••'}/><button className="primary entry-submit" disabled={action.busy}>{action.busy?'Đang xử lý…':register?'Gửi đăng ký':'Đăng nhập'}<ArrowRight size={22} aria-hidden="true"/></button></form>}<div className="entry-footer"><p>{register?<Link to="/login">Trở về đăng nhập</Link>:<Link to="/register">Đăng ký tài khoản nhà tuyển dụng</Link>}</p><Link className="auth-home" to="/">← Về trang giới thiệu</Link></div></EntryLayout>;
}


