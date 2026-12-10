import {screen,fireEvent,within} from '@testing-library/react';import {it,expect,vi} from 'vitest';import {api} from '../api/services';import {app} from './helpers';import {user} from './fixtures';
it('offers icon-only approval email without SMS actions',async()=>{
  vi.spyOn(api,'admin').mockResolvedValue([{id:'c',name:'Acme',company_code:'12345678',registration_status:'APPROVED',contact_email:'contact@example.test',contact_phone:'0901234567'}]);
  app('/admin/companies',{...user,role:'ADMIN'});
  const email=await screen.findByRole('link',{name:'Gửi email cho Acme'});
  expect(email).toHaveAttribute('title','Gửi email');
  expect(email).toHaveTextContent('');
  expect(decodeURIComponent(email.getAttribute('href')!)).toContain('12345678');
  expect(document.querySelector('a[href^="sms:"]')).toBeNull();
  expect(screen.queryByText(/Soạn email|Soạn tin nhắn|Nhắn tin/)).not.toBeInTheDocument();
  expect(screen.queryByRole('button',{name:'Duyệt công ty'})).not.toBeInTheDocument();
});
it('company page reviews registrations instead of creating companies',async()=>{vi.spyOn(api,'admin').mockResolvedValue([{id:'company1',name:'Công ty test',registration_status:'PENDING'}]);app('/admin/companies',{...user,role:'ADMIN'});await screen.findByText('Công ty test');expect(screen.queryByRole('button',{name:'Tạo công ty'})).not.toBeInTheDocument();expect(screen.getByRole('button',{name:'Duyệt công ty'})).toBeInTheDocument();expect(screen.getByRole('link',{name:'Nhà tuyển dụng'})).toHaveAttribute('href','/admin/recruiters');expect(screen.queryByRole('link',{name:'Hồ sơ cá nhân'})).not.toBeInTheDocument();expect(screen.queryByRole('link',{name:'Trang giới thiệu'})).not.toBeInTheDocument();});
it('cannot approve recruiters but can disable with confirmation',async()=>{let state:'PENDING'|'APPROVED'|'DISABLED'='PENDING';vi.spyOn(api,'admin').mockImplementation(async()=>[{id:'recruiter1',name:'A',email:'a@b.test',account_status:state}]);const mutate=vi.spyOn(api,'recruiter').mockImplementation(async(_id,action)=>{state=action==='approve'?'APPROVED':'DISABLED';return {id:'recruiter1',account_status:state};});app('/admin/recruiters',{...user,role:'ADMIN'});await screen.findByText('Chờ duyệt',{selector:'.badge'});expect(screen.queryByRole('button',{name:'Phê duyệt'})).not.toBeInTheDocument();fireEvent.click(screen.getByRole('button',{name:'Vô hiệu hóa'}));fireEvent.click(screen.getByRole('button',{name:'Xác nhận thao tác'}));await screen.findByText('Đã vô hiệu hóa',{selector:'.badge'});expect(mutate.mock.calls.map(c=>c[1])).toEqual(['disable']);});
it.each(['candidates','applications'])('admin %s resource is read only',async resource=>{vi.spyOn(api,'admin').mockResolvedValue([]);app(`/admin/${resource}`,{...user,role:'ADMIN'});await screen.findByRole('searchbox',{name:'Tìm kiếm'});expect(screen.queryByRole('button',{name:/Xóa|Sửa|Tạo|Publish/})).not.toBeInTheDocument();});
it('admin job list has no editing or deletion actions',async()=>{
  vi.spyOn(api,'admin').mockResolvedValue([{id:'job1',title:'Backend',company_id:'company1',status:'OPEN'}]);
  app('/admin/jobs',{...user,role:'ADMIN'});
  await screen.findByText('Backend');
  expect(screen.queryByRole('link',{name:'Backend'})).not.toBeInTheDocument();
  expect(screen.queryByRole('button',{name:/Xóa|Sửa|Tạo/})).not.toBeInTheDocument();
});
it('admin dashboard displays real per-company totals',async()=>{
  vi.spyOn(api,'dashboard').mockResolvedValue({totals:{companies:1,jobs:3,open_jobs:2,recruiters:4,pending_recruiters:1},companies:[{company_id:'c',company_name:'Công ty A',company_code:'12345678',jobs:3,open_jobs:2,recruiters:4,pending_recruiters:1}]});
  app('/admin',{...user,role:'ADMIN'});
  expect(await screen.findByText('Công ty A')).toBeInTheDocument();
  expect(screen.getByText(/12345678/)).toBeInTheDocument();
  expect(screen.queryByRole('table')).not.toBeInTheDocument();
  expect(screen.getByRole('link',{name:'Ứng viên & CV'})).toBeInTheDocument();
});

