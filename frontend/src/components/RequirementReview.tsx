import {ExtractionAssistance} from './ExtractionAssistance';
import {Fragment,useEffect,useState,useRef,useId,type ReactNode} from 'react';
import type {Atom,Clause,Expression,Interpretation,Numeric,Evidence,ReviewItem,CVFact} from '../api/types';
import {Card,Field,Select,categoryLabels,Empty} from './ui';
import {CustomRequirementReview} from './CustomRequirementReview';

// One CV line wrapped in a narrow column is stored as several overlapping spans
// (school, degree, dates). Stitch spans of the same document that overlap or touch,
// in source order, so the passage reads once instead of as repeated fragments.
export function mergeEvidenceTexts(items:Evidence[]):string[]{
 const points=(text:string)=>Array.from(text);
 const usable=(e:Evidence)=>typeof e.start==='number'&&typeof e.end==='number'&&points(e.text).length===e.end-e.start;
 const out:{doc:string;start:number;end:number;text:string}[]=[];const loose:string[]=[];
 for(const e of [...items].filter(usable).sort((a,b)=>a.document_id.localeCompare(b.document_id)||a.start-b.start||b.end-a.end)){
  const last=out[out.length-1];
  if(last&&last.doc===e.document_id&&e.start<=last.end+1){
   if(e.end>last.end){last.text+=(e.start>last.end?' ':'')+points(e.text).slice(Math.max(0,last.end-e.start)).join('');last.end=e.end;}
  }else out.push({doc:e.document_id,start:e.start,end:e.end,text:e.text});
 }
 for(const e of items)if(!usable(e))loose.push(e.text);
 return [...out.map(x=>x.text),...loose];
}
export function EvidenceList({items,employments=[]}:{items:Evidence[];employments?:CVFact[]}){
 const clean=(text:string)=>text.replace(/\s+/g,' ').trim();
 const sections:Record<string,string>={WORK_EXPERIENCE:'Kinh nghiệm làm việc',SKILLS:'Kỹ năng',PROJECTS:'Dự án',EDUCATION:'Học vấn',CERTIFICATIONS:'Chứng chỉ',LANGUAGES:'Ngoại ngữ'};
 const sources=[...new Set(items.map(e=>[e.section&&`Mục: ${sections[e.section]||e.section}`,e.page!=null&&`Trang ${e.page}`].filter(Boolean).join(' · ')))].filter(Boolean);
 const used=new Set<Evidence>();const paragraphs:string[]=[];
 for(const job of employments){
  const related=items.filter(e=>!used.has(e)&&job.evidence.some(j=>j.document_id===e.document_id&&j.start<e.end&&e.start<j.end));
  if(!related.length)continue;
  related.forEach(e=>used.add(e));
  paragraphs.push([job.position_raw,[job.start_date?.raw,job.end_date?.raw].filter(Boolean).join(' → '),job.company].filter(Boolean).join(' · '));
  const headers=[job.position_raw,job.company,job.start_date?.raw,job.end_date?.raw,[job.start_date?.raw,job.end_date?.raw].filter(Boolean).join(' - ')].filter(Boolean).map(x=>clean(x!));
  paragraphs.push(...mergeEvidenceTexts(related).map(clean).filter(t=>!headers.includes(t)));
 }
 paragraphs.push(...mergeEvidenceTexts(items.filter(e=>!used.has(e))).map(clean));
 return items.length?<div className="evidence-list"><blockquote>{[...new Set(paragraphs)].filter(Boolean).map((text,i)=><p key={i}>{text}</p>)}<footer>{sources.join(' · ')}</footer></blockquote></div>:null;
}
function atomIds(node:Expression|null):string[]{return !node?[]:node.type==='ATOM'?(node.atom_id?[node.atom_id]:[]):node.children.flatMap(atomIds);}
function clauseAtoms(clause:Clause,atoms:Atom[]){const ids=new Set(atomIds(clause.expression));return atoms.filter(a=>ids.has(a.id));}
export function groupExperienceFields(node:Expression,value:Interpretation):Expression{
 if(node.type==='ATOM')return node;
 const children=node.children.map(child=>groupExperienceFields(child,value));
 if(node.type!=='ALL_OF')return {...node,children};
 const fields=industryIds(value);
 const isField=(child:Expression)=>{const ids=atomIds(child);return ids.length>0&&ids.every(id=>fields.has(id));};
 const industryChildren=children.filter(isField);const rest=children.filter(child=>!isField(child));
 if(!rest.length||!industryChildren.length||industryChildren.length===1&&industryChildren[0].type!=='ATOM')return {...node,children};
 return {...node,children:[...rest,{type:'ALL_OF',atom_id:null,children:industryChildren,source_text:node.source_text}]};
}
function reviewResolved(value:Interpretation,item:ReviewItem){
  if(item.resolved||item.message.startsWith('RECRUITER_CONFIRMATION_REQUIRED'))return true;
  const clause=value.requirement_clauses.find(c=>c.id===item.source_id);
  return item.message.startsWith('AMBIGUOUS_INTERPRETATION:')&&(clause?!['REQUIRED','PREFERRED'].includes(clause.requiredness)||!hasAmbiguity(clause.expression):value.requirement_clauses.filter(c=>['REQUIRED','PREFERRED'].includes(c.requiredness)).every(c=>!hasAmbiguity(c.expression)));
}
export function hasAmbiguity(node:Expression|null):boolean{return !!node&&(node.type==='AMBIGUOUS'||node.children.some(hasAmbiguity));}
export function hasInvalidExperienceChoice(node:Expression,value:Interpretation):boolean{
 const kind=(child:Expression)=>{const rows=atomIds(child).map(id=>value.requirement_atoms.find(a=>a.id===id));
  if(rows.length&&rows.every(a=>a?.experience_constraint))return 'duration';
  if(rows.length&&rows.every(a=>a&&!a.experience_constraint&&a.mention_ids.length&&a.mention_ids.every(id=>value.mentions.some(m=>m.id===id&&['ROLE','INDUSTRY'].includes(m.entity_type)))))return 'scope';
  return 'other';};
 const kinds=node.children.map(kind);
 return (['ANY_OF','OPEN_ANY_OF'].includes(node.type)&&kinds.includes('duration')&&kinds.includes('scope'))||node.children.some(c=>hasInvalidExperienceChoice(c,value));
}
export function hasBlockingReview(value:Interpretation):boolean{
 if(value.requirement_clauses.some(c=>['REQUIRED','PREFERRED'].includes(c.requiredness)&&hasInvalidExperienceChoice(c.expression,value)))return true;
 const activeIds=new Set(value.requirement_clauses.filter(c=>['REQUIRED','PREFERRED'].includes(c.requiredness)).flatMap(c=>atomIds(c.expression)));
 return value.requirement_clauses.some(c=>['REQUIRED','PREFERRED'].includes(c.requiredness)&&hasAmbiguity(c.expression))||value.requirement_atoms.some(a=>activeIds.has(a.id)&&a.resolution_status!=='RECRUITER_CONFIRMED_CUSTOM'&&a.mention_ids.some(id=>value.mentions.some(m=>m.id===id&&!m.concept_id)))||value.review_items.some(item=>item.mandatory&&!item.message.startsWith('AMBIGUOUS_INTERPRETATION:')&&!reviewResolved(value,item));
}
export function prepareInterpretation(value:Interpretation):Interpretation{
  // Reunite source conjunctions after concept selection changes their category.
  const clauses:Clause[]=[];const merged=new Map<string,string>();
  const key=(c:Clause)=>{
   const atoms=clauseAtoms(c,value.requirement_atoms);const categories=new Set(atoms.map(a=>a.category));
   if(!atoms.length||categories.size!==1||!['ATOM','ALL_OF'].includes(c.expression.type)||hasAmbiguity(c.expression)||!c.evidence.length||c.evidence.some(e=>!e.source_parent_id))return null;
   return JSON.stringify([c.scope,c.requiredness,c.importance,[...categories],c.evidence.map(e=>[e.document_id,e.source_parent_id,e.start,e.end]).sort()]);
  };
  for(const clause of value.requirement_clauses){
   const match=key(clause);const first=match?clauses.find(c=>key(c)===match):undefined;
   if(first){
    const leaves=(n:Expression)=>n.type==='ALL_OF'?n.children:[n];
    const used=new Set(atomIds(first.expression));
    if(atomIds(clause.expression).some(id=>used.has(id))){clauses.push(clause);continue;}
    first.expression={type:'ALL_OF',atom_id:null,children:[...leaves(first.expression),...leaves(clause.expression)],source_text:first.expression.source_text||clause.expression.source_text};
    merged.set(clause.id,first.id);
   }else clauses.push({...clause});
  }
  value={...value,requirement_clauses:clauses,review_items:value.review_items.map(i=>i.source_id&&merged.has(i.source_id)?{...i,source_id:merged.get(i.source_id)!}:i)};
  const review_items=value.review_items.map(item=>reviewResolved(value,item)?{...item,resolved:true}:item);
  // Keep the existing save payload tree synchronized; review rendering uses clauses directly.
  const active=value.requirement_clauses.filter(c=>c.requiredness==='REQUIRED'||c.requiredness==='PREFERRED').map(c=>c.expression);
  const requirement_tree=active.length===0?null:active.length===1?active[0]:{type:'ALL_OF' as const,atom_id:null,children:active,source_text:null};
  return {...value,review_items,requirement_tree};
}
export function interpretation(v:Interpretation):Interpretation{return {mentions:v.mentions,requirement_atoms:v.requirement_atoms,requirement_clauses:v.requirement_clauses,requirement_tree:v.requirement_tree,review_items:v.review_items};}
const comparatorLabels={EQ:'Đúng',GTE:'Tối thiểu',GT:'Trên',LTE:'Tối đa',LT:'Dưới',BETWEEN:'Từ'};
function NumberField({label,value,min=0,onChange}:{label:string;value:number;min?:number;onChange:(n:number)=>void}){
 const [text,setText]=useState(String(value));useEffect(()=>setText(String(value)),[value]);
 return <Field label={label} type="number" min={min} step="any" required value={text} onChange={e=>{setText(e.target.value);const n=e.target.valueAsNumber;if(Number.isFinite(n)&&n>=min)onChange(n);}} onBlur={()=>setText(String(value))}/>;
}
function Quantity({value,onChange,owner}:{value:Numeric;onChange:(v:Numeric)=>void;owner?:string}){
  const prefix=owner?`${owner} · `:'';
  const unit=value.unit==='years'?'năm':value.unit==='months'?'tháng':value.unit==='score'?'điểm':value.unit||'';
  return <div className="quantity-fields"><NumberField label={`${prefix}${comparatorLabels[value.comparator]} (${unit})`} value={value.value} onChange={n=>onChange({...value,value:n})}/>{value.comparator==='BETWEEN'&&<NumberField label={`${prefix}Đến (${unit})`} min={value.value} value={value.upper_value??value.value} onChange={n=>onChange({...value,upper_value:n})}/>}</div>;
}
const logicOptions=[{value:'AMBIGUOUS',label:'Chưa xác định'},{value:'ALL_OF',label:'Cần tất cả'},{value:'ANY_OF',label:'Cần ít nhất một'},{value:'OPEN_ANY_OF',label:'Một lựa chọn hoặc tương đương'},{value:'AT_LEAST_N',label:'Cần ít nhất N lựa chọn khác nhau'}];
export function flattenConjunction(node:Expression,industries:Set<string>=new Set()):Expression{
 if(node.type==='ATOM')return node;
 const isIndustry=(n:Expression)=>atomIds(n).length>0&&atomIds(n).every(id=>industries.has(id));
 const children=node.children.map(child=>flattenConjunction(child,industries)).flatMap(child=>node.type==='ALL_OF'&&child.type==='ALL_OF'&&!(isIndustry(child)&&!isIndustry(node))?child.children:[child]);
 return {...node,children};
}
function industryIds(value:Interpretation):Set<string>{
 return new Set(value.requirement_atoms.filter(a=>a.category==='experience'&&!a.experience_constraint&&a.mention_ids.length>0&&a.mention_ids.every(id=>value.mentions.find(m=>m.id===id)?.entity_type==='INDUSTRY')).map(a=>a.id));
}
function conditionFieldIds(value:Interpretation):Set<string>{
 return new Set([...industryIds(value),...value.requirement_atoms.filter(a=>a.category==='education'&&a.mention_ids.length>0&&a.mention_ids.every(id=>value.mentions.find(m=>m.id===id)?.entity_type==='MAJOR')).map(a=>a.id)]);
}
function prune(node:Expression,removed:Set<string>):Expression|null{
 if(node.type==='ATOM')return removed.has(node.atom_id||'')?null:node;
 const children=node.children.map(c=>prune(c,removed)).filter((c):c is Expression=>!!c);
 return children.length?{...node,children}:null;
}
type Extra=Pick<Interpretation,'mentions'|'requirement_atoms'>;
function Terms({node,atoms,value,readOnly,onChange,onReviewOpen,openReviewAtomId,openReviewLabel,renderReview,root=true,sources,headerExtra}:{node:Expression;atoms:Atom[];value:Interpretation;readOnly:boolean;onChange:(node:Expression,extra?:Extra)=>void;onReviewOpen?:(atomId:string,label:string)=>void;openReviewAtomId?:string|null;openReviewLabel?:string|null;renderReview?:(atom:Atom)=>ReactNode;root?:boolean;sources:Evidence[];headerExtra?:ReactNode}){
 const [opened,setOpened]=useState<string|null>(null);const [menu,setMenu]=useState(false);const [term,setTerm]=useState('');const [addingTerm,setAddingTerm]=useState(false);const [adding,setAdding]=useState(false);const [chosen,setChosen]=useState<string[]>([]);const [operation,setOperation]=useState('ANY_OF');
 const menuRef=useRef<HTMLDivElement>(null);const menuId=useId();
 useEffect(()=>{
  const closeOther=(event:Event)=>{if((event as CustomEvent<string>).detail!==menuId)setMenu(false);};
  document.addEventListener('cvjd:condition-menu-open',closeOther);
  return()=>document.removeEventListener('cvjd:condition-menu-open',closeOther);
 },[menuId]);
 useEffect(()=>{
  if(!menu)return;
  const outside=(event:PointerEvent)=>{if(!menuRef.current?.contains(event.target as Node))setMenu(false);};
  const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){setMenu(false);menuRef.current?.querySelector<HTMLButtonElement>('.condition-plus')?.focus();}};
  document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
  return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
 },[menu]);
 const toggleMenu=()=>{if(!menu)document.dispatchEvent(new CustomEvent('cvjd:condition-menu-open',{detail:menuId}));setMenu(!menu);};
 const industries=conditionFieldIds(value);
 const ids=new Set(atomIds(node));const selected=atoms.filter(a=>ids.has(a.id));
 if(!selected.length)return null;
 const complete=[...ids].every(id=>value.requirement_atoms.some(a=>a.id===id));
 const mids=new Set(selected.flatMap(a=>a.mention_ids));const mentions=value.mentions.filter(m=>mids.has(m.id));
 const nested=node.type!=='ATOM'&&node.children.some(c=>c.type!=='ATOM');
 const kind=mentions[0]?.entity_type||'TECHNICAL_SKILL';
 const addLabel=({ROLE:'vị trí',INDUSTRY:'lĩnh vực',MAJOR:'chuyên ngành',DEGREE:'chuyên ngành',CERTIFICATION:'chứng chỉ',LANGUAGE:'ngôn ngữ'} as Record<string,string>)[kind]||'kỹ năng';
 const termKind=kind==='DEGREE'?'MAJOR':kind;
 const source=sources.find(e=>term.trim()&&e.text.toLocaleLowerCase().includes(term.trim().toLocaleLowerCase()));
 const addTerm=()=>{if(!source)return;const offset=source.text.toLocaleLowerCase().indexOf(term.trim().toLocaleLowerCase());const surface=source.text.slice(offset,offset+term.trim().length);const id=crypto.randomUUID();const mid='mention_'+id;const aid='atom_'+id;
 const known=value.mentions.find(m=>m.entity_type===termKind&&(m.surface.toLocaleLowerCase()===surface.toLocaleLowerCase()||m.canonical_name?.toLocaleLowerCase()===surface.toLocaleLowerCase()));
 const mention={id:mid,entity_type:termKind,surface,concept_id:known?.concept_id||null,canonical_name:known?.canonical_name||null,normalization_method:known?.normalization_method||'UNRESOLVED',normalization_score:known?.normalization_score||null,evidence:{...source,text:surface,start:source.start+offset,end:source.start+offset+surface.length}};
 const atom:Atom={id:aid,category:selected[0].category,mention_ids:[mid],qualifier:'NORMAL',numeric_constraint:null,experience_constraint:null,evidence:[source]};
 const leaf:Expression={type:'ATOM',atom_id:aid,children:[],source_text:null};
 const next:Expression=node.type==='ATOM'?{type:'ALL_OF',atom_id:null,children:[node,leaf],source_text:node.source_text}:{...node,children:[...node.children,leaf]};
 onChange(next,{mentions:[...value.mentions,mention],requirement_atoms:[...value.requirement_atoms,atom]});setAddingTerm(false);setTerm('');};
 const remove=(removed:Set<string>)=>{const next=prune(node,removed);onChange(next?.type==='AT_LEAST_N'&&next.children.length<(next.min_count??2)?{...next,type:'AMBIGUOUS',min_count:null,accepted_concept_ids:[]}:next||{type:'AMBIGUOUS',atom_id:null,children:[],source_text:node.source_text||'Đã bỏ điều kiện'});};
 const name=(atom:Atom)=>atom.mention_ids.map(id=>value.mentions.find(m=>m.id===id)).filter(Boolean).map(m=>m!.canonical_name||m!.surface).join(' / ')||atom.evidence.map(e=>e.text).join(' ');
 return <div className={`review-logic-group ${!root&&node.type!=='ATOM'?'condition-box':''}`}>
 {(root||node.type!=='ATOM')&&<div className={`logic-group-header ${node.type==='AT_LEAST_N'?'has-count':''}`}><Select label="Kết hợp điều kiện" value={node.type} options={node.type==='ATOM'?[{value:'ATOM',label:'Một yêu cầu'},...logicOptions.filter(x=>x.value!=='AT_LEAST_N')]:logicOptions.filter(x=>x.value!=='AT_LEAST_N'||node.children.length>=2&&selected.every(a=>a.category==='technical'))} disabled={readOnly||!complete} onChange={type=>{const base=node.type==='ATOM'?{type:type as Expression['type'],atom_id:null,children:[node],source_text:node.source_text}:{...node,type:type as Expression['type']};onChange(flattenConjunction({...base,min_count:type==='AT_LEAST_N'?Math.min(node.min_count??2,base.children.length):null,accepted_concept_ids:type==='AT_LEAST_N'?node.accepted_concept_ids||[]:[]},industries));}}/>{node.type==='AT_LEAST_N'&&<fieldset disabled={readOnly}><NumberField label="Số lựa chọn tối thiểu" min={2} value={node.min_count??2} onChange={n=>{if(Number.isInteger(n)&&n<=node.children.length)onChange({...node,min_count:n});}}/></fieldset>}{headerExtra}{!readOnly&&complete&&<div ref={menuRef} className={`condition-add ${menu?'is-open':''}`}><button className="condition-plus" type="button" aria-label="Thêm điều kiện" aria-expanded={menu} onClick={toggleMenu}><span aria-hidden="true">+</span> Thêm</button>{menu&&<div className="condition-menu"><button type="button" onClick={()=>{setAdding(true);setAddingTerm(false);setMenu(false);setChosen([]);}}>+ Kết hợp điều kiện</button><button type="button" onClick={()=>{setAddingTerm(true);setAdding(false);setMenu(false);}}>+ {addLabel}</button></div>}</div>}</div>}
 {nested?<div className="review-term-groups">{node.children.map((child,i)=>({child,i})).map(({child,i})=><Terms key={i} node={child} atoms={atoms} value={value} readOnly={readOnly} root={false} sources={sources} onReviewOpen={onReviewOpen} openReviewAtomId={openReviewAtomId} openReviewLabel={openReviewLabel} renderReview={renderReview} onChange={(next,extra)=>{const children=node.children.flatMap((c,j)=>i===j?(atomIds(next).length?[next]:[]):[c]);onChange(children.length?flattenConjunction({...node,children},industries):{type:'AMBIGUOUS',atom_id:null,children:[],source_text:node.source_text||'Đã bỏ điều kiện'},extra);}}/>)}</div>:<div className="review-typed-terms">{[...new Set(mentions.map(m=>m.entity_type))].map(kind=>{
 const labels=[...new Set(mentions.filter(m=>m.entity_type===kind).map(m=>m.canonical_name||m.surface))].sort((a,b)=>a.length-b.length);
 
 const heading:Record<string,string>={DEGREE:'Trình độ',MAJOR:'Chuyên ngành',ROLE:'Vị trí liên quan',INDUSTRY:'Lĩnh vực'};
 return <div key={kind}>{heading[kind]&&<strong className="term-label">{heading[kind]}</strong>}<div className="chip-row">{labels.map(label=>{const termMentions=mentions.filter(m=>(m.canonical_name||m.surface)===label);const reviewAtom=selected.find(a=>a.mention_ids.some(id=>termMentions.some(m=>m.id===id&&(a.selected_concept_id||!m.concept_id||m.normalization_method==='SEMANTIC'||a.resolution_status==='RECRUITER_CONFIRMED_CUSTOM'))));const needsReview=!!reviewAtom&&termMentions.some(m=>!m.concept_id)&&!reviewAtom.selected_concept_id&&reviewAtom.resolution_status!=='RECRUITER_CONFIRMED_CUSTOM';return <Fragment key={label}><span className={`chip editable-chip ${needsReview?'needs-review':''}`} key={label}><button type="button" className="term-source-toggle" aria-expanded={reviewAtom?openReviewAtomId===reviewAtom.id&&openReviewLabel===label:opened===label} onClick={()=>{if(!readOnly&&reviewAtom&&onReviewOpen){onReviewOpen(reviewAtom.id,label);setOpened(null);}else setOpened(opened===label?null:label);}}>{label}</button>{!readOnly&&<button type="button" className="term-remove" aria-label={`Xóa ${label}`} onClick={()=>remove(new Set(selected.filter(a=>a.mention_ids.some(id=>mentions.some(m=>m.id===id&&(m.canonical_name||m.surface)===label))).map(a=>a.id)))}>×</button>}</span>{reviewAtom&&openReviewAtomId===reviewAtom.id&&openReviewLabel===label&&renderReview&&<div className="term-inline-review">{renderReview(reviewAtom)}</div>}{opened===label&&<div className="term-source"><EvidenceList items={selected.filter(a=>a.mention_ids.some(id=>mentions.some(m=>m.id===id&&(m.canonical_name||m.surface)===label))).flatMap(a=>a.evidence.map(e=>sources.find(s=>s.document_id===e.document_id&&s.start<=e.start&&s.end>=e.end)||e))}/></div>}</Fragment>;})}</div></div>;
 })}</div>}
 {!readOnly&&complete&&(root||node.type!=='ATOM'&&node.children.length>1)&&<>{addingTerm&&<div className="condition-box"><Field label={`Thêm ${addLabel} từ câu JD`} value={term} onChange={e=>setTerm(e.target.value)}/><p className="muted">Nhập cụm từ có trong câu gốc để giữ nguồn đối chiếu.</p><div className="actions"><button type="button" disabled={!source} onClick={addTerm}>Thêm {addLabel}</button><button type="button" onClick={()=>setAddingTerm(false)}>Đóng</button></div></div>}{adding&&<div className="condition-box"><Select label="Kết hợp điều kiện mới" value={operation} options={logicOptions.filter(x=>x.value!=='AMBIGUOUS'&&x.value!=='AT_LEAST_N')} onChange={setOperation}/><p className="muted">Chọn các khái niệm để chuyển vào nhóm này.</p><div className="chip-row">{selected.map(a=><button type="button" className="chip" aria-pressed={chosen.includes(a.id)} key={a.id} onClick={()=>setChosen(chosen.includes(a.id)?chosen.filter(id=>id!==a.id):[...chosen,a.id])}>{name(a)}</button>)}</div><div className="actions"><button type="button" disabled={!chosen.length} onClick={()=>{const group:Expression={type:operation as Expression['type'],atom_id:null,children:chosen.map(id=>({type:'ATOM',atom_id:id,children:[],source_text:null})),source_text:node.source_text};const rest=prune(node,new Set(chosen));onChange(flattenConjunction(rest?{type:'ALL_OF',atom_id:null,children:[rest,group],source_text:node.source_text}:group,industries));setAdding(false);setChosen([]);}}>Thêm nhóm</button><button type="button" onClick={()=>setAdding(false)}>Đóng</button></div></div>}</>}
 </div>;
}

