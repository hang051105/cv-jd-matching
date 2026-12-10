import {useState} from 'react';
import {useParams} from 'react-router-dom';
import {useAuth} from '../auth';
import {api} from '../api/services';
import {useLoad,useAction} from '../hooks';
import type {User} from '../api/types';
import {Header,Card,Field,Table,Badge,Loading,ErrorAlert,Pager,ConfirmDialog,Notice} from '../components/ui';

export function Members(){
 const {user,restore}=useAuth();const params=useParams();const id=params.companyId||user?.company_id||'';
 const [search,setSearch]=useState(''),[offset,setOffset]=useState(0);
 const company=useLoad(()=>api.companyInfo(id),id);
 const query=useLoad(()=>api.members(id,search,offset),`${id}:${search}:${offset}`);
 const action=useAction();const [change,setChange]=useState<{member:User;status:'APPROVED'|'REJECTED'|'DISABLED'|'TRANSFER'}>();
 const primary=company.data?.primary_recruiter_id;const admin=user?.role==='ADMIN';
 function refreshed(){setChange(undefined);query.reload();company.reload();restore();action.setSuccess('Đã cập nhật thành viên.');}
 return <><Header title="Quản lý thành viên" description={company.data?.name||'Tài khoản tuyển dụng của công ty'}/><ErrorAlert error={action.error}/>{action.success&&<Notice>{action.success}</Notice>}
 <Card><Field label="Tìm thành viên" value={search} onChange={e=>{setSearch(e.target.value);setOffset(0);}}/>
 {!primary&&!company.loading&&<Notice>Công ty chưa có người quản lý. ADMIN cần chỉ định một thành viên đã được duyệt.</Notice>}
 {query.loading||company.loading?<Loading/>:query.error||company.error?<ErrorAlert error={query.error||company.error}/>:<Table mobileCards headers={['Thành viên','Email','Trạng thái','Quản lý','Thao tác']}>{(query.data||[]).map(member=><tr key={member.id}><td>{member.name}</td><td>{member.email}</td><td><Badge value={member.account_status}/>{member.must_change_password&&<small className="block muted">Cần đổi mật khẩu tạm</small>}</td><td>{primary===member.id?'Người quản lý':'—'}</td><td>{member.id!==primary&&<div className="actions">{!admin&&<>{member.account_status!=='APPROVED'&&<button disabled={action.busy} onClick={()=>setChange({member,status:'APPROVED'})}>Phê duyệt</button>}{member.account_status==='PENDING'&&<button disabled={action.busy} onClick={()=>setChange({member,status:'REJECTED'})}>Từ chối</button>}{member.account_status!=='DISABLED'&&<button disabled={action.busy} onClick={()=>setChange({member,status:'DISABLED'})}>Vô hiệu hóa</button>}</>}{member.account_status==='APPROVED'&&!member.must_change_password&&<button disabled={action.busy} onClick={()=>setChange({member,status:'TRANSFER'})}>{primary?'Chuyển quyền quản lý':'Chỉ định quản lý'}</button>}</div>}</td></tr>)}</Table>}
 <Pager offset={offset} count={query.data?.length||0} onChange={setOffset}/></Card>
 {change&&<ConfirmDialog title={change.status==='TRANSFER'?'Chuyển quyền quản lý?':'Cập nhật trạng thái thành viên?'} busy={action.busy} error={action.error} onCancel={()=>setChange(undefined)} onConfirm={()=>void action.run(async()=>{if(change.status==='TRANSFER')await api.transferManager(id,change.member.id,primary||null);else await api.memberStatus(id,change.member.id,change.status);},refreshed)}>{change.member.name} · {change.member.email}{change.status==='TRANSFER'&&<span>Người quản lý hiện tại sẽ mất quyền quản lý thành viên; dữ liệu tuyển dụng được giữ nguyên.</span>}</ConfirmDialog>}</>;
}
