import {screen,fireEvent,within,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import type {AdminResource,AdminRow} from '../api/types';
import {app} from './helpers';
import {user} from './fixtures';

const data:Partial<Record<AdminResource,AdminRow[]>>={
 companies:[{id:'company-object-id',name:'Đại Việt',company_code:'12345678',registration_status:'APPROVED'},{id:'pending-company',name:'An Bình',registration_status:'PENDING'}],
 jobs:[{id:'job-object-id',title:'Fullstack Developer',company_id:'company-object-id',status:'OPEN',active_version_id:'published-version'}],
 candidates:[{id:'candidate-object-id',full_name:'Nguyễn Minh',email:'minh@example.test',phone:'0901234567'}],
 applications:[{id:'application-object-id',job_id:'job-object-id',candidate_id:'candidate-object-id',current_submission_id:'submission-object-id',recruitment_status:'VIEWED',created_at:'2026-10-02T00:00:00Z'}],
};
function mockData(){vi.spyOn(api,'admin').mockImplementation(async(resource)=>data[resource]||[]);}
const actor={...user,role:'ADMIN' as const};

it('joins application names and searches company without exposing technical IDs',async()=>{
 mockData();app('/admin/applications',actor);
 const table=await screen.findByRole('table');
 expect(screen.queryByRole('combobox',{name:'Lần nộp'})).not.toBeInTheDocument();
 expect(within(table).queryByRole('columnheader',{name:'Lần nộp hoàn tất'})).not.toBeInTheDocument();
 expect(within(table).getByText('Nguyễn Minh')).toBeInTheDocument();
 expect(within(table).getByText('Fullstack Developer')).toBeInTheDocument();
 expect(within(table).queryByText(/object-id/)).not.toBeInTheDocument();
 fireEvent.change(screen.getByRole('searchbox',{name:'Tìm kiếm'}),{target:{value:'dai viet'}});
 expect(screen.getByRole('table')).toBeInTheDocument();
 fireEvent.change(screen.getByRole('searchbox',{name:'Tìm kiếm'}),{target:{value:'không tồn tại'}});
 expect(screen.queryByRole('table')).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Đặt lại'}));
 expect(screen.getByRole('table')).toBeInTheDocument();
});

it('filters companies by status and resets pagination and search',async()=>{
 mockData();app('/admin/companies',actor);await screen.findByRole('table');
 fireEvent.change(screen.getByRole('combobox',{name:'Trạng thái'}),{target:{value:'PENDING'}});
 expect(within(screen.getByRole('table')).getByText('An Bình')).toBeInTheDocument();
 expect(within(screen.getByRole('table')).queryByText('Đại Việt')).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Đặt lại'}));
 expect(within(screen.getByRole('table')).getByText('Đại Việt')).toBeInTheDocument();
});

it('shows candidate history with drilldowns into job and company from the application',async()=>{
 mockData();app('/admin/candidates?detail=candidate-object-id',actor);
 const detail=await screen.findByRole('dialog',{name:'Nguyễn Minh'});
 fireEvent.click(within(detail).getByRole('link',{name:/Fullstack Developer/}));
 const application=await screen.findByRole('dialog',{name:'Nguyễn Minh'});
 expect(within(application).getByRole('link',{name:'Việc làm · Fullstack Developer'})).toHaveAttribute('href','/admin/jobs?detail=job-object-id');
 expect(within(application).getByRole('link',{name:'Công ty · Đại Việt'})).toHaveAttribute('href','/admin/companies?detail=company-object-id');
 expect(within(application).queryByRole('button',{name:'Xem CV gốc'})).not.toBeInTheDocument();
 fireEvent.click(within(application).getByRole('button',{name:'Đóng'}));
 expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

it('loads every server page before filtering and paginates the filtered results',async()=>{
 const rows=Array.from({length:501},(_,i)=>({id:`c-${i}`,full_name:i===500?'Ứng viên cuối':'Ứng viên '+i,email:`person${i}@test.example`,created_at:'2026-10-01T00:00:00Z'}));
 const calls=vi.spyOn(api,'admin').mockImplementation(async(resource,offset=0)=>resource==='candidates'?rows.slice(offset,offset+500):[]);
 app('/admin/candidates',actor);await screen.findByRole('table');
 expect(calls).toHaveBeenCalledWith('candidates',500,500);
 expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(21);
 fireEvent.click(screen.getByRole('button',{name:'Sau'}));
 expect(screen.getByText('Trang 2 / 26')).toBeInTheDocument();
 fireEvent.change(screen.getByRole('searchbox',{name:'Tìm kiếm'}),{target:{value:'cuoi'}});
 expect(screen.getByText('Ứng viên cuối')).toBeInTheDocument();
 expect(screen.getByText('Trang 1 / 1')).toBeInTheDocument();
});

it('sorts candidates by name and filters application presence',async()=>{
 vi.spyOn(api,'admin').mockImplementation(async(resource)=>resource==='candidates'?[...data.candidates!,{id:'empty',full_name:'An',email:'an@test.example'}]:data[resource]||[]);
 app('/admin/candidates',actor);await screen.findByRole('table');
 fireEvent.change(screen.getByRole('combobox',{name:'Sắp xếp'}),{target:{value:'name'}});
 expect(within(screen.getByRole('table')).getAllByRole('row')[1]).toHaveTextContent('An');
 fireEvent.change(screen.getByRole('combobox',{name:'Lịch sử ứng tuyển'}),{target:{value:'without'}});
 expect(within(screen.getByRole('table')).queryByText('Nguyễn Minh')).not.toBeInTheDocument();
});

it('shows retry when the main list fails',async()=>{
 vi.spyOn(api,'admin').mockRejectedValue(new Error('offline'));
 app('/admin/jobs',actor);
 fireEvent.click(await screen.findByRole('button',{name:'Thử lại'}));
 await waitFor(()=>expect(api.admin).toHaveBeenCalledTimes(8));
});


it('preserves the main list when related company data fails',async()=>{
 vi.spyOn(api,'admin').mockImplementation(async(resource)=>{if(resource==='companies')throw new Error('offline');return data[resource]||[];});
 app('/admin/jobs',actor);
 expect(await screen.findByText('Fullstack Developer')).toBeInTheDocument();
 expect(screen.getByText(/Một số dữ liệu liên quan chưa tải được/)).toBeInTheDocument();
});
