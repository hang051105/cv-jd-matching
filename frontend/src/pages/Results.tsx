import {workflowStatus} from '../lib/workflowStatus';
import {certificateStatus} from '../lib/certificateStatus';
import {labelVi} from '../labels';
import {useEffect,useRef,useState,type ReactNode,type CSSProperties} from 'react';
import {Link,useParams} from 'react-router-dom';
import {api} from '../api/services';
import {ApiError} from '../api/client';
import type {Profile,RequirementScore,Matching,CVExtraction,Evidence,JobVersion,RankingIssueRow} from '../api/types';
import {useLoad,useAction} from '../hooks';
import {Header,Card,Loading,ErrorAlert,Empty,Notice,Table,Select,score,percent,date,categoryLabels,Badge} from '../components/ui';
import {EvidenceList} from '../components/RequirementReview';
import {GapSummary} from '../components/GapSummary';
import {buildInterviewQuestions,type QuestionItem,type QuestionKind} from '../lib/interviewQuestions';
import {TaxonomyUpdate} from '../components/TaxonomyUpdate';

export function Ranking(){
  const {jobId=''}=useParams();
  const query=useLoad(()=>api.ranking(jobId),jobId,data=>data.status==='UPDATING'||[...data.unranked,...data.latest_issues].some(row=>['SUBMITTED','PROCESSING'].includes(row.state)));
  const job=useLoad(()=>api.job(jobId),jobId); const action=useAction();
  const data=query.data;
  const issueRows=(rows:RankingIssueRow[],latest=false)=><Table headers={['Ứng viên','Lần nộp gần nhất','Vấn đề','Xử lý']}>{rows.map(row=><tr key={row.application_id}><td><Link to={`/jobs/${jobId}/applications/${row.application_id}`}>{row.candidate_name}</Link>{latest&&<small className="block muted">Đang xếp hạng theo kết quả hợp lệ lần nộp {row.current_version??'trước'}; lần nộp mới chưa thay thế kết quả này.</small>}</td><td>{row.latest_version!=null?`Lần nộp ${row.latest_version} · `:''}{labelVi(row.state)}</td><td>{row.issue?.message||(typeof row.result_issue==='object'?row.result_issue?.message:null)||(['SUBMITTED','PROCESSING'].includes(row.state)?'Đang xử lý hồ sơ.':'Chưa có kết quả hợp lệ trong ngữ cảnh xếp hạng hiện tại.')}{row.issue&&<small className="block muted">{row.issue.stage} · {row.issue.code}</small>}</td><td>{row.action==='RETRY'&&row.latest_submission_id&&['SUBMITTED','FAILED'].includes(row.latest_submission_status!)?<button disabled={action.busy} onClick={()=>void action.run(()=>api.retryCV(row.latest_submission_id!,row.latest_submission_status!).catch(error=>{if(error instanceof ApiError&&error.code==='STATE_CONFLICT')query.reload();throw error;}),query.reload)}>Chạy lại xử lý CV</button>:row.action==='RESUBMIT'?<Link to={`/jobs/${jobId}/applications/${row.application_id}`}>Cấp mã nộp lại CV</Link>:row.action==='RECOVERY_REQUIRED'?<span>Cần quản trị viên kiểm tra</span>:<span>Chờ cập nhật</span>}</td></tr>)}</Table>;
  return <>
    <Header title="Xếp hạng ứng viên" description="So sánh độ phù hợp và theo dõi tiến trình tuyển dụng." actions={<button onClick={()=>{query.reload();job.reload();}}>Tải lại</button>}/>
    {job.data?.workflow_error&&query.error&&<Notice>{workflowStatus(job.data.workflow_error.code)}</Notice>}
    <TaxonomyUpdate jobId={jobId} onUpdated={query.reload}/><ErrorAlert error={action.error}/>
    {data&&<>
      {data.status==='PARTIAL'&&<Notice>Xếp hạng tạm thời từ các kết quả hiện hành hợp lệ trong cùng ngữ cảnh. Các hồ sơ chưa đủ điều kiện được liệt kê bên dưới.</Notice>}
      {data.status==='UNAVAILABLE'&&<Notice>{data.message||'Chưa có kết quả hợp lệ để xếp hạng trong ngữ cảnh hiện tại.'}</Notice>}
      {data.status==='UPDATING'&&<Notice>{data.message||'Đang cập nhật ngữ cảnh xếp hạng. Kết quả sẽ tự làm mới.'}</Notice>}
      <p role="status">Tổng hồ sơ: {data.counts.total} · Đã xếp hạng: {data.counts.ranked} · Chưa xếp hạng: {data.counts.unranked} · Có vấn đề ở lần nộp mới: {data.counts.ranked_with_latest_issue}</p>
    </>}
    <Card>{query.loading?<Loading/>:query.error?<ErrorAlert error={query.error}/>:!data?.ranked.length?<Empty>Chưa có ứng viên trong bảng xếp hạng hiện tại.</Empty>:<Table headers={['Hạng','Ứng viên / Hồ sơ','Điểm phù hợp','Ngày nộp','Trạng thái']}>{data.ranked.map(row=><tr key={row.application_id}><td className="rank">{row.rank}</td><td><Link to={`/jobs/${jobId}/applications/${row.application_id}`}>{row.candidate_name}</Link><small className="muted ranking-meta">{row.email}</small><small className="muted ranking-meta">{row.receipt_code}</small>{row.current_version!=null&&<small className="muted ranking-meta">Kết quả lần nộp {row.current_version}</small>}{(row.latest_issue||row.latest_version!=null&&row.current_version!=null&&row.latest_version>row.current_version)&&<small className="muted ranking-meta">Lần nộp mới {row.latest_version??''}: {labelVi(row.latest_state||'PROCESSING')}. Vẫn dùng kết quả hợp lệ trước đó.</small>}</td><td className="numeric">{score(row.final_score)} / 100{row.evidence_lower_bound?<small className="muted ranking-meta">Điểm tối thiểu theo thông tin trong CV</small>:row.partial_scoring&&<small className="muted ranking-meta">Kết quả lịch sử chấm một phần</small>}</td><td>{date(row.submitted_at)}</td><td><select aria-label={`Trạng thái của ${row.candidate_name}`} value={row.recruitment_status||"NEW"} disabled={action.busy} onChange={e=>void action.run(()=>api.recruitmentStatus(row.application_id,e.target.value as "VIEWED"|"INTERVIEW"|"REJECTED"),query.reload)}>{(!row.recruitment_status||row.recruitment_status==="NEW")&&<option value="NEW" disabled>Mới</option>}{["VIEWED","INTERVIEW","REJECTED"].map(v=><option key={v} value={v}>{labelVi(v)}</option>)}</select></td></tr>)}</Table>}</Card>
    {!!data?.unranked.length&&<Card title="Chưa xếp hạng">{issueRows(data.unranked)}</Card>}
    {!!data?.latest_issues.length&&<Card title="Lần nộp mới có vấn đề · vẫn giữ kết quả hiện hành">{issueRows(data.latest_issues,true)}</Card>}
  </>;
}

