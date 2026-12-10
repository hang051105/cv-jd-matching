import {screen,fireEvent,waitFor,within} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import {app} from './helpers';
import {user} from './fixtures';

it('manager approves members and transfers using the displayed manager pointer',async()=>{
 vi.spyOn(api,'companyInfo').mockResolvedValue({id:user.company_id!,name:'Company',primary_recruiter_id:user.id});
 vi.spyOn(api,'members').mockResolvedValue([{...user,id:'member',name:'Member',account_status:'PENDING'},
  {...user,id:'target',name:'Target',account_status:'APPROVED'}]);
 const approve=vi.spyOn(api,'memberStatus').mockResolvedValue({...user,id:'member'});
 const transfer=vi.spyOn(api,'transferManager').mockResolvedValue({primary_recruiter_id:'target'});
 app('/members',{...user,is_primary_recruiter:true});
 fireEvent.click(await screen.findByRole('button',{name:'Phê duyệt'}));
 fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button',{name:'Xác nhận thao tác'}));
 await waitFor(()=>expect(approve).toHaveBeenCalledWith(user.company_id,'member','APPROVED'));
 fireEvent.click(await screen.findByRole('button',{name:'Chuyển quyền quản lý'}));
 fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button',{name:'Xác nhận thao tác'}));
 await waitFor(()=>expect(transfer).toHaveBeenCalledWith(user.company_id,'target',user.id));
});

it('temporary account cannot open job workspace before changing password',async()=>{
 app('/jobs',{...user,must_change_password:true,is_primary_recruiter:true});
 expect(await screen.findByText('Bạn phải đổi mật khẩu tạm trước khi sử dụng hệ thống.')).toBeInTheDocument();
 expect(screen.queryByRole('link',{name:'Tạo vị trí mới'})).not.toBeInTheDocument();
 expect(screen.getByLabelText('Mật khẩu mới')).toBeRequired();
});

it('ADMIN can transfer but cannot approve company members',async()=>{
 vi.spyOn(api,'companyInfo').mockResolvedValue({id:'company',name:'Company',primary_recruiter_id:null});
 vi.spyOn(api,'members').mockResolvedValue([{...user,id:'member',name:'Member',account_status:'PENDING'},
  {...user,id:'target',name:'Target',account_status:'APPROVED'}]);
 app('/admin/companies/company/members',{...user,role:'ADMIN'});
 expect(await screen.findByRole('button',{name:'Chỉ định quản lý'})).toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'Phê duyệt'})).not.toBeInTheDocument();
});
