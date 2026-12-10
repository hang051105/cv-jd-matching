import {screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import type {RankingResponse} from '../api/types';
import {app} from './helpers';
const pool=(actual:'SUBMITTED'|'FAILED'='SUBMITTED',action:'RETRY'|null='RETRY'):RankingResponse=>({status:'PARTIAL',ranked:[],latest_issues:[],unranked:[{application_id:'a',candidate_name:'Retry contract',state:actual==='SUBMITTED'?'PROCESSING':'FAILED',latest_submission_status:actual,latest_submission_id:'submission',latest_version:1,issue:null,action}],counts:{total:1,ranked:0,unranked:1,ranked_with_latest_issue:0,by_state:{[actual==='SUBMITTED'?'PROCESSING':'FAILED']:1}}});
it.each(['SUBMITTED','FAILED'] as const)('RETRY01/03 UI sends actual %s through real API client',async actual=>{
 vi.spyOn(api,'ranking').mockResolvedValue(pool(actual));
 const fetch=vi.fn().mockImplementation(async()=>new Response(JSON.stringify({status:'SUBMITTED'}),{status:202,headers:{'Content-Type':'application/json'}}));vi.stubGlobal('fetch',fetch);
 app('/jobs/j/ranking');
 fireEvent.click(await screen.findByRole('button',{name:'Chạy lại xử lý CV'}));
 await waitFor(()=>expect(fetch).toHaveBeenCalled());
 const [url,options]=fetch.mock.calls.find(([url])=>String(url).endsWith('/retry'))!;
 expect(url).toBe('/api/submissions/submission/retry');
 expect(JSON.parse(options.body)).toEqual({expected_status:actual});
 expect(JSON.parse(options.body).expected_status).not.toBe('PROCESSING');
});
it('RETRY02 queued/running displays waiting with no retry',async()=>{
 vi.spyOn(api,'ranking').mockResolvedValue(pool('SUBMITTED',null));app('/jobs/j/ranking');
 expect(await screen.findByText('Chờ cập nhật')).toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'Chạy lại xử lý CV'})).not.toBeInTheDocument();
});
it('RETRY04 conflict refreshes pool to running and does not repeat request',async()=>{
 const ranking=vi.spyOn(api,'ranking').mockResolvedValueOnce(pool()).mockResolvedValue(pool('SUBMITTED',null));
 const fetch=vi.fn().mockImplementation(async()=>new Response(JSON.stringify({error:{code:'STATE_CONFLICT'}}),{status:409,headers:{'Content-Type':'application/json'}}));vi.stubGlobal('fetch',fetch);
 app('/jobs/j/ranking');fireEvent.click(await screen.findByRole('button',{name:'Chạy lại xử lý CV'}));
 expect(await screen.findByText('Chờ cập nhật')).toBeInTheDocument();
 expect(ranking).toHaveBeenCalledTimes(2);expect(fetch.mock.calls.filter(([url])=>String(url).endsWith('/retry'))).toHaveLength(1);
});
it('RETRY05 absent actual status never sends display PROCESSING to DTO',async()=>{
 const data=pool();delete data.unranked[0].latest_submission_status;
 vi.spyOn(api,'ranking').mockResolvedValue(data);app('/jobs/j/ranking');
 expect(await screen.findByText('Chờ cập nhật')).toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'Chạy lại xử lý CV'})).not.toBeInTheDocument();
});