function ProfileCard({title,profile}:{title:string;profile:Profile}){
  return <Card title={title}><h3>{profile.full_name}</h3><dl className="facts"><dt>Email</dt><dd>{profile.email}</dd><dt>Điện thoại</dt><dd>{profile.phone}</dd><dt>Địa chỉ</dt><dd>{profile.address}</dd></dl></Card>;
}

function TextItems({title,items,unresolved=false}:{title:string;items:string[];unresolved?:boolean}){
  return <Card title={title}>{items.length?<ul className="text-list">{items.map((text,i)=><li key={i}>{text}</li>)}</ul>:<Empty>{unresolved?'Nội dung này chưa được cung cấp theo chính sách giải thích hiện tại.':'Chưa có nội dung được trả về.'}</Empty>}</Card>;
}

export function flattenScores(nodes:RequirementScore[]):RequirementScore[]{
  return nodes.flatMap(n=>[n,...flattenScores(n.children||[])]);
}

function sourceEvidence(items:Evidence[]):Evidence[]{
  const unique=items.filter((e,i)=>/[\p{L}\p{N}]/u.test(e.text)&&items.findIndex(x=>x.document_id===e.document_id&&x.start===e.start&&x.end===e.end)===i);
  return unique.filter(e=>!unique.some(x=>x!==e&&x.document_id===e.document_id&&x.start<=e.start&&x.end>=e.end));
}

// The extractor keeps one line-local fact per language mention (provenance and
// matching depend on it). Display one entry per language and assertion, with
// every proficiency/certificate detail and all source lines as evidence.
export function languageItems(cv:CVExtraction){
  const mention=(id?:string|null)=>cv.mentions.find(m=>m.id===id);
  const groups=new Map<string,{id:string;title:string;details:string[];evidence:Evidence[]}>();
  for(const f of cv.languages){
    const m=mention(f.language_mention_id);
    const key=[m?.concept_id||(m?.canonical_name||m?.surface||f.id).toLocaleLowerCase(),f.assertion||''].join('|');
    const group=groups.get(key)||{id:f.id,title:m?.surface||'Ngoại ngữ',details:[],evidence:[]};
    const certificate=mention(f.certificate_mention_id);
    for(const detail of [f.proficiency_text,certificate&&[certificate.surface,f.score].filter(v=>v!==null&&v!==undefined).join(' ')])
      if(detail&&!group.details.some(d=>d.toLocaleLowerCase()===detail.toLocaleLowerCase()))group.details.push(detail);
    group.evidence.push(...f.evidence);
    groups.set(key,group);
  }
  return [...groups.values()].map(g=>({id:g.id,title:g.title,detail:g.details.join(' · '),evidence:g.evidence}));
}

// Same line-local provenance for certificates: one entry per certificate,
// score and status; different scores or statuses stay separate.
export function certificateItems(cv:CVExtraction){
  const mention=(id?:string|null)=>cv.mentions.find(m=>m.id===id);
  const groups=new Map<string,{id:string;title:string;detail:string;evidence:Evidence[]}>();
  for(const f of cv.certifications){
    const m=mention(f.certification_mention_id);
    const detail=[f.score??null,certificateStatus(f,m)].filter(v=>v!==null&&v!=='').join(' · ');
    const key=[m?.concept_id||(m?.canonical_name||m?.surface||f.id).toLocaleLowerCase(),f.score??'',f.status||'',detail].join('|');
    const group=groups.get(key)||{id:f.id,title:m?.surface||'Chứng chỉ',detail,evidence:[]};
    group.evidence.push(...f.evidence);
    groups.set(key,group);
  }
  return [...groups.values()];
}

