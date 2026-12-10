import {useEffect} from 'react';
import type {Interpretation,Expression} from '../api/types';
import {ApiError,errorText} from '../api/client';
import {hasAmbiguity,hasInvalidExperienceChoice} from './RequirementReview';
const ids=(n:Expression):string[]=>n.type==='ATOM'?[n.atom_id!]:n.children.flatMap(ids);
export interface JDProblem {message:string;clauseId?:string;source?:string}
const noProblems:JDProblem[]=[];
export function reviewProblems(value:Interpretation):JDProblem[]{
 const out:JDProblem[]=[];
 for(const clause of value.requirement_clauses.filter(c=>['REQUIRED','PREFERRED'].includes(c.requiredness))){
  const base={clauseId:clause.id,source:clause.evidence.map(e=>e.text).join(' ')};
  if(hasInvalidExperienceChoice(clause.expression,value))out.push({...base,message:'Số năm không thể thay thế vị trí hoặc lĩnh vực. Chọn Cần tất cả ở nhóm ngoài và gom các lĩnh vực vào nhóm Cần ít nhất một bên trong.'});
  if(hasAmbiguity(clause.expression))out.push({...base,message:ids(clause.expression).length?'Chưa xác định cách kết hợp điều kiện. Chọn Cần tất cả, Cần ít nhất một hoặc cách kết hợp phù hợp.':'Câu này chưa có tiêu chí riêng. Nếu đây là câu dẫn, chọn Không phải yêu cầu riêng trong khung bên dưới.'});
  const active=new Set(ids(clause.expression));
  for(const atom of value.requirement_atoms.filter(a=>active.has(a.id))){
   const unresolved=atom.mention_ids.map(id=>value.mentions.find(m=>m.id===id)).filter(m=>m&&!m.concept_id);
   if(unresolved.length&&atom.resolution_status!=='RECRUITER_CONFIRMED_CUSTOM')out.push({...base,message:'Chưa chọn thuật ngữ chuẩn hoặc xác nhận giữ nguyên: '+unresolved.map(m=>m!.surface).join(', ')});
  }
 }
 for(const item of value.review_items.filter(i=>i.mandatory&&!i.resolved&&!i.message.startsWith('RECRUITER_CONFIRMATION_REQUIRED'))){
  if(item.message.startsWith('AMBIGUOUS_INTERPRETATION:'))continue;
  const clause=value.requirement_clauses.find(c=>c.id===item.source_id);
  out.push({clauseId:clause?.id,source:clause?.evidence.map(e=>e.text).join(' '),message:item.message.startsWith('BRANCH_SCOPE_REQUIRED:')?'Chưa chọn vị trí áp dụng cho các nhánh JD.':'Còn mục rà soát bắt buộc chưa hoàn tất.'});
 }
 return out;
}
const fields:Record<string,string>={mentions:'thuật ngữ',requirement_atoms:'điều kiện',requirement_clauses:'nhóm yêu cầu',requirement_tree:'cây điều kiện',review_items:'mục rà soát',numeric_constraint:'điều kiện số',experience_constraint:'kinh nghiệm',duration:'thời lượng',value:'giá trị',upper_value:'giá trị tối đa',comparator:'cách so sánh',expression:'kết hợp điều kiện',children:'điều kiện con',min_count:'số lựa chọn tối thiểu',mention_ids:'thuật ngữ tham chiếu',evidence:'câu nguồn',resolution_status:'trạng thái rà soát',selected_concept_id:'thuật ngữ đã chọn'};
const codes:Record<string,string>={INVALID_EVIDENCE:'Câu nguồn đã bị thay đổi hoặc không khớp nội dung JD gốc. Chọn lại cụm từ từ câu nguồn.',INVALID_REFERENCE:'Điều kiện đang tham chiếu thuật ngữ không còn tồn tại hoặc sai loại. Kiểm tra lại nhóm được chỉ ra.',CUSTOM_CATEGORY_UNSUPPORTED:'Yêu cầu tự định nghĩa chỉ áp dụng cho một kỹ năng, không kèm điều kiện số hoặc kinh nghiệm.',CUSTOM_REVIEW_REQUIRED:'Có yêu cầu chưa được xác nhận hoặc đã thay đổi sau khi xác nhận.',SELECTION_REVIEW_REQUIRED:'Concept đã chọn cần được xác nhận lại sau khi sửa nhóm điều kiện.',AMBIGUOUS_REQUIREMENT:'Còn nhóm điều kiện Chưa xác định.',INVALID_SELECTION:'Thuật ngữ đã chọn không thuộc loại yêu cầu hoặc không có trong từ điển đang dùng.',CROSS_CATEGORY_CHOICE_UNSUPPORTED:'Nhóm lựa chọn đang trộn nhiều loại tiêu chí. Tách các điều kiện bắt buộc riêng.',CROSS_COMPONENT_CHOICE_UNSUPPORTED:'Nhóm lựa chọn đang trộn bằng cấp và chuyên ngành. Hai phần cần nhóm riêng.',EXPERIENCE_COMPARATOR_UNSUPPORTED:'Cách so sánh thời lượng kinh nghiệm chưa được hỗ trợ. Kiểm tra mức tối thiểu, tối đa, giới hạn nghiêm ngặt hoặc khoảng thời gian theo câu nguồn.',REVIEW_INCOMPLETE:'Còn mục rà soát bắt buộc chưa hoàn tất.'};
Object.assign(codes, {
 ATOM_ENTITY_ASSOCIATION_UNSPECIFIED: 'Điều kiện này cần đúng một đối tượng để chấm điểm.',
 LANGUAGE_PROFICIENCY_POLICY_UNSPECIFIED: 'Điều kiện ngoại ngữ có ngưỡng điểm cần chỉ rõ một kỳ thi trong câu nguồn.',
 QUALIFIER_SCORING_UNDEFINED: 'Điều kiện này chưa có quy tắc chấm điểm phù hợp.',
});
export function JDValidation({error,value,problems=noProblems}:{error:unknown;value?:Interpretation;problems?:JDProblem[]}){
 const details=error instanceof ApiError?error.issues.map(issue=>{
  const path=issue.path;const list=path.findIndex(p=>['mentions','requirement_atoms','requirement_clauses'].includes(String(p)));const type=String(path[list]);const index=Number(path[list+1]);
  const entry=value&&list>=0?value[type as 'mentions'|'requirement_atoms'|'requirement_clauses']?.[index]:undefined;
  const clause=type==='requirement_clauses'?value?.requirement_clauses[index]:value?.requirement_clauses.find(c=>ids(c.expression).some(id=>type==='requirement_atoms'?id===entry?.id:value.requirement_atoms.find(a=>a.id===id)?.mention_ids.includes(entry?.id||'')));
  const reason=issue.type==='extra_forbidden'?'có trường không được hỗ trợ':issue.type==='missing'?'thiếu giá trị bắt buộc':'giá trị hoặc cấu trúc chưa hợp lệ';
  return {message:(codes[issue.type]||path.filter(p=>!['body','interpretation'].includes(String(p))).map(p=>typeof p==='number'?String(p+1):fields[p]||p).join(' → ')+': '+reason),clauseId:clause?.id,source:clause?.evidence.map(e=>e.text).join(' ')};
 }):[];
 const items=[...problems,...details];
 useEffect(()=>{
  if(!error&&!problems.length)return;
  const nodes=[...document.querySelectorAll<HTMLElement>('[data-clause-id]')];
  const marked: {node:HTMLElement;tab:string|null;description:string|null}[]=[];
  items.forEach((item,i)=>{
   const node=nodes.find(n=>n.dataset.clauseId===item.clauseId);if(!node)return;
   if(!marked.some(m=>m.node===node)){
    marked.push({node,tab:node.getAttribute('tabindex'),description:node.getAttribute('aria-describedby')});
    node.classList.add('jd-validation-target');node.setAttribute('tabindex','-1');
    node.setAttribute('aria-describedby','jd-validation-item-'+i);node.dataset.validationMessage=item.message;
   }
  });
  const first=marked[0]?.node||document.getElementById('jd-validation');
  first?.scrollIntoView?.({behavior:window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});
  first?.focus({preventScroll:true});
  return ()=>marked.forEach(({node,tab,description})=>{
   node.classList.remove('jd-validation-target');delete node.dataset.validationMessage;
   if(tab===null)node.removeAttribute('tabindex');else node.setAttribute('tabindex',tab);
   if(description===null)node.removeAttribute('aria-describedby');else node.setAttribute('aria-describedby',description);
  });
  // A fresh submit (even with identical issues) navigates again; typing does not.
 },[error,problems]);
 if(!error&&!problems.length)return null;
 // Local review problems already mark their owning rows. Keep accessible
 // descriptions for those rows without repeating the entire JD in a banner.
 const descriptions=problems.map((item,i)=><span className="sr-only" key={i} id={'jd-validation-item-'+i}>{item.message}</span>);
 if(!error)return <>{descriptions}</>;
 return <>{descriptions}<div id="jd-validation" role="alert" className="alert error"><strong>{error instanceof ApiError?(codes[error.code]||errorText(error)):errorText(error)}</strong>{details.length>0&&<ul>{details.map((item,i)=><li key={i} id={'jd-validation-item-'+(problems.length+i)}><p>{item.message}</p>{item.source&&<blockquote>{item.source}</blockquote>}</li>)}</ul>}</div></>;
}
