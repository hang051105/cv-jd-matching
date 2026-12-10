import {Eye} from 'lucide-react';
import {CompanyEmailAction,CompanyApprovalSuccess,CompanyReviewDetails} from '../components/CompanyActions';
import {useState} from 'react';
import {labelVi} from '../labels';
import {Link,useParams,useSearchParams} from 'react-router-dom';
import {TaxonomyAdmin} from './Taxonomy';
import {api} from '../api/services';
import type {AdminResource,AdminRow} from '../api/types';
import {useLoad,useAction} from '../hooks';
import {resources} from '../components/Shell';
import {Header,Card,Table,Loading,Empty,ErrorAlert,Badge,Notice,ConfirmDialog,Select,date} from '../components/ui';
import {ManagementToolbar,SortControl,ListPagination,DetailDialog} from '../components/Management';
import {loadAdminWorkspace,related,adminName,adminStatus,candidateApplications,type AdminIndex} from './adminData';
export {AdminDashboard as AdminHome} from './AdminDashboard';

const searchHints:Partial<Record<AdminResource,string>>={companies:'Tên công ty, mã số thuế, người liên hệ…',recruiters:'Tên, email, số điện thoại, công ty…',jobs:'Tên việc làm, mã việc làm, công ty…',candidates:'Tên, email hoặc số điện thoại…',applications:'Ứng viên, việc làm, công ty…'};
const columns:Record<AdminResource,string[]>={companies:['Công ty / Mã số thuế','Liên hệ','Lĩnh vực','Trạng thái','Mã công ty','Ngày đăng ký','Thao tác'],recruiters:['Nhà tuyển dụng','Công ty','Trạng thái','Ngày tạo','Thao tác'],jobs:['Việc làm','Công ty','Trạng thái','Ứng viên','Ngày tạo','Thao tác'],candidates:['Ứng viên','Liên hệ','Hồ sơ đã nộp','Ngày tạo','Thao tác'],applications:['Ứng viên','Việc làm / Công ty','Trạng thái','Ngày tạo hồ sơ','Thao tác'],taxonomy:[]};
const descriptions:Partial<Record<AdminResource,string>>={companies:'Duyệt đăng ký, cấp mã công ty và quản lý thông tin liên hệ.',recruiters:'Theo dõi tài khoản tuyển dụng. Người quản lý công ty phê duyệt thành viên.',jobs:'Theo dõi việc làm và liên kết với công ty, hồ sơ ứng tuyển.',candidates:'Thông tin liên hệ và lịch sử ứng tuyển theo từng ứng viên.',applications:'Theo dõi hồ sơ gắn với ứng viên, việc làm và công ty.'};
const normalize=(s:string)=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[đĐ]/g,'d').toLocaleLowerCase('vi');

