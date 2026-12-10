import {useEffect,useState} from 'react';
import {api} from '../api/services';
import {ErrorAlert,Loading} from '../components/ui';

export function PublicSubmissionStatus(){
  const token=window.location.hash.slice(1);
  const [data,setData]=useState<{receipt:string;status:string;message:string|null}>();
  const [error,setError]=useState<unknown>();
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    let disposed=false;let timer:ReturnType<typeof setTimeout>;
    const load=async()=>{try{const result=await api.tracking(token);if(disposed)return;
      setData(result);setError(undefined);
      if(['SUBMITTED','PROCESSING'].includes(result.status))timer=setTimeout(()=>void load(),2500);
    }catch(e){if(!disposed)setError(e);}};
    void load();return()=>{disposed=true;clearTimeout(timer);};
  },[token,revision]);
  const labels:Record<string,string>={SUBMITTED:'Đang chờ xử lý',PROCESSING:'Đang xử lý',PROCESSED:'Đã xử lý',FAILED:'Xử lý thất bại',NEEDS_RESUBMISSION:'Cần nộp lại CV — chưa xếp hạng'};
  return <main className="public-page"><h1>Theo dõi xử lý hồ sơ</h1><ErrorAlert error={error}/>
    {!data&&!error?<Loading/>:data&&<><p>Mã hồ sơ: <strong>{data.receipt}</strong></p>
      <p role="status">{labels[data.status]||data.status}</p>{data.message&&<p>{data.message}</p>}</>}
    <button onClick={()=>setRevision(v=>v+1)}>Tải lại</button><p>Giữ riêng liên kết này để theo dõi hồ sơ.</p>
  </main>;
}
