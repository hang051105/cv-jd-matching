import {screen,fireEvent,waitFor,within} from '@testing-library/react';
import {afterEach,it,expect,vi} from 'vitest';
import {api} from '../api/services';
import {app} from './helpers';
import {user} from './fixtures';

afterEach(()=>{window.history.replaceState(null,'','/');vi.unstubAllEnvs();});
it('opens the process section from company registration',async()=>{
  const scroll=vi.fn();
  const original=HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView=scroll;
  try{
    app('/company-registration',null);
    expect(screen.queryByRole('link',{name:'Liên hệ'})).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('link',{name:'Cách hoạt động'}));
    await screen.findByRole('heading',{name:'Tuyển dụng rõ ràng hơn ở từng bước'});
    await waitFor(()=>expect(scroll).toHaveBeenCalled());
  }finally{HTMLElement.prototype.scrollIntoView=original;}
});
it('guest sees introduction, login, registration and configured admin email',async()=>{
  vi.stubEnv('VITE_ADMIN_CONTACT_EMAIL','admin@example.test');
  app('/',null);
  expect(await screen.findByRole('heading',{name:/Đọc đúng hồ sơ/})).toBeInTheDocument();
  expect(screen.getAllByRole('link',{name:'Đăng nhập'})[0]).toHaveAttribute('href','/login');
  expect(screen.getByRole('link',{name:'Đăng ký'})).toHaveAttribute('href','/register');
  expect(screen.getByRole('link',{name:'admin@example.test'})).toHaveAttribute('href','mailto:admin@example.test');
});
it('submits company request then displays code only after approval',async()=>{
  const receipt='a'.repeat(43);
  const submit=vi.spyOn(api,'requestCompany').mockResolvedValue({status:'PENDING',receipt});
  const status=vi.spyOn(api,'companyRegistrationStatus').mockResolvedValue({status:'PENDING',company_code:null});
  app('/company-registration',null);
  for(const [label,value] of Object.entries({'Tên công ty':'Acme','Mã số thuế':'0012345678','Địa chỉ công ty':'123 Đường A','Họ và tên':'An','Email liên hệ':'a@b.test','Số điện thoại':'0901234567'}))fireEvent.change(screen.getByLabelText(label),{target:{value}});
  fireEvent.change(screen.getByLabelText('Website'),{target:{value:'https://acme.test'}});
  fireEvent.change(screen.getByLabelText('Lĩnh vực'),{target:{value:'Tài chính'}});
  fireEvent.change(screen.getByLabelText('Quy mô'),{target:{value:'51-200'}});
  fireEvent.change(screen.getByLabelText('Chức vụ'),{target:{value:'HR Manager'}});
  expect(screen.getByLabelText('Địa chỉ công ty')).toBeRequired();
  fireEvent.click(screen.getByRole('button',{name:'Gửi yêu cầu đăng ký'}));
  await screen.findByLabelText('Liên kết theo dõi riêng');
  expect(submit).toHaveBeenCalledWith(expect.objectContaining({name:'Acme',tax_number:'0012345678',address:'123 Đường A',contact_email:'a@b.test',website:'https://acme.test',industry:'Tài chính',company_size:'51-200',contact_position:'HR Manager'}));
  await waitFor(()=>expect(status).toHaveBeenCalledWith(receipt));
  status.mockResolvedValue({status:'APPROVED',company_code:'12345678'});
  fireEvent.click(screen.getByRole('button',{name:'Kiểm tra trạng thái'}));
  expect(await screen.findByText('12345678')).toBeInTheDocument();
  expect(screen.getByRole('link',{name:'Đăng ký thành viên'})).toHaveAttribute('href','/register');
});
it('admin confirms company approval before issuing code',async()=>{
  const row={id:'company1',name:'Acme',registration_status:'PENDING',company_code:null,contact_email:'hr@acme.test',contact_name:'An',tax_number:'0012345678'};
  vi.spyOn(api,'admin').mockResolvedValue([row]);
  const approve=vi.spyOn(api,'approveCompany').mockResolvedValue({...row,company_code:'12345678',registration_status:'APPROVED'});
  app('/admin/companies',{...user,role:'ADMIN'});
  fireEvent.click(await screen.findByRole('button',{name:'Duyệt công ty'}));
  expect(approve).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Xác nhận thao tác'}));
  await waitFor(()=>expect(approve).toHaveBeenCalledWith('company1'));
  const modal=await screen.findByRole('dialog',{name:'Đã phê duyệt công ty'});
  expect(within(modal).getByText('12345678')).toBeInTheDocument();
  expect(within(modal).getByRole('button',{name:'Sao chép mã công ty'})).toBeInTheDocument();
  expect(within(modal).getByRole('link',{name:'Gửi email cho Acme'})).toHaveAttribute('title','Gửi email phê duyệt');
  expect(within(modal).queryByText('Soạn email thông báo')).not.toBeInTheDocument();
});
it.each(['ADMIN','RECRUITER'] as const)('%s can edit own profile without role/company mutation',async role=>{
  const save=vi.spyOn(api,'updateProfile').mockResolvedValue({...user,name:'Tên mới',role});
  app('/profile',{...user,role});
  expect(await screen.findByLabelText('Mật khẩu hiện tại')).toHaveValue('');
  expect(screen.getByLabelText('Mật khẩu hiện tại')).toHaveAttribute('readonly');
  expect(screen.queryByRole('link',{name:'Hồ sơ cá nhân'})).not.toBeInTheDocument();
  expect(screen.queryByRole('link',{name:'Trang giới thiệu'})).not.toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText('Họ tên'),{target:{value:'Tên mới'}});
  fireEvent.click(screen.getByRole('button',{name:'Lưu hồ sơ'}));
  await waitFor(()=>expect(save).toHaveBeenCalledWith({name:'Tên mới',email:user.email}));
});

