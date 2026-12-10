import {useState} from 'react';
import type {Interpretation,ReviewItem,Evidence,Clause} from '../api/types';

const sectionMode=(label:unknown):Clause['requiredness']=>label==='requirements'?'REQUIRED':label==='preferred'?'PREFERRED':label==='responsibilities'?'RESPONSIBILITY':'INFORMATIONAL';

export function ExtractionAssistance({value,readOnly,onChange}:{value:Interpretation;readOnly:boolean;onChange:(v:Interpretation)=>void}){
 const [modes,setModes]=useState<Record<string,Clause['requiredness']>>({});
 const pending=value.review_items.filter(i=>!i.resolved);
 const sections=pending.filter(i=>/^SEMANTIC_(SECTION|CLAUSE)_SUGGESTION:/.test(i.message));
 const scopes=value.review_items.filter(i=>i.message.startsWith('BRANCH_SCOPE_REQUIRED:'));
 const finish=(item:ReviewItem,status:string,next=value)=>{
  const isSection=/^SEMANTIC_(SECTION|CLAUSE)_SUGGESTION:/.test(item.message);
  const chosen=modes[item.id]||sectionMode(item.details?.suggested_section);
  const reviewStatus=status==='ACCEPTED'&&isSection&&chosen!==sectionMode(item.details?.suggested_section)?'MODIFIED':status;
  const inactive=new Set(next.requirement_clauses.filter(c=>!['REQUIRED','PREFERRED'].includes(c.requiredness)).map(c=>c.id));
  onChange({...next,review_items:next.review_items.map(i=>i.id===item.id?{...i,resolved:true,details:{...i.details,review_status:reviewStatus,...(isSection?{reviewed_requiredness:chosen}:{})}}:i.message.startsWith('AMBIGUOUS_INTERPRETATION:')&&inactive.has(i.source_id||'')?{...i,resolved:true,details:{...i.details,review_status:'EXCLUDED_FROM_SCORING'}}:i)});
 };
 return <>
 {scopes.map(item=><section className="condition-box" key={item.id}><strong>Phạm vi vị trí tuyển dụng</strong><p>JD có các nhánh yêu cầu riêng. Chọn vị trí để không cộng điều kiện của cả hai nhánh.</p><label>Vị trí áp dụng <select disabled={readOnly} value={String(item.details?.selected_scope||'')} onChange={e=>{const selected=e.target.value;if(!selected)return;const original=(item.details?.original_requiredness||{}) as Record<string,Clause['requiredness']>;onChange({...value,requirement_clauses:value.requirement_clauses.map(c=>{if(!c.scope)return c;const active=c.scope===selected;const mode=active?(original[c.id]||'REQUIRED'):'INFORMATIONAL';return {...c,requiredness:mode,importance:mode==='REQUIRED'?'NORMAL':mode==='PREFERRED'?'LOW':null}}),review_items:value.review_items.map(i=>i.id===item.id?{...i,resolved:true,details:{...i.details,selected_scope:selected,review_status:'ACCEPTED'}}:i)})}}><option value="">Chọn vị trí</option>{((item.details?.branches||[]) as string[]).map(scope=><option key={scope} value={scope}>{scope==='manual'?'Manual Tester':scope==='automation'?'Automation Tester':scope}</option>)}</select></label></section>)}
 {!readOnly&&sections.map(item=>{const ids=new Set((item.details?.clause_ids||[]) as string[]);const mode=modes[item.id]||sectionMode(item.details?.suggested_section);const source=item.details?.evidence as Evidence|undefined;return <section className="condition-box" key={item.id} aria-label="Gợi ý phân loại nội dung"><strong>{source?.text||item.message.split(':').slice(1).join(':')}</strong><p>Gợi ý phân loại theo nội dung xung quanh. Chưa được dùng để chấm cho đến khi bạn áp dụng.</p><label>Phân loại <select value={mode} onChange={e=>setModes({...modes,[item.id]:e.target.value as Clause['requiredness']})}><option value="REQUIRED">Bắt buộc</option><option value="PREFERRED">Ưu tiên</option><option value="RESPONSIBILITY">Trách nhiệm công việc</option><option value="INFORMATIONAL">Thông tin / Quyền lợi</option></select></label><div className="actions"><button type="button" disabled={!ids.size} onClick={()=>finish(item,'ACCEPTED',{...value,requirement_clauses:value.requirement_clauses.map(c=>ids.has(c.id)?{...c,requiredness:mode,importance:mode==='REQUIRED'?'NORMAL':mode==='PREFERRED'?'LOW':null}:c)})}>Áp dụng phân loại</button><button type="button" onClick={()=>finish(item,'REJECTED')}>Bỏ qua gợi ý</button></div></section>;})}
 </>;
}
