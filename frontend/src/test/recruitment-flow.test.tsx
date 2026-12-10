import {act,renderHook,screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {useLoad} from '../hooks';
import {api} from '../api/services';
import {app} from './helpers';

it('polls extraction until ready, then stops and cleans up',async()=>{
  vi.useFakeTimers();
  try{
    const loader=vi.fn().mockResolvedValueOnce({status:'EXTRACTING'}).mockResolvedValue({status:'NEEDS_REVIEW'});
    const hook=renderHook(()=>useLoad<{status:string}>(loader,'v',r=>r.status==='EXTRACTING'));
    await act(async()=>{});
    expect(loader).toHaveBeenCalledTimes(1);
    await act(async()=>{await vi.advanceTimersByTimeAsync(2500);});
    expect(hook.result.current.data?.status).toBe('NEEDS_REVIEW');
    await act(async()=>{await vi.advanceTimersByTimeAsync(10000);});
    expect(loader).toHaveBeenCalledTimes(2);
    hook.unmount();
  }finally{vi.useRealTimers();}
});
it('opening NEW profile marks viewed; choosing interview is explicit',async()=>{
  vi.spyOn(api,'detail').mockResolvedValue({recruitment_status:'NEW',candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:null,diagnostics:[]});
  const status=vi.spyOn(api,'recruitmentStatus').mockResolvedValueOnce({recruitment_status:'VIEWED'}).mockResolvedValue({recruitment_status:'INTERVIEW'});
  app('/jobs/j/applications/a');
  await waitFor(()=>expect(status).toHaveBeenCalledWith('a','VIEWED',true));
  await waitFor(()=>expect(screen.getByLabelText('Tiến trình hồ sơ')).toHaveValue('VIEWED'));
  fireEvent.change(screen.getByLabelText('Tiến trình hồ sơ'),{target:{value:'INTERVIEW'}});
  await waitFor(()=>expect(status).toHaveBeenCalledWith('a','INTERVIEW'));
  await waitFor(()=>expect(screen.getByLabelText('Tiến trình hồ sơ')).toHaveValue('INTERVIEW'));
});

