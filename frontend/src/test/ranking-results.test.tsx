import {screen,within,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import type {RankingResponse} from '../api/types';
import {app} from './helpers';
import {matching} from './fixtures';
const response=(patch:Partial<RankingResponse>={}):RankingResponse=>({status:'COMPLETE',ranked:[],unranked:[],latest_issues:[],counts:{total:0,ranked:0,unranked:0,ranked_with_latest_issue:0,by_state:{}},...patch});
const issue={application_id:'b',candidate_name:'B lỗi',state:'FAILED',latest_submission_status:'FAILED' as const,latest_submission_id:'b2',latest_version:2,issue:{stage:'EXTRACT',code:'READ_FAILED',message:'Không đọc đủ tài liệu'},action:'RETRY' as const};
it('RANK01/03 ranks A/C and exposes B without invented score',async()=>{
 vi.spyOn(api,'ranking').mockResolvedValue(response({status:'PARTIAL',ranked:[{rank:1,application_id:'a',candidate_name:'A tốt',final_score:80},{rank:2,application_id:'c',candidate_name:'C tốt',final_score:70}],unranked:[issue],counts:{total:3,ranked:2,unranked:1,ranked_with_latest_issue:0,by_state:{FAILED:1,PROCESSED:2}}}));
 const retry=vi.spyOn(api,'retryCV').mockResolvedValue({});app('/jobs/j/ranking');
 expect(await screen.findByText(/Xếp hạng tạm thời/)).toBeInTheDocument();
 expect(screen.getByText(/Tổng hồ sơ: 3/)).toHaveTextContent('Tổng hồ sơ: 3 · Đã xếp hạng: 2 · Chưa xếp hạng: 1');
 const row=screen.getByRole('link',{name:'B lỗi'}).closest('tr')!;
 expect(within(row).getAllByRole('cell')).toHaveLength(4);
 expect(within(row).queryByText('0 / 100')).not.toBeInTheDocument();
 fireEvent.click(within(row).getByRole('button',{name:'Chạy lại xử lý CV'}));
 await waitFor(()=>expect(retry).toHaveBeenCalledWith('b2','FAILED'));
});
it('RANK02/12 polls pending result until B becomes ranked',async()=>{
 const ranking=vi.spyOn(api,'ranking').mockResolvedValueOnce(response({status:'PARTIAL',unranked:[{...issue,state:'PROCESSING',issue:null,action:'RECOVERY_REQUIRED'}],counts:{total:1,ranked:0,unranked:1,ranked_with_latest_issue:0,by_state:{PROCESSING:1}}})).mockResolvedValue(response({ranked:[{rank:1,application_id:'b',candidate_name:'B hồi phục',final_score:60}],counts:{total:1,ranked:1,unranked:0,ranked_with_latest_issue:0,by_state:{PROCESSED:1}}}));
 app('/jobs/j/ranking');expect(await screen.findByText('Cần quản trị viên kiểm tra')).toBeInTheDocument();
 expect(await screen.findByText('B hồi phục',{}, {timeout:4500})).toBeInTheDocument();
 expect(ranking).toHaveBeenCalledTimes(2);
 expect(screen.queryByText('B lỗi')).not.toBeInTheDocument();
});
it('RANK05 keeps current separate from failed latest',async()=>{
 vi.spyOn(api,'ranking').mockResolvedValue(response({status:'PARTIAL',ranked:[{rank:1,application_id:'b',candidate_name:'B hiện hành',final_score:42,current_submission_id:'b1',current_version:1,latest_version:2,latest_state:'FAILED',latest_issue:issue.issue}],latest_issues:[{...issue,candidate_name:'B hiện hành',current_submission_id:'b1',current_version:1}],counts:{total:1,ranked:1,unranked:0,ranked_with_latest_issue:1,by_state:{FAILED:1}}}));
 app('/jobs/j/ranking');expect(await screen.findByText('42 / 100')).toBeInTheDocument();
 expect(screen.getByText(/Vẫn dùng kết quả hợp lệ trước đó/)).toBeInTheDocument();
 expect(screen.getByText(/Đang xếp hạng theo kết quả hợp lệ lần nộp 1/)).toBeInTheDocument();
 expect(screen.queryByRole('heading',{name:'Chưa xếp hạng'})).not.toBeInTheDocument();
});
it.each(['UNAVAILABLE','UPDATING'] as const)('RANK04/08 %s is a normal status with issues',async status=>{
 vi.spyOn(api,'ranking').mockResolvedValue(response({status,message:'Đang chờ ngữ cảnh hợp lệ',unranked:[{...issue,action:'RESUBMIT'}],counts:{total:1,ranked:0,unranked:1,ranked_with_latest_issue:0,by_state:{FAILED:1}}}));
 app('/jobs/j/ranking');expect(await screen.findByText('Đang chờ ngữ cảnh hợp lệ')).toBeInTheDocument();
 expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 expect(screen.getByRole('link',{name:'Cấp mã nộp lại CV'})).toHaveAttribute('href','/jobs/j/applications/b');
});
it('SCORE02/04 fixed denominator lower-bound and null versus zero',async()=>{
 const data=structuredClone(matching);data.scoring_snapshot!.runtime_resolution_policy='FIXED_JD_LOWER_BOUND_V1';
 data.scoring_snapshot!.requirement_scores[0].inputs={evidence_lower_bound:true};data.scoring_snapshot!.requirement_scores[0].score=0;
 data.scoring_snapshot!.category_scores.push({category:'language',score:null,effective_weight:.2});
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'1',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');expect(await screen.findByText(/trọng số của JD giữ nguyên/)).toBeInTheDocument();
 expect(screen.getByRole('button',{name:'Ngoại ngữ'})).toHaveTextContent('Trọng số: 20%');
 fireEvent.click(screen.getByRole('button',{name:'Kỹ năng chuyên môn'}));expect(screen.getAllByText('0%').length).toBeGreaterThan(0);
 expect(document.body.textContent).not.toMatch(/Trọng số chỉ được phân bổ|bị loại khỏi điểm tổng/);
});
