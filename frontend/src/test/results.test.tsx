import userEvent from '@testing-library/user-event';
import {screen,fireEvent,within,waitFor} from '@testing-library/react';import {it,expect,vi} from 'vitest';import {api} from '../api/services';import {ApiError} from '../api/client';import {app} from './helpers';import {job,matching,config,version} from './fixtures';
import type {RankingRow,RankingResponse} from '../api/types';
const rankingResponse=(ranked:RankingRow[]):RankingResponse=>({status:'COMPLETE',ranked,unranked:[],latest_issues:[],counts:{total:ranked.length,ranked:ranked.length,unranked:0,ranked_with_latest_issue:0,by_state:{}}});
it('keeps degree-or-experience in the fixed experience category when the degree wins',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.category_scores=[{category:'experience',score:1,effective_weight:1},{category:'education',score:null,effective_weight:0}];
 const degree={...version.requirement_atoms[0],id:'degree',category:'education' as const};
 const experience={...version.requirement_atoms[0],id:'experience',category:'experience' as const};
 data.matching_snapshot!.audit={'clause:c1':{expression_type:'ANY_OF'},'clause:c1/0':{atom:degree,required_concept_label:'Đại học'},'clause:c1/1':{atom:experience,required_concept_label:'5 năm kinh nghiệm'}};
 data.scoring_snapshot!.requirement_scores=[{requirement_id:'c1',path:'clause:c1',score:1,inputs:{qualification_choice_policy:'DEGREE_OR_DURATION_MAX_EXPERIENCE_V1',winning_category:'education'},children:[{requirement_id:'degree',path:'clause:c1/0',score:1,children:[]},{requirement_id:'experience',path:'clause:c1/1',score:0,children:[]}]}];
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');fireEvent.click(await screen.findByRole('button',{name:'Kinh nghiệm'}));
 expect(within(screen.getByRole('region',{name:'Chi tiết Kinh nghiệm'})).getByText('Cần ít nhất một')).toBeInTheDocument();
});
it.each(['TAXONOMY_DIRECTIONAL_MEMBERSHIP','LOCAL_TOOL_TASK_SOURCE'])('explains verified software class proof %s without calling it mere relatedness',async(proof)=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.requirement_scores[0].score=.85;
 data.scoring_snapshot!.requirement_scores[0].inputs={software_class_policy:'VERIFIED_SOFTWARE_CLASS_OR_PURPOSE_V1',software_class_proof:proof};
 data.matching_snapshot!.audit['clause:c1']={atom:version.requirement_atoms[0],required_concept_label:'Data Analysis Software',candidate_concept_label:'Power BI',primary_candidate_mention_id:'tool',authorities:{tool:'GROUP'},taxonomy_relation_type:'GROUP_MEMBERSHIP'};
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[],cv_extraction:{mentions:[{...version.mentions[0],id:'tool',surface:'Power BI',canonical_name:'Power BI',assertion:'STATED'}],employments:[],educations:[],certifications:[],languages:[]}});
 app('/jobs/j/applications/a');fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
 expect(screen.getByText(proof==='LOCAL_TOOL_TASK_SOURCE'?/công cụ và mục đích sử dụng trong cùng chứng cứ CV/:/phân loại phần mềm đã được kiểm chứng/)).toBeInTheDocument();
 expect(screen.queryByText(/Chưa có minh chứng trực tiếp về Data Analysis Software/)).not.toBeInTheDocument();
});
it('discloses the assumed duration without asking to review the JD',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.requirement_scores[0].score=.125;
 data.scoring_snapshot!.requirement_scores[0].inputs={duration_policy:'CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1',assumed_duration_months:'3',measured_duration_months:'0'};
 data.matching_snapshot!.audit['clause:c1'].temporal={relevant_months:0,relevant_days:null,complete:false,employments:[]};
 data.scoring_snapshot!.requirement_scores[0].diagnostics=['DURATION_NOT_VERIFIED','CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1'];
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
 expect(screen.getByText(/Áp dụng mốc giả định 3 tháng/)).toBeInTheDocument();
 expect(screen.queryByText(/Cần hỏi ứng viên về thời gian và dự án/)).not.toBeInTheDocument();
 expect(screen.getByText('Chưa đủ dữ liệu ngày để xác minh')).toBeInTheDocument();
 expect(screen.queryByText(/0 năm phù hợp/)).not.toBeInTheDocument();
});
it.each(['RELATED_TO','SAME_GROUP'])('explains the actual taxonomy relation %s instead of treating every GROUP as identical',async(relation)=>{
 const data=structuredClone(matching);data.scoring_snapshot!.requirement_scores[0].score=relation==='RELATED_TO'?.2:.05;
 data.matching_snapshot!.audit['clause:c1']={atom:version.requirement_atoms[0],required_concept_label:'PostgreSQL',candidate_concept_label:'MySQL',primary_candidate_mention_id:'mysql',authorities:{mysql:'GROUP'},taxonomy_relation_type:relation};
 data.explanation_snapshot!.requirement_explanations[0].text='Nội dung cũ chỉ nói cùng nhóm.';
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[],cv_extraction:{mentions:[{...version.mentions[0],id:'mysql',surface:'MySQL',canonical_name:'MySQL',assertion:'USED'}],employments:[],educations:[],certifications:[],languages:[]}});
 app('/jobs/j/applications/a');fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
 const detail=document.querySelector('.match-evidence')!;fireEvent.click(detail.querySelector('summary')!);
 expect(within(detail as HTMLElement).getByText(relation==='RELATED_TO'?/hai kỹ năng liên quan trực tiếp/:/chỉ được xếp cùng nhóm/)).toBeVisible();
 expect(screen.queryByText('Nội dung cũ chỉ nói cùng nhóm.')).not.toBeInTheDocument();
});
it('shows the invalid experience scope without misleading winning years',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.requirement_scores[0].score=null;
 data.scoring_snapshot!.requirement_scores[0].diagnostics=['EXPERIENCE_SCOPE_CHOICE_INVALID'];
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
 expect(screen.getByText('Chưa thể chấm kinh nghiệm')).toBeInTheDocument();
 expect(screen.getByText(/JD đang đặt số năm/)).toBeInTheDocument();
 expect(screen.queryByText(/Nhánh dùng để tính điểm/)).not.toBeInTheDocument();
});
it('opens one category with required and preferred details, and distinguishes absent criteria from zero scores',async()=>{
  const data=structuredClone(matching);
  data.scoring_snapshot!.category_scores.push({category:'language',score:null,effective_weight:'0'});
  data.matching_snapshot!.requirement_clauses!.push({...version.requirement_clauses[0],id:'preferred',requiredness:'PREFERRED'});
  data.matching_snapshot!.audit['clause:preferred']={atom:version.requirement_atoms[0],required_concept_label:'Docker'};
  data.scoring_snapshot!.requirement_scores.push({requirement_id:'preferred',path:'clause:preferred',score:0,children:[]});
  vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
  app('/jobs/j/applications/a');
  const technical=await screen.findByRole('button',{name:'Kỹ năng chuyên môn'});
  expect(technical).toHaveAttribute('aria-expanded','false');
  expect(screen.queryByText('Docker')).not.toBeInTheDocument();
  const language=screen.getByRole('button',{name:'Ngoại ngữ'});
  expect(language.querySelector('strong')).toHaveTextContent(/^—$/);
  fireEvent.click(technical);
  const panel=screen.getByRole('region',{name:'Chi tiết Kỹ năng chuyên môn'});
  expect(within(panel).getByRole('heading',{name:'Bắt buộc'})).toBeInTheDocument();
  expect(within(panel).getByRole('heading',{name:'Ưu tiên'})).toBeInTheDocument();
  expect(within(panel).getByText('Docker')).toBeInTheDocument();
  fireEvent.click(language);
  expect(screen.queryByText('Docker')).not.toBeInTheDocument();
  expect(screen.getByText('86,4')).toBeInTheDocument();
  fireEvent.click(language);
  expect(screen.queryByRole('region',{name:'Chi tiết Ngoại ngữ'})).not.toBeInTheDocument();
});
it('preserves competition ranks and response order / final score scale',async()=>{vi.spyOn(api,'ranking').mockResolvedValue(rankingResponse([1,2,2,4].map((rank,i)=>({rank,application_id:`app${i}`,candidate_name:['Zed','Bao','An','Duong'][i],final_score:86.4-i}))));app(`/jobs/${job.id}/ranking`);await screen.findByText('Zed');const rows=screen.getAllByRole('row').slice(1);expect(rows.map(r=>within(r).getAllByRole('cell')[0].textContent)).toEqual(['1','2','2','4']);expect(screen.getByRole('link',{name:'Zed'})).toHaveAttribute('href',`/jobs/${job.id}/applications/app0`);expect(within(rows[0]).getAllByRole('cell')[2]).toHaveTextContent('86,4');});
it('unready ranking is not an empty candidate list',async()=>{vi.spyOn(api,'ranking').mockRejectedValue(new ApiError(409,'RANKING_NOT_READY'));app(`/jobs/${job.id}/ranking`);expect(await screen.findByRole('alert')).toHaveTextContent('chưa sẵn sàng');expect(screen.queryByText('Chưa có ứng viên trong bảng xếp hạng hiện tại.')).not.toBeInTheDocument();});
it('renders exact explanations/evidence/experience/questions and authenticated original CV',async()=>{const data=structuredClone(matching);data.explanation_snapshot!.strengths=[{text:'Điểm mạnh từ backend',path:'clause:c1',requirement_id:'c1',evidence_ids:[]}];vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'Tên mới',email:'new@example.test',phone:'123',address:'Huế'},submitted_profile:{full_name:'Tên lần nộp',email:'old@example.test',phone:'456',address:'Hà Nội'},current_submission:{version_number:1,processing_status:'PROCESSED'},matching:data,diagnostics:[]});const cv=vi.spyOn(api,'cv').mockResolvedValue(new Blob(['PDF'],{type:'application/pdf'}));URL.createObjectURL=vi.fn().mockReturnValue('blob:test');URL.revokeObjectURL=vi.fn();app(`/jobs/${job.id}/applications/app1`);await screen.findByRole('heading',{name:'Tên lần nộp',level:1});fireEvent.click(screen.getByRole('button',{name:'Kỹ năng chuyên môn'}));expect(screen.getAllByText(/old@example.test/).length).toBeGreaterThan(0);expect(screen.queryByText(/new@example.test/)).not.toBeInTheDocument();expect(screen.getByText('86,4')).toBeInTheDocument();expect(screen.queryByText(/Độ tin cậy trích xuất: 93%/)).not.toBeInTheDocument();expect(screen.getByText('Nội dung do backend cung cấp.')).toBeInTheDocument();expect(screen.getAllByText(/Trang 2/).length).toBeGreaterThan(0);expect(screen.getAllByText(/Mục: Kỹ năng/).length).toBeGreaterThan(0);expect(screen.getByText(/2 năm phù hợp/)).toBeInTheDocument();expect(screen.getByText(/làm rõ kinh nghiệm hoặc minh chứng liên quan đến/)).toBeInTheDocument();expect(screen.getByText(/Hãy mô tả một dự án tiêu biểu/)).toBeInTheDocument();expect(screen.getByText(/Điểm mạnh từ backend/)).toBeInTheDocument();expect(document.body.textContent).not.toMatch(/SATISFIED|PARTIAL|MISSING|UNKNOWN/);fireEvent.click(screen.getByRole('button',{name:'Xem CV gốc'}));await screen.findByTitle('CV gốc của ứng viên');expect(cv).toHaveBeenCalledWith('app1');fireEvent.click(screen.getAllByRole('button',{name:'Đóng CV'})[0]);expect(screen.queryByTitle('CV gốc của ứng viên')).not.toBeInTheDocument();expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:test');expect(screen.getByRole('button',{name:'Xem CV gốc'})).toBeInTheDocument();});
it('empty support / missing wording remain neutral; no generated conclusions',async()=>{const data=structuredClone(matching);data.explanation_snapshot!.requirement_explanations[0].text=null;data.explanation_snapshot!.requirement_explanations[0].diagnostics=['MISSING_WORDING','UNKNOWN_WORDING','PROJECT_USED_WORDING_UNDEFINED'];vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});app(`/jobs/${job.id}/applications/a`);await screen.findByRole('heading',{name:'An',level:1});expect(screen.queryByText('Nội dung này chưa được cung cấp theo chính sách giải thích hiện tại.')).not.toBeInTheDocument();expect(screen.queryByRole('heading',{name:'Điểm mạnh'})).not.toBeInTheDocument();expect(document.body.textContent).not.toMatch(/SATISFIED|PARTIAL|MISSING|UNKNOWN|Ứng viên không có|trong kinh nghiệm làm việc/);});
it('validates weights and preserves untouched config when saving; refreshes and replaces importance map',async()=>{let stored=structuredClone(config);vi.spyOn(api,'config').mockImplementation(async()=>structuredClone(stored));vi.spyOn(api,'job').mockResolvedValue(job);vi.spyOn(api,'versions').mockResolvedValue([version]);vi.spyOn(api,'version').mockResolvedValue({...version,status:'PUBLISHED'});const save=vi.spyOn(api,'saveConfig').mockImplementation(async(_id,next)=>{stored={...stored,...next,version:2};return stored;});const importance=vi.spyOn(api,'importance').mockImplementation(async(_id,map)=>{stored={...stored,importance_overrides:map};return stored;});app(`/jobs/${job.id}/scoring`);fireEvent.change(await screen.findByLabelText('Kỹ năng chuyên môn'),{target:{value:'.5'}});expect(screen.getByRole('button',{name:'Lưu trọng số'})).toBeDisabled();fireEvent.change(screen.getByLabelText('Kinh nghiệm'),{target:{value:'.15'}});fireEvent.click(screen.getByRole('button',{name:'Lưu trọng số'}));await waitFor(()=>expect(save).toHaveBeenCalled());expect(save.mock.calls[0][1].evidence_weights).toEqual(config.evidence_weights);expect(save.mock.calls[0][1]).not.toHaveProperty('version');await screen.findByText('Cấu hình hiện hành · phiên bản 2');expect(screen.getByRole('button',{name:'Lưu mức quan trọng'})).toBeDisabled();await userEvent.selectOptions(screen.getByLabelText('Python'),'HIGH');await userEvent.click(screen.getByRole('button',{name:'Lưu mức quan trọng'}));await waitFor(()=>expect(importance).toHaveBeenCalledWith(job.id,{c1:'HIGH'}));await waitFor(()=>expect(api.config).toHaveBeenCalledTimes(3),{timeout:3000});});



