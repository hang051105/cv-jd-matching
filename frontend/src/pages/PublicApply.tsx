import {useState} from 'react';
import {useParams} from 'react-router-dom';
import {api} from '../api/services';
import {useLoad} from '../hooks';
import {ErrorAlert,Loading} from '../components/ui';
import {PublicJobContent} from '../components/PublicJobContent';
import {PublicApplicationForm} from '../components/PublicApplicationForm';
export function PublicApply(){
  const {slug=''}=useParams();const data=useLoad(()=>api.publicJob(slug),slug);const [submitted,setSubmitted]=useState(false);
  if(data.loading)return <Loading/>;
  if(data.error)return <main className="public-page apply-page"><h1>Tin tuyển dụng chưa khả dụng</h1><ErrorAlert error={data.error}/><button onClick={data.reload}>Tải lại</button></main>;
  const job=data.data!;
  const focusForm=()=>{document.getElementById('application-form')?.scrollIntoView({behavior:'smooth',block:'start'});document.querySelector<HTMLInputElement>('#application-form input[name=full_name]')?.focus({preventScroll:true});};
  return <main className="public-page apply-page"><div className="brand public-brand">CV Match <small>TUYỂN DỤNG</small></div>
    <header className="public-header job-public-header"><div><p className="eyebrow">CƠ HỘI NGHỀ NGHIỆP</p><h1>{job.title}</h1>{job.company_name&&<p className="job-company-name">{job.company_name}</p>}{!!job.metadata?.length&&<p className="job-header-meta">{job.metadata.filter(m=>m.value.trim()).map(m=>`${m.label}: ${m.value}`).join(' · ')}</p>}</div>{!submitted&&<button className="primary" type="button" onClick={focusForm}>Ứng tuyển ngay</button>}</header>
    <div className="public-grid"><PublicJobContent job={job}/><PublicApplicationForm key={slug} slug={slug} onComplete={()=>setSubmitted(true)}/></div>
    {!submitted&&<div className="public-mobile-cta"><button className="primary" type="button" onClick={focusForm}>Ứng tuyển ngay</button></div>}
  </main>;
}