function RequirementClauseView({clause,atoms,value,readOnly,onChange,onAtomChange,taxonomyVersion}:{clause:Clause;atoms:Atom[];value:Interpretation;readOnly:boolean;onChange:(changes:Partial<Clause>,extra?:Extra)=>void;onAtomChange:(atom:Atom)=>void;taxonomyVersion?:string}){
 const [openReview,setOpenReview]=useState<{atomId:string;label:string}|null>(null);
 const displayClause={...clause,expression:groupExperienceFields(clause.expression,value)};
 return <section className="compact-requirement-row requirement-clause-card" data-clause-id={clause.id}>
  {!atoms.length&&<><p>Chưa nhận diện được tiêu chí riêng trong câu này.</p><EvidenceList items={clause.evidence}/>{!readOnly&&<button type="button" onClick={()=>onChange({requiredness:'INFORMATIONAL'})}>Không phải yêu cầu riêng</button>}</>}

  {new Set(atoms.map(a=>a.category)).size>1&&<p className="muted">Điều kiện kết hợp {Array.from(new Set(atoms.map(a=>a.category))).map(c=>categoryLabels[c]).join(' / ')}. Giữ nguyên toàn bộ điều kiện khi rà soát.</p>}
  <Terms node={displayClause.expression} onReviewOpen={(atomId,label)=>setOpenReview(openReview?.atomId===atomId&&openReview.label===label?null:{atomId,label})} openReviewAtomId={openReview?.atomId} openReviewLabel={openReview?.label} renderReview={atom=><CustomRequirementReview key={'custom-'+atom.id} atom={atom} value={value} sources={clause.evidence} taxonomyVersion={taxonomyVersion} readOnly={readOnly} onClose={()=>setOpenReview(null)} onChange={(next,mention)=>onChange({}, {requirement_atoms:value.requirement_atoms.map(a=>a.id===next.id?next:a),mentions:mention?value.mentions.map(m=>m.id===mention.id?mention:m):value.mentions})}/>} atoms={atoms} value={value} sources={clause.evidence} readOnly={readOnly} headerExtra={!readOnly?<div className="clause-controls"><Select label="Mức yêu cầu" value={clause.requiredness} options={[{value:'REQUIRED',label:'Bắt buộc'},{value:'PREFERRED',label:'Ưu tiên'}]} onChange={requiredness=>onChange({requiredness:requiredness as Clause['requiredness']})}/></div>:undefined} onChange={(expression,extra)=>onChange({expression,...(!atomIds(expression).length?{requiredness:'INFORMATIONAL' as const}:{})},extra)}/>

  <fieldset disabled={readOnly}>{atoms.filter(a=>a.experience_constraint||a.numeric_constraint||a.skill_duration).map((atom,_,quantified)=>{const duration=atom.experience_constraint?.duration;const ownerMention=value.mentions.find(m=>m.id===(atom.experience_constraint?.role_mention_id||atom.experience_constraint?.industry_mention_id));const owner=duration&&quantified.length>1?ownerMention?.canonical_name||ownerMention?.surface:undefined;return <div key={atom.id}>{atom.skill_duration&&<p>Thời lượng sử dụng kỹ năng: {value.mentions.filter(m=>atom.mention_ids.includes(m.id)).map(m=>m.canonical_name||m.surface).join(', ')}</p>}<Quantity owner={owner} value={atom.skill_duration||duration||atom.numeric_constraint!} onChange={next=>onAtomChange(atom.skill_duration?{...atom,skill_duration:next}:duration?{...atom,experience_constraint:{...atom.experience_constraint!,duration:next}}:{...atom,numeric_constraint:next})}/></div>;})}</fieldset>
 </section>;
}
export function RequirementReview({value,onChange,readOnly,taxonomyVersion}:{value:Interpretation;onChange:(v:Interpretation)=>void;readOnly:boolean;taxonomyVersion?:string}){
 const active=value.requirement_clauses.filter(c=>c.requiredness==='REQUIRED'||c.requiredness==='PREFERRED');
 const updateAtom=(atom:Atom)=>onChange(prepareInterpretation({...value,requirement_atoms:value.requirement_atoms.map(a=>a.id===atom.id?atom:a)}));
 function updateClause(clause:Clause,changes:Partial<Clause>,extra?:Extra){
  onChange(prepareInterpretation({...value,...extra,requirement_clauses:value.requirement_clauses.map(c=>c.id===clause.id?{...c,...changes}:c)}));
 }
 return <div className="compact-requirements"><ExtractionAssistance value={value} readOnly={readOnly} onChange={next=>onChange(prepareInterpretation(next))}/>{!readOnly&&value.review_items.filter(i=>!i.resolved&&/^(COMPARATOR_INFERRED|NO_REQUIREMENT_SECTION_DETECTED):/.test(i.message)).map(i=><p className="muted" role="status" key={i.id}>{i.message.startsWith('COMPARATOR_INFERRED:')?'Khoảng kinh nghiệm không ghi rõ được hiểu là mức tối thiểu. Bạn có thể sửa điều kiện số.':'Chưa nhận diện được phần yêu cầu. Hãy kiểm tra tiêu đề mục và nội dung JD.'}</p>)}{active.length===0&&<Empty>Chưa có tiêu chí được nhận diện.</Empty>}{['technical','soft_skill','experience','education','language','certification'].map(category=>{
  const clauses=active.filter(c=>{const atoms=clauseAtoms(c,value.requirement_atoms);return atoms.some(a=>a.category===category)||(category==='technical'&&!atoms.length);});
  if(!clauses.length)return null;
  return <Card key={category} title={categoryLabels[category]} meta={`${clauses.length} nhóm điều kiện`}>{(['REQUIRED','PREFERRED'] as const).map(level=>{
   const group=clauses.filter(c=>c.requiredness===level);if(!group.length)return null;
   return <section className="requirement-level-group" data-requiredness={level} key={level}>
    <div className="requirement-card-head"><span className="badge" data-status={level}>{level==='REQUIRED'?'Bắt buộc':'Ưu tiên'}</span></div>
    {group.map(clause=><RequirementClauseView key={clause.id} clause={clause} atoms={clauseAtoms(clause,value.requirement_atoms)} value={value} readOnly={readOnly} taxonomyVersion={taxonomyVersion} onChange={(changes,extra)=>updateClause(clause,changes,extra)} onAtomChange={updateAtom}/>)}
   </section>;
  })}</Card>;
 })}</div>;
}
