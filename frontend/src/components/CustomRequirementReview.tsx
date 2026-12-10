import {useState} from 'react';
import {api} from '../api/services';
import type {Atom,Mention,Evidence,Interpretation} from '../api/types';
import {Field,Select,ErrorAlert} from './ui';

const taxonomyKinds = [
 {value:'TECHNICAL_SKILL',label:'Kỹ năng chuyên môn',category:'technical'},
 {value:'CAPABILITY',label:'Năng lực chuyên môn',category:'technical'},
 {value:'SOFT_SKILL',label:'Kỹ năng mềm',category:'soft_skill'},
 {value:'ROLE',label:'Vị trí công việc',category:'experience'},
 {value:'INDUSTRY',label:'Lĩnh vực',category:'experience'},
 {value:'DEGREE',label:'Bằng cấp',category:'education'},
 {value:'MAJOR',label:'Chuyên ngành',category:'education'},
 {value:'LANGUAGE',label:'Ngoại ngữ',category:'language'},
 {value:'CERTIFICATION',label:'Chứng chỉ',category:'certification'},
] as const;

export function CustomRequirementReview({atom,value,sources,taxonomyVersion,readOnly,onChange,onClose}:{atom:Atom;value:Interpretation;sources:Evidence[];taxonomyVersion?:string;readOnly:boolean;onChange:(atom:Atom,mention?:Mention)=>void;onClose:()=>void}){
 const mention=value.mentions.find(m=>m.id===atom.mention_ids[0]);
 const [mode,setMode]=useState('');const [text,setText]=useState(mention?.surface||'');
 const [results,setResults]=useState<{concept_id:string;canonical:string;entity_type:string}[]>([]);const [error,setError]=useState<unknown>();const [busy,setBusy]=useState(false);
 if(!mention)return null;
 const kind=taxonomyKinds.find(k=>k.value===mention.entity_type)||taxonomyKinds.find(k=>k.category===atom.category)!;
 const reset={reviewed_at:null,reviewed_by:null,review_fingerprint:null,selected_concept_id:null};
 const unresolvedMention={...mention,concept_id:null,canonical_name:null,normalization_method:'UNRESOLVED',normalization_score:null};
 const source=sources.find(e=>text.trim()&&e.text.includes(text.trim()));
 const context=sources.filter(e=>e.document_id===mention.evidence.document_id&&e.start<=mention.evidence.start&&e.end>=mention.evidence.end).sort((a,b)=>(b.end-b.start)-(a.end-a.start))[0]||atom.evidence[0]||mention.evidence;
 const suggestions=(mention.semantic_suggestions||[]).filter(s=>s.taxonomy_version===taxonomyVersion).filter((s,i,all)=>all.findIndex(x=>x.concept_id===s.concept_id)===i).slice(0,4);
 const canConfirm=atom.mention_ids.length===1&&['TECHNICAL_SKILL','CAPABILITY','SOFT_SKILL'].includes(kind.value)&&!atom.experience_constraint&&!atom.numeric_constraint;
 return <div className="condition-box custom-requirement-review"><strong>{mention.surface}</strong>
  <blockquote className="evidence" aria-label="Câu gốc trong JD"><p>{context.text}</p>{context.section&&<small>Mục: {context.section}</small>}</blockquote>
  <p className="muted custom-review-status">{atom.resolution_status==='RECRUITER_CONFIRMED_CUSTOM'?'Đã xác nhận':atom.selected_concept_id?'Đã chuẩn hóa':'Cần rà soát'}</p>
  {!readOnly&&!mention.concept_id&&!atom.selected_concept_id&&suggestions.length>0&&<div className="semantic-concept-options"><strong>Concept liên quan</strong><div className="actions">{suggestions.map(s=><button type="button" key={s.concept_id} disabled={atom.mention_ids.length!==1} onClick={()=>{onChange({...atom,...reset,selected_concept_id:s.concept_id,category:(taxonomyKinds.find(k=>k.value===s.entity_type)?.category||atom.category) as Atom['category'],resolution_status:'RESOLVED'},{...mention,concept_id:s.concept_id,canonical_name:s.canonical,entity_type:s.entity_type,normalization_method:'RECRUITER_SELECTED',normalization_score:null,semantic_suggestions:[]});onClose();}}>{s.canonical}</button>)}</div></div>}
  {!readOnly&&<><Select label="Loại yêu cầu" value={kind.value} options={taxonomyKinds.map(k=>({value:k.value,label:k.label}))} onChange={entityType=>{const next=taxonomyKinds.find(k=>k.value===entityType)!;setResults([]);setMode('');onChange({...atom,...reset,category:next.category as Atom['category'],resolution_status:'UNRESOLVED'},{...unresolvedMention,entity_type:entityType});}}/>
   <div className="actions"><button type="button" disabled={!taxonomyVersion||atom.mention_ids.length!==1} onClick={()=>{setMode('choose');setResults([]);}}>Chọn thuật ngữ có sẵn</button><button type="button" onClick={()=>setMode('edit')}>Sửa</button><button type="button" disabled={!canConfirm} onClick={()=>{onChange({...atom,...reset,resolution_status:'RECRUITER_CONFIRMED_CUSTOM'},unresolvedMention);onClose();}}>Xác nhận giữ nguyên</button></div>
   {!canConfirm&&<p className="muted custom-review-hint">Loại này cần chọn một thuật ngữ đã công bố trong từ điển thuật ngữ.</p>}
   {mode&&<div className="custom-term-editor"><Field label={mode==='edit'?'Cụm từ trong câu JD':'Tìm thuật ngữ đã công bố'} value={text} onChange={e=>setText(e.target.value)}/>
    {mode==='edit'?<button type="button" disabled={!source} onClick={()=>{if(!source)return;const surface=text.trim();const index=source.text.indexOf(surface);const start=source.start+[...source.text.slice(0,index)].length;onChange({...atom,...reset,resolution_status:'UNRESOLVED'},{...mention,surface,semantic_suggestions:[],concept_id:null,canonical_name:null,normalization_method:'UNRESOLVED',normalization_score:null,evidence:{...source,text:surface,start,end:start+[...surface].length}});setMode('');}}>Lưu cụm từ</button>:<><button type="button" disabled={busy} onClick={()=>{setBusy(true);setError(undefined);void api.searchConcepts(taxonomyVersion!,text,atom.category,kind.value).then(setResults).catch(setError).finally(()=>setBusy(false));}}>Tìm</button><div className="actions">{results.map(c=><button type="button" key={c.concept_id} onClick={()=>{onChange({...atom,...reset,selected_concept_id:c.concept_id,category:(taxonomyKinds.find(k=>k.value===c.entity_type)?.category||atom.category) as Atom['category'],resolution_status:'RESOLVED'},{...mention,concept_id:c.concept_id,canonical_name:c.canonical,entity_type:c.entity_type,normalization_method:'RECRUITER_SELECTED'});onClose();}}>{c.canonical}</button>)}</div></>}
    <button className="custom-term-close" type="button" onClick={()=>setMode('')}>Đóng</button><ErrorAlert error={error}/>
   </div>}
  </>}
 </div>;
}
