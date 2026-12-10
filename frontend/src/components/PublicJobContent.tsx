import {useState} from 'react';
import type {PublicJob} from '../api/types';
import {Card} from './ui';

export function JobBulletList({items,collapsible=false}:{items:string[];collapsible?:boolean}){
  const [expanded,setExpanded]=useState(false);
  const canCollapse=collapsible&&items.length>6;
  return <><ul className="public-job-bullets">{(canCollapse&&!expanded?items.slice(0,6):items).map((text,i)=><li key={i}>{text}</li>)}</ul>{canCollapse&&<button type="button" className="job-disclosure" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>{expanded?'Thu gọn':`Xem thêm (${items.length-6})`}</button>}</>;
}
export function PublicJobContent({job}:{job:PublicJob}){
  const sections=job.sections||[];
  const titles:Record<string,string>={description:'Mô tả công việc',requirements:'Yêu cầu ứng viên',benefits:'Quyền lợi',information:'Địa điểm & thời gian'};
  return <div className="public-job-content">
    {['description','requirements','benefits','information'].map(kind=>{
      const items=sections.filter(s=>s.kind===kind).flatMap(s=>s.items);
      if(!items.length)return null;
      return <Card title={titles[kind]} key={kind}>{kind==='requirements'?<>{['REQUIRED','PREFERRED','OTHER'].map(level=>{
        const rows=items.filter(item=>level==='OTHER'?!['REQUIRED','PREFERRED'].includes(item.requiredness||''):item.requiredness===level);
        return rows.length?<section className="public-requirement-level" key={level}><h3>{level==='REQUIRED'?'Bắt buộc':level==='PREFERRED'?'Ưu tiên':'Yêu cầu khác'}</h3><JobBulletList items={rows.map(r=>r.text)}/></section>:null;
      })}</>:<JobBulletList items={items.map(i=>i.text)} collapsible={kind==='description'||kind==='benefits'}/>}</Card>;
    })}
    {(!sections.length||!sections.some(s=>s.kind==='requirements')||sections.some(s=>s.kind==='overview'))&&<Card><details className="public-full-jd"><summary>Thông tin đầy đủ</summary><div className="public-source-text">{job.description}</div></details></Card>}
  </div>;
}
