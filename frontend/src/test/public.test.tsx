import {screen,fireEvent} from '@testing-library/react';import {it,expect,vi} from 'vitest';import {api} from '../api/services';import {ApiError} from '../api/client';import {app} from './helpers';
import userEvent from '@testing-library/user-event';
const publicJob={title:'Backend',slug:'backend',description:'Mô tả công việc\nYêu cầu'};
function fill(){for(const [label,value] of Object.entries({'Họ tên':'Ứng viên','Email':'a@b.test','Số điện thoại':'0900','Địa chỉ':'Hà Nội'}))fireEvent.change(screen.getByLabelText(label),{target:{value}});}
it('renders exactly five required fields and submits PDF multipart with receipt only',async()=>{vi.spyOn(api,'publicJob').mockResolvedValue(publicJob);const submit=vi.spyOn(api,'apply').mockResolvedValue({status:'SUBMITTED',receipt:'receipt-1',update_token:'u'.repeat(43),tracking_token:'t'.repeat(43)});app('/apply/backend',null);await screen.findByRole('heading',{name:'Thông tin ứng tuyển'});fill();const input=screen.getByLabelText('File CV (PDF)');await userEvent.upload(input,new File(['%PDF'],'cv.pdf',{type:'application/pdf'}));
  expect(document.querySelectorAll('form [required]')).toHaveLength(5);fireEvent.submit(screen.getByRole('button',{name:'Gửi hồ sơ'}).closest('form')!);expect(await screen.findByRole('status')).toHaveTextContent('receipt-1');expect([...submit.mock.calls[0][1].keys()].sort()).toEqual(['address','cv','email','full_name','phone']);expect(screen.queryByText(/Final Score|Xếp hạng|Mật khẩu/)).not.toBeInTheDocument();});
it('rejects a non-PDF before the API',async()=>{vi.spyOn(api,'publicJob').mockResolvedValue(publicJob);const submit=vi.spyOn(api,'apply');app('/apply/backend',null);await screen.findByRole('heading',{name:'Thông tin ứng tuyển'});fill();await userEvent.setup({applyAccept:false}).upload(screen.getByLabelText('File CV (PDF)'),new File(['docx'],'cv.docx',{type:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}));fireEvent.submit(screen.getByRole('button',{name:'Gửi hồ sơ'}).closest('form')!);expect(await screen.findByRole('alert')).toHaveTextContent('PDF');expect(submit).not.toHaveBeenCalled();});
it('shows unavailable job instead of form on 404',async()=>{vi.spyOn(api,'publicJob').mockRejectedValue(new ApiError(404,'JOB_NOT_AVAILABLE'));app('/apply/absent',null);expect(await screen.findByRole('heading',{name:'Tin tuyển dụng chưa khả dụng'})).toBeInTheDocument();expect(screen.queryByLabelText('File CV (PDF)')).not.toBeInTheDocument();});
it('renders backend validation error after valid PDF form and keeps inputs',async()=>{vi.spyOn(api,'publicJob').mockResolvedValue(publicJob);vi.spyOn(api,'apply').mockRejectedValue(new ApiError(422,'INVALID_FILE'));app('/apply/backend',null);await screen.findByLabelText('Họ tên');fill();await userEvent.upload(screen.getByLabelText('File CV (PDF)'),new File(['%PDF'],'cv.pdf',{type:'application/pdf'}));fireEvent.submit(screen.getByRole('button',{name:'Gửi hồ sơ'}).closest('form')!);expect(await screen.findByRole('alert')).toHaveTextContent('Dữ liệu chưa hợp lệ');expect(screen.getByLabelText('Họ tên')).toHaveValue('Ứng viên');});



it('renders structured source sections, required/preferred and progressive disclosure',async()=>{
 vi.spyOn(api,'publicJob').mockResolvedValue({...publicJob,company_name:'Công ty An Bình',metadata:[{label:'Kinh nghiệm',value:'Từ 2 năm'}],sections:[
  {kind:'description',items:Array.from({length:8},(_,i)=>({text:`Nhiệm vụ ${i}`}))},
  {kind:'requirements',items:[{text:'Yêu cầu quan trọng',requiredness:'REQUIRED'},{text:'Ưu tiên Docker',requiredness:'PREFERRED'}]},
  {kind:'benefits',items:[{text:'Bảo hiểm theo chính sách'}]},
  {kind:'information',items:[{text:'Hà Nội - Thứ 2 đến Thứ 6'}]},
 ]});
 app('/apply/backend',null);
 await screen.findByRole('heading',{name:'Yêu cầu ứng viên'});
 expect(screen.getByRole('heading',{name:'Bắt buộc'})).toBeInTheDocument();expect(screen.getByRole('heading',{name:'Ưu tiên'})).toBeInTheDocument();
 expect(screen.getByText('Công ty An Bình')).toBeInTheDocument();expect(screen.getByRole('heading',{name:'Quyền lợi'})).toBeInTheDocument();
 expect(screen.queryByText('Nhiệm vụ 7')).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Xem thêm (2)'}));
 expect(screen.getByText('Nhiệm vụ 7')).toBeInTheDocument();expect(screen.getByRole('button',{name:'Thu gọn'})).toHaveAttribute('aria-expanded','true');
});
it('keeps raw-only JD in a collapsed accessible fallback and does not invent metadata',async()=>{
 vi.spyOn(api,'publicJob').mockResolvedValue(publicJob);app('/apply/backend',null);
 await screen.findByText('Thông tin đầy đủ');
 expect(document.querySelector('.public-full-jd')).not.toHaveAttribute('open');
 expect(document.querySelector('.public-source-text')).toHaveTextContent('Mô tả công việc Yêu cầu');
 expect(screen.queryByText('Thông tin chính')).not.toBeInTheDocument();
});
it('removes a selected file without clearing contact information',async()=>{
 vi.spyOn(api,'publicJob').mockResolvedValue(publicJob);app('/apply/backend',null);await screen.findByLabelText('Họ tên');fill();
 await userEvent.upload(screen.getByLabelText('File CV (PDF)'),new File(['%PDF'],'cv.pdf',{type:'application/pdf'}));
 expect(screen.getByText('cv.pdf')).toBeInTheDocument();fireEvent.click(screen.getByRole('button',{name:'Xóa tệp'}));
 expect(screen.queryByText('cv.pdf')).not.toBeInTheDocument();expect(screen.getByLabelText('Họ tên')).toHaveValue('Ứng viên');
});
