import {render,screen,fireEvent,within} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {CompanyEmailAction,CompanyCode} from '../components/CompanyActions';
import {buildCompanyApprovalEmail} from '../lib/companyApprovalEmail';
import {api} from '../api/services';
import {app} from './helpers';
import {user} from './fixtures';

const company={id:'0123456789abcdef01234567',name:'Công ty A & B',tax_number:'0012345678',contact_name:'Nguyễn Văn An',contact_email:'hr@example.test',company_code:'48273165',website:'https://example.test',industry:'Tài chính',company_size:'51-200',contact_position:'HR Manager',registration_status:'APPROVED',address:'123 Đường A',registration_note:'Tuyển dụng',receipt_hash:'SECRET_HASH',receipt:'SECRET_TOKEN'};
it('builds a fully encoded approval email from safe business fields and runtime origin',()=>{
 const email=buildCompanyApprovalEmail(company,'https://cv.example.test');
 expect(email!.body).toContain('Thông tin đăng ký được gửi tới:\ncvmatcher.hang@gmail.com');
 expect(email!.subject).toBe('[CV Match] Đăng ký công ty đã được phê duyệt – Công ty A & B');
 const url=new URL(email!.href);
 expect(decodeURIComponent(url.pathname)).toBe('hr@example.test');
 expect(url.searchParams.get('subject')).toBe(email!.subject);
 expect(url.searchParams.get('body')).toBe(email!.body);
 for(const text of [company.name,company.tax_number,company.company_code,company.contact_name,company.industry,company.website,'https://cv.example.test/register','Đã phê duyệt','chỉ chia sẻ','Ban quản trị'])expect(email!.body).toContain(text);
 for(const text of [company.id,'SECRET_HASH','SECRET_TOKEN','receipt_hash','localhost','password'])expect(email!.body).not.toContain(text);
});
it('uses honest fallbacks for legacy company information',()=>{
 const email=buildCompanyApprovalEmail({id:'old',name:'Legacy',contact_email:'hr@example.test',company_code:'12345678'},'https://cv.example.test');
 expect(email!.body).toContain('Chưa cung cấp');
 expect(email!.body).toContain('đại diện công ty');
});
it.each([undefined,'','bad email','a@example.test\nBcc:evil@example.test'])('disables unusable email %s',contact_email=>{
 render(<CompanyEmailAction company={{...company,contact_email}}/>);
 expect(screen.getByRole('button',{name:'Gửi email cho Công ty A & B'})).toBeDisabled();
 expect(document.querySelector('a[href^="mailto:"]')).toBeNull();
});
it('does not create an approval email before code issuance',()=>{
 render(<CompanyEmailAction company={{...company,company_code:null}}/>);
 expect(screen.getByRole('button',{name:/Gửi email/})).toBeDisabled();
 expect(buildCompanyApprovalEmail({...company,company_code:'CVM-48273165'},'https://cv.example.test')).toBeNull();
});
it('copies the raw eight digits and reports clipboard success',async()=>{
 const copy=vi.fn().mockResolvedValue(undefined);
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:copy}});
 render(<CompanyCode code="48273165"/>);
 fireEvent.click(screen.getByRole('button',{name:'Sao chép mã công ty'}));
 expect(copy).toHaveBeenCalledWith('48273165');
 expect(await screen.findByRole('status')).toHaveTextContent('Đã sao chép mã công ty');
});
it('company review groups all fields and keeps a small email action beside the address',async()=>{
 vi.spyOn(api,'admin').mockResolvedValue([company]);
 app('/admin/companies',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Xem chi tiết Công ty A & B'}));
 const detail=await screen.findByRole('dialog',{name:company.name});
 for(const title of ['Thông tin doanh nghiệp','Người đại diện công ty','Thông tin đăng ký'])expect(within(detail).getByRole('heading',{name:title})).toBeInTheDocument();
 for(const text of ['HR Manager','51–200 nhân viên','123 Đường A','https://example.test'])expect(within(detail).getByText(text)).toBeInTheDocument();
 expect(within(detail).getByRole('link',{name:`Gửi email cho ${company.name}`})).toHaveAttribute('title','Gửi email');
});
it('requires a nonblank address before submitting a new registration',()=>{
 const submit=vi.spyOn(api,'requestCompany');
 app('/company-registration',null);
 for(const [label,value] of Object.entries({'Tên công ty':'Acme','Mã số thuế':'123','Địa chỉ công ty':'   ','Họ và tên':'An','Email liên hệ':'hr@example.test','Số điện thoại':'123'}))fireEvent.change(screen.getByLabelText(label),{target:{value}});
 fireEvent.submit(screen.getByRole('button',{name:'Gửi yêu cầu đăng ký'}).closest('form')!);
 expect(submit).not.toHaveBeenCalled();
 expect(screen.getByLabelText('Địa chỉ công ty')).toBeInvalid();
});