it('shows pending registration actions using registration status rather than recruiter counts',async()=>{
 vi.spyOn(api,'dashboard').mockResolvedValue({totals:{companies:2,jobs:0,open_jobs:0,recruiters:2,pending_recruiters:2},companies:[{company_id:'pending',company_name:'Đang chờ',company_code:null,registration_status:'PENDING',jobs:0,open_jobs:0,recruiters:0,pending_recruiters:0},{company_id:'approved',company_name:'Đã duyệt A',company_code:'12345678',registration_status:'APPROVED',jobs:0,open_jobs:0,recruiters:2,pending_recruiters:2}]});
 app('/admin',{...user,role:'ADMIN'});
 expect(await screen.findByRole('link',{name:'Xem Đang chờ'})).toHaveAttribute('href','/admin/companies?detail=pending');
 expect(screen.queryByRole('link',{name:'Xem Đã duyệt A'})).not.toBeInTheDocument();
 expect(screen.getByRole('progressbar',{name:'Tỷ lệ đã duyệt'})).toHaveAttribute('value','50');
});
it('keeps both lists accessible through the merged candidate menu',async()=>{
 vi.spyOn(api,'admin').mockResolvedValue([]);app('/admin/applications',{...user,role:'ADMIN'});
 await screen.findByRole('searchbox',{name:'Tìm kiếm'});
 expect(screen.getByRole('link',{name:'Ứng viên & CV'})).toHaveClass('active');
 expect(screen.getByRole('link',{name:'Ứng viên'})).toHaveAttribute('href','/admin/candidates');
 expect(screen.getByRole('link',{name:'Hồ sơ ứng tuyển'})).toHaveAttribute('aria-current','page');
});
it('counts rejected registrations separately in the registration status widget',async()=>{
 const row=(id:string,status:string)=>({company_id:id,company_name:`Công ty ${id}`,company_code:status==='APPROVED'?'1234567'+id.length:null,registration_status:status,jobs:0,open_jobs:0,recruiters:0,pending_recruiters:0});
 vi.spyOn(api,'dashboard').mockResolvedValue({totals:{companies:4,jobs:0,open_jobs:0,recruiters:0,pending_recruiters:0},companies:[row('a','APPROVED'),row('bb','APPROVED'),row('p','PENDING'),row('r','REJECTED')]});
 app('/admin',{...user,role:'ADMIN'});
 expect(await screen.findByRole('progressbar',{name:'Từ chối'})).toHaveAttribute('value','1');
 expect(screen.getByRole('progressbar',{name:'Chờ duyệt'})).toHaveAttribute('value','1');
 expect(screen.getByRole('progressbar',{name:'Đã duyệt'})).toHaveAttribute('value','2');
 expect(screen.getByRole('progressbar',{name:'Tỷ lệ đã duyệt'})).toHaveAttribute('value','50');
 expect(screen.queryByRole('link',{name:'Xem Công ty r'})).not.toBeInTheDocument();
 expect(screen.getByRole('progressbar',{name:'Tin tuyển dụng Công ty a'})).toBeInTheDocument();
 expect(screen.getByRole('progressbar',{name:'Tin tuyển dụng Công ty bb'})).toBeInTheDocument();
 expect(screen.queryByRole('progressbar',{name:'Tin tuyển dụng Công ty p'})).not.toBeInTheDocument();
 expect(screen.queryByRole('progressbar',{name:'Tin tuyển dụng Công ty r'})).not.toBeInTheDocument();
});
it.each([['PENDING',false],['REJECTED',false],['APPROVED',true]] as const)('company detail for %s registration shows related data only when approved and no technical box',async(status,hasLinks)=>{
 vi.spyOn(api,'admin').mockResolvedValue([{id:'c1',name:'Công ty X',registration_status:status,company_code:status==='APPROVED'?'12345678':null}]);
 app('/admin/companies',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Xem chi tiết Công ty X'}));
 const detail=await screen.findByRole('dialog',{name:'Công ty X'});
 expect(within(detail).queryByRole('heading',{name:'Dữ liệu liên quan'})!==null).toBe(hasLinks);
 expect(within(detail).queryByRole('link',{name:'Chuyển quyền quản lý'})!==null).toBe(hasLinks);
 expect(within(detail).queryByText('Thông tin kỹ thuật')).not.toBeInTheDocument();
 expect(within(detail).queryByRole('button',{name:'Sao chép ID'})).not.toBeInTheDocument();
});