it('labels atomic results by source path and explains excluded evidence without empty confidence',async()=>{
  const data=structuredClone(matching);
  data.overall_confidence=null;
  data.scoring_snapshot!.requirement_scores=[{requirement_id:'atom-1',path:'clause:c1',score:null,children:[],diagnostics:['AMBIGUOUS_EXPRESSION_NOT_SCORABLE'],inputs:{excluded_from_total:'UNSCORABLE'}}];
  data.explanation_snapshot!.requirement_explanations[0].requirement_id='atom-1';
  data.explanation_snapshot!.requirement_explanations[0].confidence=null;
  vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
  app('/jobs/j/applications/a');
  fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
  await screen.findByText('JD chưa xác định rõ cách kết hợp các điều kiện. Cần làm rõ yêu cầu trước khi chấm.');
  expect(screen.queryByRole('heading',{name:'Yêu cầu tuyển dụng'})).not.toBeInTheDocument();
  expect(screen.queryByRole('heading',{name:'Độ tin cậy trích xuất/đối chiếu'})).not.toBeInTheDocument();
  expect(screen.getByText('Chưa xác định điểm đáp ứng; không đồng nghĩa với ứng viên đạt 0 điểm.')).toBeInTheDocument();
});
it('changes status from ranking without changing scores',async()=>{
  vi.spyOn(api,'ranking').mockResolvedValue(rankingResponse([{rank:1,application_id:'a',candidate_name:'An',final_score:25,recruitment_status:'VIEWED',receipt_code:'HS-fullstack-01',evidence_lower_bound:true}]));
  const update=vi.spyOn(api,'recruitmentStatus').mockResolvedValue({recruitment_status:'INTERVIEW'});
  app('/jobs/j/ranking');
  fireEvent.change(await screen.findByLabelText('Trạng thái của An'),{target:{value:'INTERVIEW'}});
  await waitFor(()=>expect(update).toHaveBeenCalledWith('a','INTERVIEW'));
  expect(screen.getByText('HS-fullstack-01')).toBeInTheDocument();
  expect(screen.getByText('Điểm tối thiểu theo thông tin trong CV')).toBeInTheDocument();
});

