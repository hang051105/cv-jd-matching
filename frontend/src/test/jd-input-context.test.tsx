import {screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import {app} from './helpers';
import {job,version} from './fixtures';

it('full JD text always uses AUTO and preserves literal source through review/save',async()=>{
 vi.spyOn(api,'createJob').mockResolvedValue(job);
 vi.spyOn(api,'version').mockResolvedValue(version);
 const preview=vi.spyOn(api,'previewJD').mockResolvedValue({...version,taxonomy_version:'1.0.0'});
 const save=vi.spyOn(api,'savePreview').mockResolvedValue(version);
 app('/jobs/new');
 fireEvent.change(await screen.findByLabelText('Tên vị trí tuyển dụng'),{target:{value:'Backend'}});
 expect(screen.queryByLabelText('Phạm vi nội dung JD')).not.toBeInTheDocument();
 const literal='Python và SQL';
 fireEvent.change(screen.getByLabelText('Nội dung JD'),{target:{value:literal}});
 fireEvent.click(screen.getByRole('button',{name:'Phân tích yêu cầu JD'}));
 await screen.findByRole('button',{name:'Lưu'});
 expect(preview).toHaveBeenCalledWith(expect.objectContaining({raw_jd_text:literal,input_context:'AUTO'}));
 fireEvent.click(screen.getByRole('button',{name:'Lưu'}));
 await waitFor(()=>expect(save).toHaveBeenCalledWith(job.id,expect.objectContaining({raw_jd_text:literal,input_context:'AUTO',taxonomy_version:'1.0.0'})));
});

it('full JD file always uses AUTO through preview, back and save',async()=>{
 vi.spyOn(api,'job').mockResolvedValue(job);
 vi.spyOn(api,'version').mockResolvedValue(version);
 const preview=vi.spyOn(api,'previewJD').mockResolvedValue({...version,taxonomy_version:'1.0.0'});
 const save=vi.spyOn(api,'savePreview').mockResolvedValue(version);
 app('/jobs/'+job.id+'/versions/new');
 await screen.findByRole('button',{name:'Tải file PDF/DOCX'});
 expect(screen.queryByLabelText('Phạm vi nội dung JD')).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Tải file PDF/DOCX'}));
 const file=new File(['synthetic docx'],'jd.docx');
 fireEvent.change(screen.getByLabelText('File JD (PDF / DOCX)'),{target:{files:[file]}});
 fireEvent.submit(screen.getByRole('button',{name:'Phân tích yêu cầu JD'}).closest('form')!);
 await screen.findByRole('button',{name:'Lưu'});
 const body=preview.mock.calls[0][0] as FormData;
 expect(body.get('input_context')).toBe('AUTO');expect(body.get('file')).toBe(file);
 fireEvent.click(screen.getByRole('button',{name:'Quay lại sửa nguồn JD'}));
 expect(screen.queryByRole('button',{name:'Lưu'})).not.toBeInTheDocument();

 fireEvent.submit(screen.getByRole('button',{name:'Phân tích yêu cầu JD'}).closest('form')!);
 await screen.findByRole('button',{name:'Lưu'});
 expect((preview.mock.calls[1][0] as FormData).get('input_context')).toBe('AUTO');
 fireEvent.click(screen.getByRole('button',{name:'Lưu'}));
 await waitFor(()=>expect(save).toHaveBeenCalled());
 const saved=save.mock.calls[0][1] as FormData;
 expect(saved.get('input_context')).toBe('AUTO');expect(saved.get('file')).toBe(file);
});
