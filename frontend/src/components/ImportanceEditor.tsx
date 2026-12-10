import {useState} from 'react';
import type {Expression,Importance,JobVersion} from '../api/types';
import {categoryLabels,Field,Select} from './ui';
import {EvidenceList} from './RequirementReview';

const names:Record<Importance,string>={HIGH:'Cao',NORMAL:'Bình thường',LOW:'Thấp'};
const ids=(node:Expression):string[]=>node.type==='ATOM'?(node.atom_id?[node.atom_id]:[]):node.children.flatMap(ids);
export function ImportanceEditor({version,overrides,saved,onChange,onSave,busy,groups=Object.keys(categoryLabels)}:{groups?:string[];version:JobVersion;overrides:Record<string,Importance>;saved:Record<string,Importance>;onChange:(v:Record<string,Importance>)=>void;onSave:()=>void;busy:boolean}){
 const [search,setSearch]=useState('');const [category,setCategory]=useState('');
 const rows=version.requirement_clauses.filter(c=>c.requiredness==='REQUIRED'||c.requiredness==='PREFERRED').map(clause=>{
  const atomIds=new Set(ids(clause.expression));const atoms=version.requirement_atoms.filter(a=>atomIds.has(a.id));
  const mentionIds=new Set(atoms.flatMap(a=>a.mention_ids));
  const terms=[...new Set(version.mentions.filter(m=>mentionIds.has(m.id)).map(m=>m.canonical_name||m.surface))];
  const duration=atoms.flatMap(a=>{const d=a.skill_duration||a.experience_constraint?.duration;if(!d)return [];const unit=d.unit==='months'?'tháng':'năm';return [d.comparator==='BETWEEN'?`${d.value}–${d.upper_value} ${unit}`:`${({GTE:'Tối thiểu ',GT:'Trên ',LT:'Dưới ',LTE:'Tối đa ',EQ:'Đúng '} as Record<string,string>)[d.comparator]||''}${d.value} ${unit}`];});
  const fullTitle=[...duration,...terms].join(' · ')||clause.expression.source_text||clause.evidence[0]?.text||'Yêu cầu khác';
  const title=fullTitle.length>150?fullTitle.slice(0,147)+'…':fullTitle;
  const categories=[...new Set(atoms.map(a=>a.category))].filter(c=>groups.includes(c));
  const base=clause.importance||(clause.requiredness==='PREFERRED'?'LOW':clause.requiredness==='REQUIRED'?'NORMAL':null);
  return {clause,title,categories,base};
 });
 const changed=Object.keys({...saved,...overrides}).filter(id=>saved[id]!==overrides[id]).length;
 const visible=rows.filter(r=>(!category||r.categories.some(c=>c===category))&&`${r.title} ${r.clause.evidence.map(e=>e.text).join(' ')}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
 const categories=groups;
 return <form className="importance-editor" onSubmit={e=>{e.preventDefault();onSave();}}>
  <p className="muted">Chọn mức quan trọng để ưu tiên yêu cầu khi chấm điểm. Mức cao có ảnh hưởng nhiều hơn mức thấp.</p>
  <div className="importance-toolbar"><Field label="Tìm yêu cầu" placeholder="Ví dụ: React, kinh nghiệm, tiếng Anh" value={search} onChange={e=>setSearch(e.target.value)}/><Select label="Nhóm yêu cầu" value={category} onChange={setCategory} options={[{value:'',label:'Tất cả nhóm'},...categories.map(value=>({value,label:categoryLabels[value]||(value==='other'?'Nội dung khác trong JD':value)}))]}/></div>
  <p className="muted importance-count">Hiển thị {visible.length}/{rows.length} yêu cầu · JD phiên bản {version.version_number}</p>
  <div className="importance-list">{categories.filter(c=>!category||c===category).map(group=>{
   const members=visible.filter(r=>r.categories.some(c=>c===group));if(!members.length&&search.trim())return null;
   return <section className="importance-group" key={group}><h3>{categoryLabels[group]||(group==='other'?'Nội dung khác trong JD':group)} <span className="muted">({members.length})</span></h3>{!members.length&&<p className="muted importance-empty-group">JD đang công bố chưa có yêu cầu thuộc nhóm này.</p>}{members.map(({clause,title,base})=><article className={`importance-row ${saved[clause.id]!==overrides[clause.id]?'importance-changed':''}`} key={clause.id}>
    <div className="importance-content"><strong>{title}</strong><span className="importance-meta">{clause.requiredness==='REQUIRED'?'Bắt buộc':clause.requiredness==='PREFERRED'?'Ưu tiên':clause.requiredness==='RESPONSIBILITY'?'Trách nhiệm':'Thông tin'}{overrides[clause.id]?' · Đã tùy chỉnh':''}</span><details><summary>Xem câu gốc</summary><EvidenceList items={clause.evidence}/></details></div>
    <Select label={title} value={overrides[clause.id]||''} disabled={busy} options={[{value:'',label:base?`Mặc định · ${names[base]}`:'Theo JD · Chưa đặt mức'},...(['HIGH','NORMAL','LOW'] as const).map(value=>({value,label:names[value]}))]} onChange={value=>{const next={...overrides};if(value)next[clause.id]=value as Importance;else delete next[clause.id];onChange(next);}}/>
   </article>)}</section>;
  })}</div>
  {!visible.length&&<p className="importance-empty">Không tìm thấy yêu cầu phù hợp.</p>}
  <div className="importance-save"><span aria-live="polite">{changed?`${changed} thay đổi chưa lưu`:'Đã lưu tất cả thay đổi'}</span><div className="actions"><button type="button" disabled={busy||!changed} onClick={()=>onChange({...saved})}>Hủy thay đổi</button><button className="primary" disabled={busy||!changed}>Lưu mức quan trọng</button></div></div>
 </form>;
}