function CVFacts({cv}:{cv:CVExtraction}){
  const mention=(id?:string|null)=>cv.mentions.find(m=>m.id===id);
  const groups=[
    {title:'Kinh nghiệm trong CV',items:cv.employments.map(f=>({id:f.id,title:[f.position_raw,f.company].filter(Boolean).join(' · ')||'Công việc',detail:[f.start_date?.raw,f.end_date?.raw].filter(Boolean).join(' → ')+(f.employment_type==='INTERNSHIP'?' · Thực tập':''),evidence:f.evidence}))},
    {title:'Học vấn trong CV',items:cv.educations.map(f=>({id:f.id,title:mention(f.degree_mention_id)?.surface||'Học vấn',detail:[f.school,...new Set(cv.mentions.filter(m=>m.entity_type==='MAJOR'&&f.evidence.some(e=>e.start<=m.evidence.start&&e.end>=m.evidence.end)).map(m=>m.surface))].filter(Boolean).join(' · '),evidence:f.evidence}))},
    {title:'Chứng chỉ / khóa học trong CV',items:certificateItems(cv)},
    {title:'Ngoại ngữ trong CV',items:languageItems(cv)}
  ];
  return <div className="cv-facts-grid">{groups.filter(g=>g.items.length).map(g=><section className="cv-fact-group" key={g.title}><h3>{g.title.replace(" trong CV", "")}</h3>{g.items.map(f=><details className="cv-fact" key={f.id}><summary><strong>{f.title}</strong>{f.detail&&<small>{f.detail}</small>}</summary><EvidenceList items={sourceEvidence(f.evidence)} employments={cv.employments}/></details>)}</section>)}</div>;
}

// Historical extraction snapshots can contain metric accuracy as a soft skill.
export function visibleSkill(m:CVExtraction['mentions'][number],cv?:CVExtraction):boolean{
 if(m.entity_type!=='SOFT_SKILL'||! /^(chính xác|accuracy|precision)$/iu.test(m.surface.trim()))return true;
 const context=[...(cv?.employments||[]),...(cv?.educations||[])].flatMap(f=>f.evidence).filter(e=>e.document_id===m.evidence.document_id&&e.start<=m.evidence.start&&e.end>=m.evidence.end);
 const text=[m.evidence,...context].map(e=>e.text).join(' ');
 return !/(?:độ\s+chính xác|(?:accuracy|precision)\s*(?:of|:|=|\d)|(?:model|prediction|classification|diagnostic)\s+(?:accuracy|precision))/iu.test(text);
}

export function CVSkills({cv}:{cv:CVExtraction}){
  return <Card title="Ứng viên có">{[['TECHNICAL_SKILL','Kỹ năng'],['SOFT_SKILL','Kỹ năng mềm']].map(([kind,title])=>{
    const mentions=cv.mentions.filter(m=>m.entity_type===kind&&visibleSkill(m,cv)&&!['ASPIRATIONAL','NEGATED'].includes(m.assertion||''));
    const names=[...new Set(mentions.map(m=>m.canonical_name||m.surface))];
    return names.length?<div className="cv-skill-group" key={kind}><strong>{title}</strong><div className="skill-chip-list">{names.map(name=>{
      const found=mentions.filter(m=>(m.canonical_name||m.surface)===name);
      const facts=[...cv.employments,...cv.educations];
      const evidence=sourceEvidence(found.flatMap(m=>{
        const lines=facts.flatMap(f=>f.evidence).filter(e=>e.start<=m.evidence.start&&e.end>=m.evidence.end);
        return lines.length?lines:[m.evidence];
      }));
      return <details className="skill-chip" key={name}><summary>{name}</summary><EvidenceList items={evidence} employments={cv?.employments}/></details>;
    })}</div></div>:null;
  })}<CVFacts cv={cv}/></Card>;
}

