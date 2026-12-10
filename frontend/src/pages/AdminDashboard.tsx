import {useState} from 'react';
import {Link} from 'react-router-dom';
import {api} from '../api/services';
import {useLoad} from '../hooks';
import {Header,Loading,ErrorAlert,Empty} from '../components/ui';
export function AdminDashboard(){
 const query=useLoad(()=>api.dashboard(),'admin-dashboard');const [search,setSearch]=useState('');
 if(query.loading)return <Loading/>;if(query.error)return <ErrorAlert error={query.error}/>;
 const data=query.data!;const pending=data.companies.filter(c=>c.registration_status==='PENDING');const approved=data.companies.filter(c=>(c.registration_status||'APPROVED')==='APPROVED').length;const rejected=data.companies.filter(c=>c.registration_status==='REJECTED').length;
 const percent=data.companies.length?Math.round(approved/data.companies.length*100):0;
 const top=data.companies.filter(c=>(c.registration_status||'APPROVED')==='APPROVED'&&c.company_name.toLocaleLowerCase('vi').includes(search.toLocaleLowerCase('vi'))).sort((a,b)=>b.jobs-a.jobs||b.open_jobs-a.open_jobs||a.company_name.localeCompare(b.company_name)).slice(0,5);
 const max=Math.max(1,...top.map(c=>c.jobs));
 return <div className="admin-dashboard"><Header title="Tổng quan hệ thống" actions={<button className="admin-refresh" onClick={query.reload}>Cập nhật thống kê</button>}/>
 <div className="admin-metrics">{[['companies','Công ty'],['jobs','Tin tuyển dụng'],['open_jobs','Tin đang mở, đã công bố'],['recruiters','Nhà tuyển dụng'],['pending_recruiters','Tài khoản chờ duyệt']].map(([key,label],i)=><article className={`admin-metric metric-${i}`} key={key}><div><h2>{label}</h2></div><strong>{data.totals[key]??0}</strong></article>)}</div>
 <nav className="quick-actions" aria-label="Thao tác quản trị"><Link to="/admin/companies">Duyệt công ty</Link><Link to="/admin/jobs">Theo dõi việc làm</Link><Link to="/admin/applications">Hồ sơ ứng tuyển</Link><Link to="/admin/recruiters">Quản lý tài khoản</Link></nav><div className="admin-widget-grid">
 <section className="admin-widget"><div className="admin-widget-heading"><h2>Trạng thái đăng ký</h2><Link to="/admin/companies">Xem tất cả →</Link></div>
 {[['Đã duyệt',approved,'approved'],['Chờ duyệt',pending.length,'pending'],['Từ chối',rejected,'rejected']].map(([label,count,status])=><div className={`admin-status status-${status}`} key={label}><div><span>{label}</span><strong>{count}</strong></div><progress aria-label={String(label)} value={Number(count)} max={Math.max(1,data.companies.length)}/></div>)}
 
 <div className="admin-approval-rate"><span>Tỷ lệ đã duyệt</span><strong>{percent}%</strong><progress aria-label="Tỷ lệ đã duyệt" value={percent} max="100"/></div></section>
 <section className="admin-widget"><div className="admin-widget-heading"><h2>Công ty chờ duyệt</h2><span className="admin-pending-count">{pending.length}</span></div>
 {pending.length?pending.slice(0,5).map(c=><div className="admin-company-item" key={c.company_id}><span className="admin-company-avatar" aria-hidden="true">{c.company_name.slice(0,2).toUpperCase()}</span><div><strong>{c.company_name}</strong><small>Đăng ký mới</small></div><Link className="admin-view" aria-label={`Xem ${c.company_name}`} to={`/admin/companies?detail=${c.company_id}`}>Xem</Link></div>):<div className="admin-widget-empty"><strong>Không có đăng ký chờ duyệt</strong><p>Các đăng ký mới sẽ xuất hiện tại đây.</p></div>}
 {pending.length>5&&<Link className="admin-widget-more" to="/admin/companies">Xem tất cả {pending.length} đăng ký →</Link>}</section>
 <section className="admin-widget"><div className="admin-widget-heading"><h2>Top công ty tuyển dụng</h2></div><label className="admin-search"><span className="sr-only">Tìm công ty</span><span aria-hidden="true">⌕</span><input type="search" placeholder="Tìm công ty" value={search} onChange={e=>setSearch(e.target.value)}/></label><p className="admin-ranking-caption">Xếp theo số tin tuyển dụng</p>
 {top.length?top.map((c,i)=><div className="admin-top-company" key={c.company_id}><span className="admin-company-rank">{i+1}</span><div><div className="admin-top-title"><strong>{c.company_name}</strong><span>{c.jobs} tin</span></div><small>{c.company_code||'Chưa cấp mã'} · {c.open_jobs} đang mở</small><progress aria-label={`Tin tuyển dụng ${c.company_name}`} value={c.jobs} max={max}/></div></div>):<Empty>Không tìm thấy công ty. Thử thay đổi từ khóa tìm kiếm.</Empty>}</section>
 </div></div>;
}