it('keeps grouped requirements together and excludes reference-only clauses',async()=>{
  const data=structuredClone(matching);
  data.scoring_snapshot!.requirement_scores=[
    {requirement_id:'c1',path:'clause:c1',score:1,children:[{requirement_id:'a',path:'clause:c1/0',score:1,children:[]}]},
    {requirement_id:'ref',path:'clause:ref',score:null,children:[],inputs:{excluded_from_total:'NON_REQUIREMENT'}}
  ];
  data.matching_snapshot!.audit['clause:c1/0']={required_concept_label:'FastAPI',atom:version.requirement_atoms[0]};
  data.matching_snapshot!.audit['clause:c1']={expression_type:'ALL_OF'};
  vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
  app('/jobs/j/applications/a');
  expect(screen.queryByText('FastAPI')).not.toBeInTheDocument();
  fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
  await screen.findByText('FastAPI');
  expect(screen.getByText('Cần tất cả')).toBeInTheDocument();
  expect(document.querySelectorAll('.requirement-detail')).toHaveLength(1);
});

it('groups summaries and reveals only evidence belonging to a found skill',async()=>{
  const data=structuredClone(matching);
  const ev={document_id:'cv',text:'Python',start:0,end:6,page:1,section:'SKILLS'};
  data.matching_snapshot!.audit['clause:c1']={atom:version.requirement_atoms[0],required_concept_label:'Python',primary_candidate_mention_id:'python',authorities:{python:'EXACT'}};
  data.explanation_snapshot!.evidence=[{evidence_id:'ev1',evidence:ev},{evidence_id:'star',evidence:{...ev,text:'⭐',start:50,end:51}},{evidence_id:'other',evidence:{...ev,text:'Không liên quan',start:60,end:74}}];
  data.explanation_snapshot!.requirement_explanations[0].evidence_ids=['ev1','star','other'];
  data.explanation_snapshot!.interview_questions=[0,1].map(()=>({text:'Câu hỏi dài lặp',requirement_id:'c1',path:'clause:c1',evidence_ids:['ev1']}));
  vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[],cv_extraction:{mentions:[{id:'python',entity_type:'TECHNICAL_SKILL',surface:'Python',concept_id:'python',canonical_name:'Python',normalization_method:'EXACT',assertion:'STATED',evidence:ev}],employments:[],educations:[],certifications:[],languages:[]}});
  app('/jobs/j/applications/a');
  await screen.findByRole('heading',{name:'Ứng viên có'});
  expect(screen.queryByText('⭐')).not.toBeInTheDocument();
  expect(screen.queryByText('Không liên quan')).not.toBeInTheDocument();
  expect(screen.getAllByText(/minh chứng liên quan đến Python/)).toHaveLength(1);
  expect(screen.queryByText(/Bạn đã sử dụng Python trong dự án nào/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Kỹ năng chuyên môn'}));
  const detail=document.querySelector('.match-evidence')!;
  expect(detail).not.toHaveAttribute('open');
  fireEvent.click(detail.querySelector('summary')!);
  expect(detail).toHaveAttribute('open');
});