// Resolve labels only from the immutable JD version referenced by this result.
export async function loadResultJD(jobId:string,matching:Matching|null|undefined):Promise<JobVersion|null>{
  if(!matching?.job_version_id||!Object.values(matching.matching_snapshot?.audit||{}).some(a=>a.atom?.mention_ids.length&&!a.required_concept_label))return null;
  for(let offset=0;;offset+=50){
    const versions=await api.versions(jobId,offset);
    const pinned=versions.find(v=>v.id===matching.job_version_id);
    if(pinned){const jd=await api.version(jobId,pinned.version_number);return jd.id===matching.job_version_id?jd:null;}
    if(versions.length<50)return null;
  }
}
export function resultConceptLabel(m:Matching,path:string,jd?:JobVersion|null):string|undefined{
  const audit=m.matching_snapshot?.audit?.[path];
  if(audit?.required_concept_label)return audit.required_concept_label;
  if(!jd||jd.id!==m.job_version_id)return undefined;
  const names=(audit?.atom?.mention_ids||[]).map(id=>jd.mentions.find(mention=>mention.id===id)).map(mention=>mention?.canonical_name||mention?.surface).filter((name):name is string=>!!name);
  return [...new Set(names)].join(' · ')||undefined;
}
export function MatchingView({matching:m,cv,jd}:{matching:Matching;cv?:CVExtraction|null;jd?:JobVersion|null}){
  const [activeCategory,setActiveCategory]=useState<string|null>(null);
  const explanation=m.explanation_snapshot;
  const scoring=m.scoring_snapshot;
  const scores=flattenScores(scoring?.requirement_scores||[]);
  const paths=[...new Set([...scores.map(s=>s.path),...(explanation?.requirement_explanations||[]).map(e=>e.path)])];
  const clauseFor=(path:string)=>m.matching_snapshot?.requirement_clauses?.find(c=>c.id===path.split('/')[0].replace(/^clause:/,''));
  const label=(path:string)=>{
    const audit=m.matching_snapshot?.audit?.[path];
    const duration=audit?.atom?.skill_duration||audit?.atom?.experience_constraint?.duration;
    if(duration){
      const role=audit?.atom?.evidence.map(e=>e.text).join(' ').match(/(?:vai trò|vị trí)\s+(.+?)(?:\.\s*$|$)/i)?.[1];
      return `${duration.value} ${duration.unit==='years'?'năm':duration.unit==='months'?'tháng':'ngày'}${role?' · '+role:''}`;
    }
    return resultConceptLabel(m,path,jd)||audit?.atom?.evidence.map(e=>e.text).join(' ')||clauseFor(path)?.evidence.map(e=>e.text).join(' ')||'Yêu cầu chưa có câu nguồn';
  };
  const reason=(s:RequirementScore|undefined,path:string)=>{
    const root=scores.find(x=>x.path===path.split('/')[0]);
    const excluded=root?.inputs?.excluded_from_total;
    const diagnostics=[...(s?.diagnostics||[]),...(root?.diagnostics||[])];
    if(diagnostics.includes('UNSUPPORTED_SCORING_CONSTRAINT'))return 'Yêu cầu có ràng buộc chưa được bộ chấm hiện tại hỗ trợ. Ràng buộc nguồn được giữ lại để kiểm tra.';
    if(diagnostics.includes('EXPERIENCE_SCOPE_CHOICE_INVALID'))return 'JD đang đặt số năm và vị trí/lĩnh vực thành các lựa chọn thay thế nhau. Cần sửa phạm vi kinh nghiệm trong phiên bản JD mới trước khi chấm.';
    if(excluded==='NON_REQUIREMENT')return 'Nội dung mô tả công việc hoặc thông tin tham khảo, không tính vào điểm tuyển dụng.';
    if(diagnostics.includes('AMBIGUOUS_EXPRESSION_NOT_SCORABLE'))return 'JD chưa xác định rõ cách kết hợp các điều kiện. Cần làm rõ yêu cầu trước khi chấm.';
    if(diagnostics.includes('MIXED_OR_UNKNOWN_EXPRESSION_CATEGORY'))return 'Yêu cầu gộp nhiều nhóm tiêu chí, chưa có điểm tổng hợp cho nhóm này.';
    if(diagnostics.includes('CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1'))return 'Áp dụng mốc giả định 3 tháng theo chính sách vì CV có chứng cứ phù hợp nhưng thiếu thời gian. Đây không phải thời lượng đã xác minh từ ngày làm việc.';
    if(diagnostics.includes('DURATION_NOT_VERIFIED'))return 'Chưa xác minh được thời gian sử dụng kỹ năng từ công việc có ngày. Cần hỏi ứng viên về thời gian và dự án đã sử dụng.';
    if(diagnostics.includes('SKILL_DURATION_REQUIRES_EXACT_ALIAS'))return 'Kỹ năng liên quan chưa chứng minh thời gian sử dụng đúng kỹ năng được yêu cầu.';
    if(diagnostics.includes('SKILL_EVIDENCE_UNRESOLVED'))return 'Có thể có nội dung liên quan trong CV nhưng chưa xác định được mức đáp ứng kỹ năng.';
    if(diagnostics.includes('TEMPORAL_METADATA_MISSING')||diagnostics.includes('UNKNOWN_EXPERIENCE_SCORING_UNDEFINED'))return 'Chưa đủ căn cứ xác định thời gian kinh nghiệm phù hợp với yêu cầu.';
    if(excluded)return 'Một hoặc nhiều điều kiện chưa đủ căn cứ chấm. Xem chính sách và chẩn đoán của bản kết quả đã lưu.';
    if(s?.score==null)return 'Chưa đủ căn cứ chấm yêu cầu này.';
    return '';
  };
  const categories=(path:string):string[]=>{
    const unit=scores.find(s=>s.path===path);
    if(unit?.inputs?.qualification_choice_policy==='DEGREE_OR_DURATION_MAX_EXPERIENCE_V1')return ['experience'];
    const winning=scores.find(s=>s.path===path)?.inputs?.winning_category;
    if(typeof winning==='string')return [winning];
    return [...new Set(scores.filter(s=>s.path===path||s.path.startsWith(path+'/')).map(s=>m.matching_snapshot?.audit?.[s.path]?.atom?.category).filter((value):value is NonNullable<typeof value>=>!!value))];
  };
  const category=(path:string):string=>m.matching_snapshot?.audit?.[path]?.atom?.category||scores.filter(s=>s.path.startsWith(path+'/')).map(s=>m.matching_snapshot?.audit?.[s.path]?.atom?.category).find(Boolean)||'other';
  const gapDetail=(path:string)=>{
    const inputs=scores.find(s=>s.path===path)?.inputs;
    const partial=inputs?.matching_status==='PARTIAL';
    const unscored=scores.find(s=>s.path===path)?.score==null;
    return unscored?'chưa chấm được':partial?(inputs?.authority==='GROUP'||inputs?.authority==='SEMANTIC'?'chỉ có kỹ năng liên quan':inputs?.assertion==='LEARNING'?'đang học':'đáp ứng một phần'):'thiếu';
  };
  const actualTexts=(key:'strengths'|'gaps'|'interview_questions')=>{
    if(key==='strengths'&&cv){
      return [['TECHNICAL_SKILL','Kỹ năng'],['SOFT_SKILL','Kỹ năng mềm']].flatMap(([kind,title])=>{
        const names=[...new Set(cv.mentions.filter(m=>m.entity_type===kind&&visibleSkill(m,cv)&&['USED','STATED'].includes(m.assertion||'')).map(m=>m.canonical_name||m.surface))];
        return names.length?[`${title}: ${names.join(', ')}`]:[];
      });
    }
    if(key==='interview_questions'){
      const names=cv?[...new Set(cv.mentions.filter(x=>x.entity_type==='TECHNICAL_SKILL'&&x.concept_id&&!['NEGATED','ASPIRATIONAL'].includes(x.assertion||'')).map(x=>x.canonical_name||x.surface))].slice(0,4):[];
      const job=cv?.employments.find(x=>x.employment_type!=='INTERNSHIP');
      const generic=[...(job?[`Trong công việc ${[job.position_raw,job.company].filter(Boolean).join(' tại ')}, bạn đã giải quyết khó khăn kỹ thuật nào và đánh giá hiệu quả ra sao?`]:[]),
        ...(names.length?[`Bạn đã sử dụng ${names.join(', ')} trong dự án nào? Hãy giải thích một quyết định kỹ thuật và cách kiểm thử giải pháp.`]:[])];
      if(!explanation){const stored=[...new Set(m.interview_questions||[]),...generic];return stored.length?buildInterviewQuestions([],stored):[];}
      const item=(path:string,kind:QuestionKind):QuestionItem=>({kind,category:category(path),required:clauseFor(path)?.requiredness!=='PREFERRED',
        name:resultConceptLabel(m,path,jd)||label(path)});
      const backendKinds:Record<string,QuestionKind>={STATED_NOT_USED:'STATED_NOT_USED',LEARNING:'LEARNING',PARTIAL_ROLE:'RELATED',UNCERTAIN_EVIDENCE:'UNCERTAIN'};
      const items=[...explanation.gaps.map(g=>item(g.path,({'thiếu':'MISSING','đang học':'LEARNING','chưa chấm được':'UNCERTAIN'} as Record<string,QuestionKind>)[gapDetail(g.path)]||'RELATED')),
        ...explanation.interview_questions.map(q=>item(q.path,backendKinds[q.template_key||'']||'UNCERTAIN'))];
      return buildInterviewQuestions(items,generic);
    }
    if(!explanation)return m[key];
    const groups=new Map<string,Set<string>>();
    for(const item of explanation[key]){
      const name=resultConceptLabel(m,item.path,jd);
      const detail=gapDetail(item.path);
      const heading=(categoryLabels[category(item.path)]||'Yêu cầu khác')+(key==='gaps'?' - '+detail:'');
      const values=groups.get(heading)||new Set<string>();
      values.add(name||item.text);groups.set(heading,values);
    }
    return [...groups].map(([heading,names])=>`${heading}: ${[...names].join(', ')}`);
  };
  const fixedPolicy=scoring?.runtime_resolution_policy==='FIXED_JD_LOWER_BOUND_V1';
  const conservative=scores.some(s=>s.inputs?.evidence_lower_bound===true);
  const legacyPartial=!fixedPolicy&&scoring?.diagnostics?.some(d=>['RUNTIME_CONSERVATIVE_ZERO_FALLBACK','PARTIAL_SCORING_COVERAGE'].includes(d));
  function renderRequirement(path:string,nested=false):ReactNode {
    const s=scores.find(row=>row.path===path);
    if(s?.diagnostics?.includes('EXPERIENCE_SCOPE_CHOICE_INVALID'))return <article className="requirement-detail" key={path}><strong>Chưa thể chấm kinh nghiệm</strong><p>{reason(s,path)}</p><EvidenceList items={clauseFor(path)?.evidence||[]}/></article>;
    const exp=explanation?.requirement_explanations.find(row=>row.path===path);
    const children=s?.children||[];
    const audit=m.matching_snapshot?.audit?.[path];
    const primary=cv?.mentions.find(x=>x.id===audit?.primary_candidate_mention_id);
    const authority=primary&&audit?.authorities?.[primary.id];
    const candidateLabel=audit?.candidate_concept_label||primary?.canonical_name||primary?.surface;
    const softwareProof=s?.inputs?.software_class_proof;
    const verifiedSoftwareClass=softwareProof==='TAXONOMY_DIRECTIONAL_MEMBERSHIP'||softwareProof==='LOCAL_TOOL_TASK_SOURCE';
    const relationLabel=audit?.taxonomy_relation_type==='RELATED_TO'?'từ điển thuật ngữ xác định hai kỹ năng liên quan trực tiếp':audit?.taxonomy_relation_type==='SAME_GROUP'?'hai kỹ năng chỉ được xếp cùng nhóm trong từ điển thuật ngữ':'hai kỹ năng có quan hệ phân loại trong từ điển thuật ngữ';
    const explanationText=verifiedSoftwareClass?(softwareProof==='LOCAL_TOOL_TASK_SOURCE'
      ?`Đối chiếu ${label(path)} qua công cụ và mục đích sử dụng trong cùng chứng cứ CV.`
      :`Đối chiếu ${label(path)} theo phân loại phần mềm đã được kiểm chứng; điểm vẫn phản ánh mức chứng cứ trong CV.`)
      :authority==='GROUP'&&candidateLabel?`Chưa có minh chứng trực tiếp về ${label(path)}. CV có minh chứng ${candidateLabel}; ${relationLabel}.`:exp?.text;
    const rawEvidence=(explanation?.evidence||[]).filter(e=>exp?.evidence_ids.includes(e.evidence_id)).map(e=>e.evidence);
    const evidence=sourceEvidence(primary?rawEvidence.filter(e=>e.start<=primary.evidence.start&&primary.evidence.end<=e.end):verifiedSoftwareClass||audit?.temporal?.complete?rawEvidence:cv?[]:rawEvidence);
    const hasEvidence=evidence.length>0&&(verifiedSoftwareClass||!authority||['EXACT','ALIAS','ORDINAL'].includes(authority));
    const logic=m.matching_snapshot?.audit?.[path]?.expression_type;
    const components=s?.inputs?.experience_components as Record<string,unknown>|undefined;
    const durationAssumed=s?.diagnostics?.includes('CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1')||false;
    const measuredDuration=Number(s?.inputs?.measured_duration_months||0);
    return <article className={nested?"match-item":"requirement-detail"} key={path}>
      {children.length>0?<><div className="match-group-label"><span>{logic==="ANY_OF"||logic==="OPEN_ANY_OF"?"Cần ít nhất một":"Cần tất cả"}</span><span>{s?.score!=null?percent(s.score):'Chưa tính'}</span></div>{!nested&&categories(path).length>1&&<p className="muted">Điều kiện kết hợp {categories(path).map(c=>categoryLabels[c]||c).join(' / ')}.</p>}{children.map(child=>renderRequirement(child.path,true))}</>:(hasEvidence||Number(s?.score)>0)?<details className="match-evidence"><summary><span>{label(path)}</span><strong>{s?.score!=null?percent(s.score):'Chưa tính'}</strong></summary>{explanationText?<p className="muted">{explanationText.replace(/\d+[.,]\d+(?=\s*năm)/g,n=>Number(n.replace(',','.')).toLocaleString('vi-VN',{maximumFractionDigits:1}))}</p>:<p className="muted">Điểm được tính theo mức đối chiếu yêu cầu và hệ số chấm điểm đã lưu.</p>}{!hasEvidence&&authority&&!explanationText&&<p className="muted">Đối chiếu với {primary?.canonical_name||primary?.surface}: {authority==='GROUP'?'kỹ năng cùng nhóm':authority==='SEMANTIC'?'nội dung tương đồng':'mức phù hợp được ghi nhận'}. Đây không phải minh chứng trực tiếp cho {label(path)}.</p>}<EvidenceList items={evidence} employments={cv?.employments}/></details>:<div className="match-item-heading"><span>{label(path)}</span><span>{s?.score!=null?percent(s.score):'Chưa tính'}</span></div>}
      {durationAssumed&&<p className="muted duration-assumption">{reason(s,path)}</p>}
      {s?.inputs?.evidence_lower_bound===true&&<p className="muted">Điểm tối thiểu: CV chưa đủ thông tin để xác định mức đáp ứng đầy đủ. {reason(s,path)}</p>}
      {audit?.temporal&&durationAssumed&&<p className="muted experience-comparison">Thời gian đã xác minh: <strong>{measuredDuration>0?measuredDuration.toLocaleString('vi-VN')+' tháng':'Chưa đủ dữ liệu ngày để xác minh'}</strong></p>}
      {audit?.temporal&&!durationAssumed&&<p className="muted experience-comparison">Ứng viên có: {(audit.temporal.warnings?.some(w=>w.includes('LOWER_BOUND'))||audit.temporal.employments.some(e=>e.interval?.bound_kind==='LOWER_BOUND'))&&<span>Cận dưới theo độ chính xác ngày nguồn · </span>}<strong>{audit.temporal.relevant_months!=null?(Number(audit.temporal.relevant_months)/12).toLocaleString('vi-VN',{maximumFractionDigits:1})+(components?" năm đúng vị trí":" năm phù hợp"):audit.temporal.relevant_days!=null?score(audit.temporal.relevant_days)+" ngày phù hợp":"Chưa xác định đủ"}</strong></p>}
      {components&&<div className="experience-components"><p>Kinh nghiệm đúng vị trí–số năm ({percent(Number(components.role_duration_weight))}): <strong>{percent(Number(components.role_duration_score))}</strong></p><p>Kinh nghiệm lĩnh vực ({percent(Number(components.industry_weight))}): <strong>{percent(Number(components.industry_score))}</strong>{components.industry_status==='NOT_VERIFIED'?' · Chưa có bằng chứng xác minh lĩnh vực.':''}</p></div>}
      {!nested&&s?.score==null&&<details className="match-note"><summary>Chưa tính điểm</summary><p>Chưa xác định điểm đáp ứng; không đồng nghĩa với ứng viên đạt 0 điểm.</p><p>{reason(s,path)}</p></details>}
    </article>;
  }
  return <>
    {scoring&&scoring.final_score==null&&<Notice>Chưa có đủ tiêu chí chấm được để tính điểm tổng và xếp hạng. Kết quả phân tích CV vẫn được lưu.</Notice>}
    {legacyPartial&&<Notice>Kết quả này được chấm theo cách tính cũ (chấm một phần). Điểm và phần giải thích được giữ nguyên như lúc chấm.</Notice>}
    {fixedPolicy&&conservative&&<Notice>Một số yêu cầu chưa đủ thông tin trong CV để chấm đầy đủ. Các yêu cầu này chưa được cộng điểm và trọng số của JD giữ nguyên, nên đây là điểm tối thiểu ứng viên đạt được theo thông tin hiện có.</Notice>}
    <section className="match-overview" aria-label="Tổng quan độ phù hợp">
      <div className="score-donut" role="img" aria-label={`Điểm phù hợp ${score(scoring?scoring.final_score:m.final_score)} / 100`} style={{'--score':`${Math.max(0,Math.min(100,Number((scoring?scoring.final_score:m.final_score)??0)))}%`,'--score-color':Number((scoring?scoring.final_score:m.final_score)??0)<50?'var(--ui-danger)':Number((scoring?scoring.final_score:m.final_score)??0)<=75?'var(--ui-warning)':'var(--ui-success)'} as CSSProperties}><span><strong>{score(scoring?scoring.final_score:m.final_score)}</strong><small>/ 100</small></span></div>
      <div><h2>Điểm phù hợp</h2></div>
    </section>
    {scores.some(s=>s.score==null&&['REQUIRED','PREFERRED'].includes(clauseFor(s.path)?.requiredness||'REQUIRED')&&scores.find(root=>root.path===s.path.split('/')[0])?.inputs?.excluded_from_total!=='NON_REQUIREMENT')&&<Notice>Một số yêu cầu chưa đủ căn cứ chấm. Điểm và trọng số hiển thị theo bản kết quả đã lưu; không suy ra điểm 0 từ giá trị chưa xác định.</Notice>}
    <div className="category-score-grid">{(scoring?.category_scores||m.category_scores).filter(c=>categoryLabels[c.category]).map(c=><div className="category-cell" key={c.category}><button type="button" className={`category-score category-toggle ${c.score==null?'category-empty':''}`} aria-label={categoryLabels[c.category]} aria-expanded={activeCategory===c.category} aria-controls={`category-details-${c.category}`} onClick={()=>setActiveCategory(activeCategory===c.category?null:c.category)}><span className="category-heading"><span>{categoryLabels[c.category]}</span><strong>{c.score==null?(paths.some(path=>!path.includes('/')&&categories(path).includes(c.category))?'Chưa tính':'—'):percent(c.score)}</strong></span><progress max={1} value={c.score==null?undefined:Number(c.score)} aria-label={categoryLabels[c.category]}/><small className="muted">{'Trọng số: '+(c.effective_weight==null?'Chưa xác định':percent(c.effective_weight))} · {activeCategory===c.category?'Thu gọn':'Xem chi tiết'}</small></button>
    {activeCategory===c.category&&<section id={`category-details-${c.category}`} className="card category-details" aria-label={`Chi tiết ${categoryLabels[activeCategory]}`}>
      <h2>{categoryLabels[activeCategory]}</h2>
      {['REQUIRED','PREFERRED'].map(requiredness=>{
        const roots=paths.filter(path=>!path.includes('/')&&categories(path).includes(activeCategory!)&&(clauseFor(path)?.requiredness||'REQUIRED')===requiredness&&scores.find(s=>s.path===path)?.inputs?.excluded_from_total!=='NON_REQUIREMENT');
        return roots.length?<section className="requirement-priority" key={requiredness}><h3>{requiredness==='PREFERRED'?'Ưu tiên':'Bắt buộc'}</h3>{roots.map(path=>renderRequirement(path))}</section>:null;
      })}
      {!paths.some(path=>!path.includes('/')&&categories(path).includes(activeCategory!)&&['REQUIRED','PREFERRED'].includes(clauseFor(path)?.requiredness||'REQUIRED')&&scores.find(s=>s.path===path)?.inputs?.excluded_from_total!=='NON_REQUIREMENT')&&<p className="muted">{scores.some(s=>m.matching_snapshot?.audit?.[s.path]?.atom?.category===activeCategory)?'Yêu cầu lựa chọn được tính vào nhóm của nhánh đáp ứng tốt hơn.':'JD chưa có tiêu chí chấm cho nhóm này.'}</p>}
    </section>}</div>)}</div>
    <div className="candidate-facts grid md:grid-cols-2 gap-6">{cv?<CVSkills cv={cv}/>:actualTexts("strengths")?.length>0&&<TextItems title="Ứng viên có" items={actualTexts("strengths")}/>}{actualTexts("gaps")?.length>0&&<GapSummary items={actualTexts("gaps")}/>}</div>
    {actualTexts("interview_questions")?.length>0&&<TextItems title="Câu hỏi phỏng vấn" items={actualTexts("interview_questions")}/>}
  </>;
}

