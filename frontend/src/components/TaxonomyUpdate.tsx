import {api} from '../api/services';
import {useLoad,useAction} from '../hooks';
import {Notice,ErrorAlert} from './ui';

export function TaxonomyUpdate({jobId,onUpdated}:{jobId:string;onUpdated:()=>void}){
 const status=useLoad(()=>api.taxonomyStatus(jobId),jobId);const action=useAction();
 if(!status.data?.stale)return null;
 return <Notice>Đã có từ điển mới {status.data.latest_taxonomy_version}. Kết quả hiện dùng {status.data.current_taxonomy_version}.
  <button disabled={action.busy} onClick={()=>void action.run(()=>api.upgrade(jobId,''),()=>{status.reload();onUpdated();})}>Cập nhật kết quả</button>
  <ErrorAlert error={action.error}/>
 </Notice>;
}