it('opens explanations for partial positive scores without direct evidence',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.requirement_scores=[{requirement_id:'c1',path:'clause:c1',score:.75,children:[]}];
 data.explanation_snapshot!.requirement_explanations[0].evidence_ids=[];
 data.explanation_snapshot!.requirement_explanations[0].text='Partial score explanation';
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');
 fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
 const detail=document.querySelector('.match-evidence')!;
 expect(detail).not.toHaveAttribute('open');
 expect(detail.querySelector('summary')).toHaveTextContent('75%');
 fireEvent.click(detail.querySelector('summary')!);
 expect(detail).toHaveAttribute('open');
 expect(within(detail as HTMLElement).getByText('Partial score explanation')).toBeVisible();
});

it('rounds years in explanations and distinguishes unknown scores from zero',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.requirement_scores[0].score=null;
 data.explanation_snapshot!.requirement_explanations[0].text='Ứng viên có 6.166666666666667 năm. Yêu cầu 3.0 năm.';
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');
 fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
 const detail=document.querySelector('.match-evidence')!;
 expect(detail.querySelector('summary')).toHaveTextContent('Chưa tính');
 fireEvent.click(detail.querySelector('summary')!);
 expect(within(detail as HTMLElement).getByText('Ứng viên có 6,2 năm. Yêu cầu 3 năm.')).toBeVisible();
});