export function AdminPage(){const {resource=''}=useParams();if(resource==='taxonomy')return <TaxonomyAdmin/>;if(!(resource in resources))return <Empty>Không tìm thấy trang quản trị.</Empty>;return <ResourcePage key={resource} resource={resource as AdminResource}/>;}
function ResourcePage({resource}:{resource:AdminResource}){
 const [params,setParams]=useSearchParams();const query=useLoad(()=>loadAdminWorkspace(resource),resource);const action=useAction();
 const [search,setSearch]=useState(''),[status,setStatus]=useState(''),[company,setCompany]=useState(params.get('company')||''),[sort,setSort]=useState('newest'),[presence,setPresence]=useState(''),[since,setSince]=useState(''),[page,setPage]=useState(0);
 const [rejecting,setRejecting]=useState<AdminRow>();const [reason,setReason]=useState('');const [reasonError,setReasonError]=useState('');
 const [approvedCompany,setApprovedCompany]=useState<AdminRow>(),[approveCompany,setApproveCompany]=useState<AdminRow>(),[disable,setDisable]=useState<AdminRow>();
 const index=query.data?.index||{};const rows=query.data?.rows||[];
 const jobOf=(row:AdminRow)=>resource==='jobs'?row:related(index,'jobs',row.job_id);
 const candidateOf=(row:AdminRow)=>resource==='candidates'?row:related(index,'candidates',row.candidate_id);
 const companyOf=(row:AdminRow)=>related(index,'companies',jobOf(row)?.company_id||row.company_id);
 const nameOf=(row:AdminRow)=>resource==='applications'?candidateOf(row)?.full_name||'Ứng viên chưa có thông tin':adminName(row);
 const applications=(row:AdminRow)=>resource==='candidates'?candidateApplications(index,row.id):(index.applications||[]).filter(a=>a.job_id===row.id);
 const filtered=rows.filter(row=>{
  const job=jobOf(row),candidate=candidateOf(row),co=companyOf(row);
  const text=[nameOf(row),row.email,row.phone,row.company_code,row.job_code,row.contact_name,row.contact_email,row.contact_phone,row.tax_number,row.industry,job?.title,co?.name,row.company_name,candidate?.email].filter(Boolean).join(' ');
  const linked=applications(row);
  return normalize(text).includes(normalize(search))&&(!status||adminStatus(row,resource)===status)&&(!company||(job?.company_id||row.company_id)===company)&&(!since||Boolean(row.created_at&&row.created_at.slice(0,10)>=since))
   &&(!params.get('job')||row.job_id===params.get('job'))&&(!params.get('candidate')||row.candidate_id===params.get('candidate'))
   &&(!presence||(resource==='candidates'?(presence==='with'?linked.length>0:presence==='without'?linked.length===0:linked.some(a=>a.current_submission_id)):(presence==='with'?!!row.current_submission_id:!row.current_submission_id)));
 }).sort((a,b)=>sort==='name'?nameOf(a).localeCompare(nameOf(b),'vi'):sort==='oldest'?(a.created_at||'').localeCompare(b.created_at||''):(b.created_at||'').localeCompare(a.created_at||''));
 const safePage=Math.min(page,Math.max(0,Math.ceil(filtered.length/20)-1));const displayed=filtered.slice(safePage*20,(safePage+1)*20);
 const statuses=[...new Set(rows.map(row=>adminStatus(row,resource)).filter(Boolean))];
 const reset=()=>{setSearch('');setStatus('');setCompany('');setPresence('');setSince('');setSort('newest');setPage(0);setParams({});};
 const changed=(set:(v:string)=>void)=>(v:string)=>{set(v);setPage(0);};
 const open=(id:string)=>{const next=new URLSearchParams(params);next.set('detail',id);setParams(next);};
 const close=()=>{const next=new URLSearchParams(params);next.delete('detail');setParams(next);};
 const detail=rows.find(row=>row.id===params.get('detail'));
 const refreshed=()=>{window.dispatchEvent(new Event('cvjd:approvals-changed'));query.reload();action.setSuccess('Đã cập nhật.');};
 const actionLinks=(row:AdminRow)=><div className="row-actions"><button type="button" className={resource==='companies'?'utility-action':undefined} title={resource==='companies'?'Xem chi tiết':undefined} aria-label={resource==='companies'?`Xem chi tiết ${row.name}`:undefined} onClick={()=>open(row.id)}>{resource==='companies'?<Eye size={17} aria-hidden="true"/>:'Chi tiết'}</button>{resource==='companies'&&!row.company_code&&row.registration_status!=='REJECTED'&&<button disabled={action.busy} onClick={()=>setApproveCompany(row)}>{row.registration_status==='PENDING'?'Duyệt công ty':'Cấp mã công ty'}</button>}{resource==='companies'&&row.registration_status==='PENDING'&&<button disabled={action.busy} onClick={()=>{setRejecting(row);setReason('');setReasonError('');}}>Từ chối</button>}{resource==='recruiters'&&<>{row.account_status!=='DISABLED'&&<button className="danger" disabled={action.busy} onClick={()=>setDisable(row)}>Vô hiệu hóa</button>}</>}{resource==='companies'&&<CompanyEmailAction company={row}/>}</div>;
 const cells=(row:AdminRow)=>{
  const job=jobOf(row),candidate=candidateOf(row),co=companyOf(row);
  switch(resource){
   case 'companies':return <><td><strong>{row.name}</strong><small className="row-meta">{row.tax_number||'Chưa có mã số thuế'}</small></td><td>{row.contact_name||'—'}<small className="row-meta">{row.contact_email}</small><small className="row-meta">{row.contact_phone}</small></td><td>{row.industry||'—'}</td><td><Badge value={adminStatus(row,resource)}/></td><td>{row.company_code||'Chưa cấp mã'}</td><td>{date(row.created_at)}</td><td>{actionLinks(row)}</td></>;

   case 'recruiters':return <><td><strong>{row.name}</strong><small className="row-meta">{row.email}</small></td><td>{row.company_name||co?.name||'—'}</td><td><Badge value={adminStatus(row,resource)}/></td><td>{date(row.created_at)}</td><td>{actionLinks(row)}</td></>;
   case 'jobs':return <><td><strong>{row.title}</strong>{row.job_code&&<small className="row-meta">{row.job_code}</small>}<small className="row-meta">{row.active_version_id?'JD đã công bố':'Chưa công bố JD'}</small></td><td>{row.company_name||co?.name||'—'}</td><td><Badge value={adminStatus(row,resource)}/></td><td>{index.applications?applications(row).length:'—'}</td><td>{date(row.created_at)}</td><td>{actionLinks(row)}</td></>;
   case 'candidates':return <><td><strong>{row.full_name}</strong></td><td>{row.email}<small className="row-meta">{row.phone}</small></td><td>{index.applications?<Link to={`/admin/applications?candidate=${row.id}`}>{applications(row).length} hồ sơ</Link>:'—'}</td><td>{date(row.created_at)}</td><td>{actionLinks(row)}</td></>;
   case 'applications':return <><td><strong>{candidate?.full_name||'Ứng viên chưa có thông tin'}</strong><small className="row-meta">{candidate?.email}</small></td><td>{job?.title||'Việc làm chưa có thông tin'}<small className="row-meta">{job?.company_name||co?.name||'—'}</small></td><td><Badge value={adminStatus(row,resource)}/></td><td>{date(row.created_at)}</td><td>{actionLinks(row)}</td></>;
   default:return null;
  }
 };
 return <><Header title={['companies','recruiters'].includes(resource)?'Công ty & Nhà tuyển dụng':resources[resource]} description={descriptions[resource]}/>
 {['companies','recruiters'].includes(resource)&&<nav className="admin-cv-tabs" aria-label="Công ty và nhà tuyển dụng"><Link aria-current={resource==='companies'?'page':undefined} to="/admin/companies">Công ty</Link><Link aria-current={resource==='recruiters'?'page':undefined} to="/admin/recruiters">Nhà tuyển dụng</Link></nav>}
 {['candidates','applications'].includes(resource)&&<nav className="admin-cv-tabs" aria-label="Ứng viên và hồ sơ"><Link aria-current={resource==='candidates'?'page':undefined} to="/admin/candidates">Ứng viên</Link><Link aria-current={resource==='applications'?'page':undefined} to="/admin/applications">Hồ sơ ứng tuyển</Link></nav>}
 <ErrorAlert error={action.error}/>{action.success&&<Notice>{action.success}</Notice>}
 {!!query.data?.unavailable.length&&<Notice>Một số dữ liệu liên quan chưa tải được. Tải lại để xem đủ thông tin liên kết.</Notice>}
 <Card><ManagementToolbar search={search} onSearch={changed(setSearch)} placeholder={searchHints[resource]||'Tìm kiếm…'} count={filtered.length} total={rows.length} onReset={reset} reloadTitle="Lấy danh sách và số chờ duyệt mới nhất, giữ bộ lọc hiện tại" onReload={()=>{query.reload();window.dispatchEvent(new Event('cvjd:approvals-changed'));}}>
 {statuses.length>0&&<Select label="Trạng thái" value={status} onChange={changed(setStatus)} options={[{value:'',label:'Tất cả trạng thái'},...statuses.map(value=>({value,label:labelVi(value)}))]}/>}
 {['jobs','applications','recruiters'].includes(resource)&&<Select label="Công ty" value={company} onChange={changed(setCompany)} options={[{value:'',label:'Tất cả công ty'},...(index.companies||[]).map(c=>({value:c.id,label:c.name||'Công ty'}))]}/>}
 {resource==='candidates'&&<Select label="Lịch sử ứng tuyển" value={presence} onChange={changed(setPresence)} options={[{value:'',label:'Tất cả'},{value:'with',label:'Đã ứng tuyển'},{value:'without',label:'Chưa ứng tuyển'},{value:'cv',label:'Có CV đã xử lý'}]}/>}
 <label className="field"><span>Từ ngày</span><input type="date" value={since} onChange={e=>changed(setSince)(e.target.value)}/></label><SortControl value={sort} onChange={changed(setSort)}/></ManagementToolbar>
 {query.loading?<Loading/>:query.error?<><ErrorAlert error={query.error}/><button onClick={query.reload}>Thử lại</button></>:!displayed.length?<Empty>{rows.length?'Không có kết quả phù hợp. Thử thay đổi hoặc đặt lại bộ lọc.':'Chưa có dữ liệu. Các đăng ký và hồ sơ mới sẽ xuất hiện tại đây.'}</Empty>:<Table mobileCards headers={columns[resource]}>{displayed.map(row=><tr key={row.id} id={`company-${row.id}`}>{cells(row)}</tr>)}</Table>}
 <ListPagination page={safePage} total={filtered.length} onChange={setPage}/></Card>
 {detail&&<AdminDetail resource={resource} row={detail} index={index} onClose={close}/>}
 {approveCompany&&<ConfirmDialog title="Duyệt và cấp mã công ty?" busy={action.busy} error={action.error} onCancel={()=>setApproveCompany(undefined)} onConfirm={()=>void action.run(()=>api.approveCompany(approveCompany.id),approved=>{setApprovedCompany({...approveCompany,...approved});setApproveCompany(undefined);refreshed();})}>Cấp mã 8 chữ số cho {approveCompany.name}. Tạo tài khoản người đại diện với mật khẩu tạm. Thành viên khác dùng mã đăng ký và phải chờ người quản lý duyệt.</ConfirmDialog>}
 {rejecting&&<ConfirmDialog title="Từ chối đăng ký công ty?" busy={action.busy} error={action.error} onCancel={()=>setRejecting(undefined)} onConfirm={()=>{if(!reason.trim()){setReasonError('Vui lòng nhập lý do từ chối.');return;}void action.run(()=>api.rejectCompany(rejecting.id,reason.trim()),()=>{setRejecting(undefined);refreshed();});}}><label className="field"><span>Lý do từ chối</span><textarea required maxLength={1000} value={reason} onChange={e=>{setReason(e.target.value);setReasonError('');}}/></label>{reasonError&&<p role="alert">{reasonError}</p>}</ConfirmDialog>}{approvedCompany&&<CompanyApprovalSuccess company={approvedCompany} onClose={()=>setApprovedCompany(undefined)}/>}
 {disable&&<ConfirmDialog title="Vô hiệu hóa tài khoản?" busy={action.busy} error={action.error} onCancel={()=>setDisable(undefined)} onConfirm={()=>void action.run(()=>api.recruiter(disable.id,'disable'),()=>{setDisable(undefined);refreshed();})}>Tài khoản {disable.name} sẽ không thể truy cập hệ thống.</ConfirmDialog>}</>;
}

