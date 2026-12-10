import {screen,fireEvent,waitFor} from '@testing-library/react';import {describe,it,expect,vi} from 'vitest';import {api} from '../api/services';import {ApiError,TOKEN_KEY} from '../api/client';import {app} from './helpers';import {user} from './fixtures';
describe('session and permissions',()=>{
  it('redirects protected route and logs in using verified me response',async()=>{app('/jobs',null);expect(await screen.findByRole('heading',{name:/Chào mừng trở lại/})).toBeInTheDocument();vi.spyOn(api,'login').mockResolvedValue({access_token:'new-token'});vi.spyOn(api,'me').mockResolvedValue(user);fireEvent.change(screen.getByLabelText('Email'),{target:{value:user.email}});fireEvent.change(screen.getByLabelText('Mật khẩu'),{target:{value:'not-a-real-password'}});fireEvent.click(screen.getByRole('button',{name:'Đăng nhập'}));expect(await screen.findByRole('heading',{name:'Tuyển dụng'})).toBeInTheDocument();expect(api.me).toHaveBeenCalledWith('new-token');expect(sessionStorage.getItem(TOKEN_KEY)).toBe('new-token');});
  it('shows invalid credentials safely',async()=>{vi.spyOn(api,'login').mockRejectedValue(new ApiError(401,'INVALID_CREDENTIALS'));app('/login',null);fireEvent.change(screen.getByLabelText('Email'),{target:{value:'a@b.test'}});fireEvent.change(screen.getByLabelText('Mật khẩu'),{target:{value:'x'}});fireEvent.click(screen.getByRole('button',{name:'Đăng nhập'}));expect(await screen.findByRole('alert')).toHaveTextContent('Email hoặc mật khẩu không đúng');});
  it('restores a session then logs out',async()=>{app('/jobs');expect(await screen.findByText(user.name)).toBeInTheDocument();fireEvent.click(screen.getByRole('button',{name:'Đăng xuất'}));expect(await screen.findByRole('heading',{name:/Chào mừng trở lại/})).toBeInTheDocument();expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();});
  it('blocks recruiter admin page',async()=>{app('/admin');expect(await screen.findByRole('heading',{name:'Không có quyền truy cập'})).toBeInTheDocument();});
  it('allows ADMIN shell',async()=>{vi.spyOn(api,'dashboard').mockResolvedValue({companies:[],totals:{companies:0,jobs:0,open_jobs:0,recruiters:0,pending_recruiters:0}});app('/admin',{...user,role:'ADMIN'});expect(await screen.findByRole('heading',{name:'Tổng quan hệ thống'})).toBeInTheDocument();});
  it('clears visible session on unauthorized notification',async()=>{app('/jobs');await screen.findByText(user.name);sessionStorage.removeItem(TOKEN_KEY);window.dispatchEvent(new Event('cvjd:unauthorized'));await waitFor(()=>expect(screen.getByRole('heading',{name:/Chào mừng trở lại/})).toBeInTheDocument());});
  it('registers pending recruiter without login or privileged fields',async()=>{const register=vi.spyOn(api,'register').mockResolvedValue({...user,account_status:'PENDING'});app('/register',null);for(const [label,value] of Object.entries({'Họ tên':'Test','Mã công ty':'12345678','Email':'test@example.test','Mật khẩu':'test-password'}))fireEvent.change(screen.getByLabelText(label),{target:{value}});fireEvent.click(screen.getByRole('button',{name:'Gửi đăng ký'}));expect(await screen.findByRole('status')).toHaveTextContent('chờ người quản lý công ty');expect(Object.keys(register.mock.calls[0][0]).sort()).toEqual(['company_code','email','name','password']);expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();});
});

it('admin cannot enter recruiter job workspace',async()=>{app('/jobs',{...user,role:'ADMIN',company_id:null});expect(await screen.findByRole('heading',{name:'Không có quyền truy cập'})).toBeInTheDocument();expect(screen.queryByRole('link',{name:'Tuyển dụng'})).not.toBeInTheDocument();});

it('preserves password-change notice when the protected route redirects to login',async()=>{
 sessionStorage.setItem('cvjd.authNotice','Đã đổi mật khẩu. Vui lòng đăng nhập lại.');
 app('/profile',null);
 expect(await screen.findByText('Đã đổi mật khẩu. Vui lòng đăng nhập lại.')).toBeInTheDocument();
 expect(sessionStorage.getItem('cvjd.authNotice')).toBeNull();
 vi.spyOn(api,'login').mockResolvedValue({access_token:'new-token'});vi.spyOn(api,'me').mockResolvedValue(user);
 fireEvent.change(screen.getByLabelText('Email'),{target:{value:user.email}});
 fireEvent.change(screen.getByLabelText('Mật khẩu'),{target:{value:'new-password'}});
 fireEvent.click(screen.getByRole('button',{name:'Đăng nhập'}));
 expect(await screen.findByRole('heading',{name:'Tuyển dụng'})).toBeInTheDocument();
});