it('labels legacy result atoms from its pinned JD, preserving stored scores and logic',async()=>{
  const data=structuredClone(matching);data.job_version_id='pinned';
  const jd=structuredClone(version);jd.id='pinned';jd.version_number=6;
  const source='Kinh nghiệm làm việc với một trong các hệ thống CSDL như: Oracle, MS SQL Server, PostgreSQL';
  const names=['Oracle Database','Microsoft SQL Server','PostgreSQL'];
  jd.mentions=names.map((name,i)=>({...version.mentions[0],id:`database-${i}`,canonical_name:name,surface:name}));
  data.matching_snapshot!.audit={'clause:c1':{expression_type:'ALL_OF'}};
  const children=names.map((_,i)=>{
    const path=`clause:c1/${i}`;
    data.matching_snapshot!.audit[path]={atom:{...version.requirement_atoms[0],mention_ids:[`database-${i}`],evidence:[{...version.mentions[0].evidence,text:source}]},required_concept_label:null};
    return {requirement_id:`atom-${i}`,path,score:0,children:[]};
  });
  data.scoring_snapshot!.requirement_scores=[{requirement_id:'c1',path:'clause:c1',score:0,children}];
  vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
  vi.spyOn(api,'versions').mockResolvedValue([{...jd,id:'latest',version_number:7},jd]);
  const load=vi.spyOn(api,'version').mockResolvedValue(jd);
  app('/jobs/j/applications/a');
  fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng chuyên môn'}));
  const panel=screen.getByRole('region',{name:'Chi tiết Kỹ năng chuyên môn'});
  for(const name of names)expect(await within(panel).findByText(name)).toBeInTheDocument();
  expect(within(panel).queryByText(source)).not.toBeInTheDocument();
  expect(within(panel).getByText('Cần tất cả')).toBeInTheDocument();
  expect(panel.querySelectorAll('.match-item')).toHaveLength(3);
  expect(load).toHaveBeenCalledWith('j',6);
});

