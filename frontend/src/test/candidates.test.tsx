import {screen,fireEvent,waitFor} from '@testing-library/react';import {it,expect,vi} from 'vitest';import {api} from '../api/services';import {app} from './helpers';
it('shows ranking availability instead of a stale rank',async()=>{
 vi.spyOn(api,'applications').mockResolvedValue([{application_id:'app1',candidate_id:'cand1',candidate_name:'Snapshot A',email:'a@example.test',job_id:'job1',job_title:'Job',current_submission_id:'sub1',latest_submission:{version_number:1,processing_status:'PROCESSED'},ranking_ready:false,rank:null,final_score:null}]);
 app('/candidates');
 expect(await screen.findByText('Chưa sẵn sàng')).toBeInTheDocument();
 expect(screen.getByText('Snapshot A')).toBeInTheDocument();
});
it('recruiter navigation exposes candidates and failed processing status',async()=>{vi.spyOn(api,'applications').mockResolvedValue([{application_id:'app1',candidate_id:'cand1',candidate_name:'An',email:'an@example.test',job_id:'job1',job_title:'Backend',current_submission_id:null,latest_submission:{version_number:1,processing_status:'FAILED',submitted_at:'2026-09-25T00:00:00Z',processing_error:{stage:'MATCH_SCORE_EXPLAIN',code:'SCORING_UNRESOLVED',message:'failed'}},rank:null,final_score:null}]);const cv=vi.spyOn(api,'cv').mockResolvedValue(new Blob(['PDF'],{type:'application/pdf'}));URL.createObjectURL=vi.fn().mockReturnValue('blob:cv');URL.revokeObjectURL=vi.fn();app('/candidates');expect(await screen.findByRole('heading',{name:'Ứng viên'})).toBeInTheDocument();expect(await screen.findByText('Chưa xử lý được CV. Mở hồ sơ để kiểm tra.')).toBeInTheDocument();fireEvent.click(screen.getByRole('button',{name:'Xem CV'}));await waitFor(()=>expect(cv).toHaveBeenCalledWith('app1'));expect(await screen.findByTitle('CV của ứng viên')).toBeInTheDocument();expect(screen.getByRole('link',{name:'Tuyển dụng'})).toBeInTheDocument();expect(screen.getAllByRole('link',{name:'Ứng viên'}).length).toBeGreaterThan(0);});