function AdminDetail({resource,row,index,onClose}:{resource:AdminResource;row:AdminRow;index:AdminIndex;onClose:()=>void}){
 const job=resource==='jobs'?row:related(index,'jobs',row.job_id),candidate=resource==='candidates'?row:related(index,'candidates',row.candidate_id),company=related(index,'companies',job?.company_id||row.company_id);
 const applications=candidate?candidateApplications(index,candidate.id):job?(index.applications||[]).filter(a=>a.job_id===job.id):[];
 return <DetailDialog title={resource==='applications'?candidate?.full_name||'Hồ sơ ứng tuyển':adminName(row)} onClose={onClose}>{resource==='companies'?<CompanyReviewDetails company={row}/>:<><Badge value={adminStatus(row,resource)||'INFORMATIONAL'}/><dl className="facts"><dt>Email</dt><dd>{row.contact_email||row.email||candidate?.email||'—'}</dd><dt>Điện thoại</dt><dd>{row.contact_phone||row.phone||candidate?.phone||'—'}</dd><dt>Ngày tạo</dt><dd>{date(row.created_at)}</dd>{row.company_code&&<><dt>Mã công ty</dt><dd>{row.company_code}</dd></>}{row.tax_number&&<><dt>Mã số thuế</dt><dd>{row.tax_number}</dd></>}{row.address&&<><dt>Địa chỉ</dt><dd>{row.address}</dd></>}{row.contact_name&&<><dt>Người liên hệ</dt><dd>{row.contact_name}</dd></>}{row.registration_note&&<><dt>Ghi chú đăng ký</dt><dd>{row.registration_note}</dd></>}</dl></>}
 {(resource!=='companies'||(row.registration_status||'APPROVED')==='APPROVED')&&<div className="detail-links"><h3>Dữ liệu liên quan</h3>{company&&<Link className="button" to={`/admin/companies?detail=${company.id}`}>Công ty · {company.name}</Link>}{job&&<Link className="button" to={`/admin/jobs?detail=${job.id}`}>Việc làm · {job.title}</Link>}{candidate&&resource!=='candidates'&&<Link className="button" to={`/admin/candidates?detail=${candidate.id}`}>Ứng viên · {candidate.full_name}</Link>}{resource==='companies'&&<><Link className="button" to={`/admin/jobs?company=${row.id}`}>Việc làm của công ty</Link><Link className="button" to={`/admin/recruiters?company=${row.id}`}>Tài khoản công ty</Link><Link className="button" to={`/admin/companies/${row.id}/members`}>Chuyển quyền quản lý</Link></>}{job?.active_version_id&&job.public_slug&&<Link className="button" to={`/apply/${encodeURIComponent(job.public_slug)}`}>Xem JD đã công bố</Link>}{job&&<Link className="button" to={`/admin/applications?job=${job.id}`}>Hồ sơ của việc làm</Link>}</div>}
 {(resource==='candidates'||resource==='jobs')&&<section className="detail-history"><h3>Hồ sơ ứng tuyển ({applications.length})</h3>{applications.length?applications.map(a=><Link key={a.id} to={`/admin/applications?detail=${a.id}`}><strong>{related(index,'jobs',a.job_id)?.title||'Việc làm chưa có thông tin'}</strong><span>{related(index,'candidates',a.candidate_id)?.full_name}</span><Badge value={a.recruitment_status||'NEW'}/></Link>):<Empty>Chưa có hồ sơ ứng tuyển.</Empty>}</section>}
 {resource==='applications'&&<p className="muted detail-note">{row.current_submission_id?'Đã có lần nộp hoàn tất.':'Chưa có lần nộp hoàn tất.'} CV gốc, chi tiết lần nộp và điểm đánh giá thuộc không gian tuyển dụng của công ty.</p>}
 </DetailDialog>;
}