it('shows mixed-category required clauses in every relevant panel without assigning aggregate scores',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.category_scores.push({category:'soft_skill',score:null,effective_weight:0});
 const technical={...version.requirement_atoms[0],category:'technical' as const};
 const soft={...version.requirement_atoms[0],id:'logic',category:'soft_skill' as const};
 data.matching_snapshot!.audit={
  'clause:c1':{expression_type:'ALL_OF'},
  'clause:c1/0':{atom:technical,required_concept_label:'Business Analyst'},
  'clause:c1/1':{atom:soft,required_concept_label:'Tư duy logic'},
 };
 data.scoring_snapshot!.requirement_scores=[{requirement_id:'c1',path:'clause:c1',score:null,diagnostics:['MIXED_OR_UNKNOWN_EXPRESSION_CATEGORY'],inputs:{excluded_from_total:'UNSCORABLE'},children:[
  {requirement_id:'technical',path:'clause:c1/0',score:null,children:[]},
  {requirement_id:'logic',path:'clause:c1/1',score:0,children:[]},
 ]}];
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');fireEvent.click(await screen.findByRole('button',{name:'Kỹ năng mềm'}));
 let panel=screen.getByRole('region',{name:'Chi tiết Kỹ năng mềm'});
 expect(within(panel).getByText('Tư duy logic')).toBeInTheDocument();expect(within(panel).getByText('Business Analyst')).toBeInTheDocument();
 expect(within(panel).getByText('Cần tất cả')).toBeInTheDocument();expect(within(panel).getAllByText('Chưa tính')).toHaveLength(2);
 expect(within(panel).getByText('0%')).toBeInTheDocument();
 expect(within(panel).queryByText('JD chưa có tiêu chí chấm cho nhóm này.')).not.toBeInTheDocument();
 expect(within(panel).getByText('Yêu cầu gộp nhiều nhóm tiêu chí, chưa có điểm tổng hợp cho nhóm này.')).toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Kỹ năng chuyên môn'}));panel=screen.getByRole('region',{name:'Chi tiết Kỹ năng chuyên môn'});
 expect(within(panel).getByText('Tư duy logic')).toBeInTheDocument();expect(screen.getByText('86,4')).toBeInTheDocument();
});

it.each(['AMBIGUOUS_REQUIREMENT','TAXONOMY_VERSION_CONFLICT'])('explains historical ranking failure %s without claiming processing continues',async(code)=>{
  vi.spyOn(api,'job').mockResolvedValue({...job,workflow_error:{code},ranking_ready:false});
  vi.spyOn(api,'ranking').mockRejectedValue(new ApiError(409,'RANKING_NOT_READY'));
  app(`/jobs/${job.id}/ranking`);
  expect(await screen.findByText(/Không thể lập bảng xếp hạng vì/)).toHaveTextContent('lịch sử');
  expect(document.body.textContent).not.toContain('Đang xử lý kết quả');
});

it('shows incomplete finalization even when the stored submission is PROCESSED',async()=>{
  vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'Pending',email:'p@example.test',phone:'123',address:'HN'},latest_submission:{version_number:1,processing_status:'PROCESSED',finalization_pending:true},current_submission:null,matching:null,diagnostics:[]});
  app(`/jobs/${job.id}/applications/pending`);
  expect(await screen.findByText(/CV chưa hoàn tất bước cập nhật hồ sơ/)).toBeInTheDocument();
});
