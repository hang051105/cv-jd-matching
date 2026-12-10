// Builds the interview questions shown on a candidate result from the stored
// matching explanation: backend requirement questions plus unmet JD requirements.
export type QuestionKind='MISSING'|'RELATED'|'UNCERTAIN'|'STATED_NOT_USED'|'LEARNING';
export interface QuestionItem {kind:QuestionKind;category:string;name:string;required:boolean}

export const OPENING_QUESTION='Hãy mô tả một dự án tiêu biểu: bài toán, phần bạn trực tiếp thực hiện và kết quả đạt được.';
const KIND_ORDER:QuestionKind[]=['MISSING','RELATED','UNCERTAIN','STATED_NOT_USED','LEARNING'];
const MAX_NAMES=4;
const LONG_NAME=60;

// Comma lists only: JD items may be alternatives, so joining them with "và" could misstate the requirement.
// When a label already contains a comma, separate items with semicolons so their boundaries stay clear.
const list=(names:string[])=>names.join(names.some(n=>n.includes(','))?'; ':', ');
const OTHER_LABELS:Record<string,string>={education:'học vấn',language:'ngoại ngữ',certification:'chứng chỉ'};
// Soft-skill labels read as ordinary words mid-sentence ("Làm việc nhóm" → "làm việc nhóm"); acronyms are kept.
const lowerFirst=(name:string)=>/^\p{Lu}\p{Ll}/u.test(name)?name.charAt(0).toLocaleLowerCase('vi')+name.slice(1):name;

function template(kind:QuestionKind,category:string,names:string[]):string{
  const x=list(names);
  if(category==='soft_skill')return `Hãy kể một tình huống cụ thể cho thấy bạn có ${list(names.map(lowerFirst))}: bối cảnh, bạn đã làm gì và kết quả ra sao.`;
  if(kind==='LEARNING')return `Bạn đang học ${x} qua hoạt động nào và đã thực hành được những gì?`;
  if(kind==='UNCERTAIN')return `Bạn có thể làm rõ kinh nghiệm hoặc minh chứng liên quan đến ${x} không?`;
  if(kind==='STATED_NOT_USED')return `Bạn có thể mô tả tình huống thực tế đã sử dụng ${x}, kèm phần việc bạn trực tiếp thực hiện không?`;
  if(category==='experience')return `Hãy mô tả kinh nghiệm làm việc liên quan đến ${x} mà CV chưa thể hiện rõ.`;
  if(category==='technical')return kind==='MISSING'
    ?`Vị trí này cần ${x}. Bạn đã làm việc với các nội dung này chưa? Nếu có, hãy mô tả lần gần nhất; nếu chưa, bạn sẽ tiếp cận thế nào?`
    :`CV chưa nêu rõ ${x}. Bạn đã trực tiếp làm việc với các nội dung này chưa, trong dự án nào và ở mức độ nào?`;
  const area=OTHER_LABELS[category];
  return `Vị trí này có yêu cầu${area?' về '+area:''}: ${x}. Bạn có thể bổ sung thông tin hoặc minh chứng liên quan không?`;
}

/** Opening question first, then required before preferred requirements, ordered by
 *  MISSING → RELATED → UNCERTAIN → STATED_NOT_USED → LEARNING. Each requirement
 *  appears once; one question covers at most four requirements of the same kind;
 *  soft skills get at most one question. */
export function buildInterviewQuestions(items:QuestionItem[],fallback:string[]=[],limit=5):string[]{
  const rank=(i:QuestionItem)=>(i.required?0:KIND_ORDER.length)+KIND_ORDER.indexOf(i.kind);
  const seen=new Set<string>();
  const groups=new Map<string,{kind:QuestionKind;category:string;names:string[];rank:number}>();
  const singles:{text:string;rank:number}[]=[];
  for(const item of [...items].sort((a,b)=>rank(a)-rank(b))){
    const name=item.name.trim();const key=name.toLocaleLowerCase('vi');
    if(!name||seen.has(key))continue;seen.add(key);
    if(name.length>LONG_NAME){singles.push({text:`JD yêu cầu: “${name}”. Bạn có thể chia sẻ kinh nghiệm hoặc minh chứng liên quan không?`,rank:rank(item)});continue;}
    // Soft skills share one wording and get a single question, so they never crowd out technical requirements.
    const soft=item.category==='soft_skill';
    const kind=soft?'MISSING':item.kind;
    const groupKey=soft?'soft':`${rank(item)<KIND_ORDER.length?'R':'P'}|${kind}|${item.category}`;
    const group=groups.get(groupKey)||{kind,category:item.category,names:[],rank:rank(item)};
    group.names.push(name);groups.set(groupKey,group);
  }
  const questions=[...[...groups.values()].flatMap(g=>{
    const out:{text:string;rank:number}[]=[];
    for(let i=0;i<(g.category==='soft_skill'?Math.min(g.names.length,MAX_NAMES):g.names.length);i+=MAX_NAMES)out.push({text:template(g.kind,g.category,g.names.slice(i,i+MAX_NAMES)),rank:g.rank+i/1000});
    return out;
  }),...singles].sort((a,b)=>a.rank-b.rank).map(q=>q.text);
  const body=questions.length?questions:fallback.filter(q=>q!==OPENING_QUESTION);
  return [OPENING_QUESTION,...body].slice(0,limit);
}
