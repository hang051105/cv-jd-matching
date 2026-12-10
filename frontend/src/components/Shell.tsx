import {NavLink,Outlet,Link,useLocation} from 'react-router-dom';
import {useAuth} from '../auth';
import {useEffect,useState} from 'react';
import {api} from '../api/services';
import {Brand} from '../pages/Landing';
export const resources={companies:'Công ty',recruiters:'Nhà tuyển dụng',jobs:'Việc làm',candidates:'Ứng viên',applications:'Hồ sơ ứng tuyển',taxonomy:'Từ điển thuật ngữ'};
export function Shell(){const {user,logout}=useAuth();const location=useLocation();const admin=user?.role==='ADMIN';
const [pending,setPending]=useState(0);
useEffect(()=>{
 setPending(0);if(!admin||user?.must_change_password)return;
 let alive=true,busy=false;
 const refresh=async()=>{if(busy||document.visibilityState==='hidden')return;busy=true;try{const result=await api.pendingApprovals();if(alive)setPending(result.pending_companies);}catch{/* Retain the last count during temporary connection failures. */}finally{busy=false;}};
 void refresh();const timer=window.setInterval(refresh,15000);
 window.addEventListener('cvjd:approvals-changed',refresh);window.addEventListener('focus',refresh);document.addEventListener('visibilitychange',refresh);
 return()=>{alive=false;window.clearInterval(timer);window.removeEventListener('cvjd:approvals-changed',refresh);window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh);};
},[admin,user?.must_change_password,location.pathname]);
return <div className="app-shell"><a className="skip" href="#main">Đến nội dung chính</a><aside className={`sidebar ${admin?'admin-sidebar':''}`}><Brand/><p className="nav-label">{admin?'QUẢN TRỊ HỆ THỐNG':'KHÔNG GIAN TUYỂN DỤNG'}</p><nav aria-label="Điều hướng chính">{user?.must_change_password?<NavLink to="/profile">Đổi mật khẩu tạm</NavLink>:admin?<><NavLink end to="/admin">Tổng quan</NavLink>{Object.entries(resources).filter(([key])=>key!=='applications'&&key!=='recruiters').map(([key,label])=><NavLink key={key} to={`/admin/${key}`} className={key==='companies'&&location.pathname.startsWith('/admin/recruiters')?'active':key==='candidates'&&location.pathname==='/admin/applications'?'active':undefined}>{key==='companies'?'Công ty & Nhà tuyển dụng':key==='candidates'?'Ứng viên & CV':label}{key==='companies'&&pending>0&&<span className="nav-notification" aria-label={`${pending} công ty chờ duyệt`}>{pending>99?'99+':pending}</span>}</NavLink>)}</>:<><NavLink end to="/jobs">Tuyển dụng</NavLink><NavLink to="/jobs/new">Tạo vị trí mới</NavLink><NavLink to="/candidates">Ứng viên</NavLink>{user?.is_primary_recruiter&&<NavLink to="/members">Quản lý thành viên</NavLink>}</>}</nav></aside><div className="workspace"><header className="topbar"><span>{admin?'Quản trị hệ thống':'Không gian tuyển dụng'}</span><div className="actions"><Link className="account-link" to="/profile"><span className="avatar" aria-hidden="true">{user?.name.slice(0,1).toUpperCase()}</span><span><strong>{user?.name}</strong><small className="block muted">{admin?'Quản trị viên':'Nhà tuyển dụng'}</small></span></Link><button onClick={logout}>Đăng xuất</button></div></header><main id="main" className="main" key={location.pathname}><Outlet/></main><footer className="footer">CV Match · Hệ thống hỗ trợ tuyển dụng</footer></div></div>;
}

