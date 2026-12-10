import {api} from '../api/services';
import type {AdminResource,AdminRow} from '../api/types';
export type AdminIndex = Partial<Record<AdminResource,AdminRow[]>>;

async function allRows(resource:AdminResource):Promise<AdminRow[]>{
 const rows:AdminRow[]=[];const seen=new Set<string>();
 for(let offset=0;;offset+=500){
  const batch=await api.admin(resource,offset,500);
  if(batch.some(row=>seen.has(row.id)))throw new Error('Danh sách đã thay đổi trong lúc tải. Vui lòng tải lại.');
  batch.forEach(row=>{seen.add(row.id);rows.push(row);});
  if(batch.length<500)return rows;
 }
}
export async function loadAdminWorkspace(resource:AdminResource){
 const resources=[...new Set<AdminResource>([resource,'companies','jobs','candidates','applications'])];
 const results=await Promise.allSettled(resources.map(allRows));
 const index:AdminIndex={};const unavailable:string[]=[];
 results.forEach((result,i)=>{if(result.status==='fulfilled')index[resources[i]]=result.value;else if(resources[i]===resource)throw result.reason;else unavailable.push(resources[i]);});
 return {rows:index[resource]||[],index,unavailable};
}
export function related(index:AdminIndex,resource:AdminResource,id?:string){return index[resource]?.find(row=>row.id===id);}
export function adminName(row:AdminRow){return row.name||row.full_name||row.title||'Hồ sơ ứng tuyển';}
export function adminStatus(row:AdminRow,resource:AdminResource){return resource==='companies'?row.registration_status||'APPROVED':resource==='recruiters'?row.account_status||'':resource==='applications'?row.recruitment_status||'NEW':row.status||'';}
export function candidateApplications(index:AdminIndex,id:string){return index.applications?.filter(row=>row.candidate_id===id)||[];}