export function Candidate(){
  const {jobId='',applicationId=''}=useParams();
  const query=useLoad(()=>api.detail(jobId,applicationId),`${jobId}:${applicationId}`,data=>Boolean(data.latest_submission?.finalization_pending)||['SUBMITTED','PROCESSING'].includes(data.latest_submission?.processing_status||''));
  const resultJD=useLoad(()=>loadResultJD(jobId,query.data?.matching),`${jobId}:${query.data?.matching?.job_version_id||''}`);
  const action=useAction();
  const [updateCode,setUpdateCode]=useState<string>();
  const [recruitmentStatus,setRecruitmentStatus]=useState<string>();const [statusError,setStatusError]=useState<unknown>();
  useEffect(()=>{if(query.data?.recruitment_status==='NEW')void api.recruitmentStatus(applicationId,'VIEWED',true).then(result=>setRecruitmentStatus(result.recruitment_status)).catch(setStatusError);},[applicationId,query.data?.recruitment_status]);
  const [pdf,setPdf]=useState<string>();
  const currentUrl=useRef<string|undefined>(undefined);
  const closeCv=()=>{if(currentUrl.current)URL.revokeObjectURL(currentUrl.current);currentUrl.current=undefined;setPdf(undefined);};
  useEffect(()=>()=>{if(currentUrl.current)URL.revokeObjectURL(currentUrl.current);},[]);
  if(query.loading)return <Loading/>;
  if(query.error)return <ErrorAlert error={query.error}/>;
  const detail=query.data!;
  const profile=detail.submitted_profile||detail.candidate_profile;
  const processingError=detail.latest_submission?.processing_error;
  return <>
    <div className="candidate-header"><nav className="breadcrumbs" aria-label="Đường dẫn"><Link to="/jobs">Tuyển dụng</Link><span>/</span><Link to={`/jobs/${jobId}/ranking`}>Xếp hạng ứng viên</Link><span>/</span><span>Hồ sơ ứng viên</span></nav><Header title={profile.full_name} description={[profile.email,profile.phone,detail.latest_submission?.receipt_code&&'Mã hồ sơ: '+detail.latest_submission.receipt_code].filter(Boolean).join(' · ')} actions={<><Link className="button subtle" to={`/jobs/${jobId}/ranking`}>Về xếp hạng</Link>{pdf?<button onClick={closeCv}>Đóng CV</button>:<button disabled={!(detail.current_submission||detail.latest_submission)||action.busy} onClick={()=>void action.run(()=>api.cv(applicationId),blob=>{if(currentUrl.current)URL.revokeObjectURL(currentUrl.current);const url=URL.createObjectURL(blob);currentUrl.current=url;setPdf(url);})}>Xem CV gốc</button>}<button disabled={action.busy} onClick={()=>{if(window.confirm("Cấp mã nộp lại CV mới? Mã cũ sẽ hết hiệu lực. Hãy gửi mã riêng cho đúng ứng viên."))void action.run(()=>api.updateCode(applicationId),result=>setUpdateCode(result.update_token));}}>Cấp mã nộp lại CV</button><div className="candidate-status"><Select label="Tiến trình hồ sơ" value={recruitmentStatus||detail.recruitment_status||'NEW'} disabled={action.busy} options={(recruitmentStatus||detail.recruitment_status||'NEW')==='NEW'?['NEW','VIEWED','INTERVIEW','REJECTED']:['VIEWED','INTERVIEW','REJECTED']} onChange={value=>{if(value!=='NEW')void action.run(()=>api.recruitmentStatus(applicationId,value as 'VIEWED'|'INTERVIEW'|'REJECTED'),result=>setRecruitmentStatus(result.recruitment_status));}}/></div></>}/>{updateCode&&<div role="status"><p>Mã nộp lại CV mới — chỉ gửi riêng cho ứng viên:</p><input aria-label="Mã nộp lại CV mới" readOnly value={updateCode}/></div>}<div className="candidate-context"><Badge value={recruitmentStatus||detail.recruitment_status||'NEW'}/><span>Hồ sơ ứng viên</span>{detail.current_submission&&<span>Lần nộp {detail.current_submission.version_number} · {date(detail.current_submission.submitted_at)}</span>}</div></div>
    <ErrorAlert error={action.error}/>
    <ErrorAlert error={statusError}/>
    <TaxonomyUpdate jobId={jobId} onUpdated={query.reload}/>
    {pdf&&<Card title="CV gốc"><div className="actions"><button type="button" onClick={closeCv}>Đóng CV</button><a href={pdf} target="_blank" rel="noreferrer">Mở PDF trong tab mới ↗</a></div><iframe className="pdf-viewer" src={pdf} title="CV gốc của ứng viên"/></Card>}
    {detail.latest_submission?.finalization_pending&&<Notice>CV chưa hoàn tất bước cập nhật hồ sơ, chưa nên xem là đã xử lý xong. Nếu trạng thái không thay đổi sau một lúc, hãy liên hệ quản trị viên.</Notice>}
    {detail.latest_submission&&detail.latest_submission.processing_status!=='PROCESSED'&&<Notice>{detail.latest_submission.processing_status==='NEEDS_RESUBMISSION'?'Hồ sơ được giữ lại nhưng chưa đọc đủ CV để đánh giá. Cần ứng viên nộp lại bản rõ hơn bằng mã riêng. Kết quả cũ, nếu có, thuộc lần nộp trước.':processingError?'Chưa thể xử lý CV. Vui lòng kiểm tra tài liệu gốc hoặc liên hệ quản trị viên.':labelVi(detail.latest_submission.processing_status)+'. Kết quả sẽ tự cập nhật khi hoàn tất.'}</Notice>}
    {detail.diagnostics.length>0&&<Notice>Một phần kết quả hiện hành chưa sẵn sàng. Vui lòng tải lại sau.</Notice>}
    {!!detail.parser_warnings?.length&&<Notice>Tài liệu có lưu ý khi đọc. Hãy đối chiếu với CV gốc.</Notice>}
    <details className="compact-details"><summary>Thông tin liên hệ và lần nộp CV</summary><ProfileCard title={detail.current_submission?`Thông tin lần nộp đang dùng · v${detail.current_submission.version_number}`:'Thông tin lần nộp gần nhất'} profile={profile}/></details>
    {detail.matching&&detail.current_submission&&detail.latest_submission&&detail.current_submission.version_number<detail.latest_submission.version_number&&<Notice>Đang hiển thị kết quả hợp lệ lần nộp {detail.current_submission.version_number}. Lần nộp mới {detail.latest_submission.version_number} chưa thay thế kết quả này.</Notice>}
    {detail.matching?<MatchingView matching={detail.matching} cv={detail.cv_extraction} jd={resultJD.data}/>:<Card><Empty>Chưa có kết quả đối chiếu hiện hành.</Empty><button onClick={query.reload}>Tải lại</button></Card>}
  </>;
}
