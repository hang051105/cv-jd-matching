import {screen,fireEvent,waitFor} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {taxonomyApi} from '../api/taxonomy';
import {app} from './helpers';import {user} from './fixtures';
const published={version:'1.0.0',status:'PUBLISHED',is_default:true,concept_count:1};
const draft={version:'1.1.0',status:'DRAFT',base_version:'1.0.0',concept_count:1};
const concept={concept_id:'skill_python',entity_type:'TECHNICAL_SKILL',canonical:'Python',aliases:['Py'],group:null,review:{status:'ACCEPT'}};

it('opens add form in a dialog, blocks existing aliases and saves ACCEPT',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 const save=vi.spyOn(taxonomyApi,'save').mockResolvedValue({});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Thêm khái niệm'}, {timeout:5000}));
 expect(screen.getByRole('dialog',{name:'Thêm thuật ngữ'})).toBeInTheDocument();
 expect(screen.queryByLabelText('Trạng thái duyệt')).not.toBeInTheDocument();
 fireEvent.change(screen.getByLabelText('Tên chuẩn'),{target:{value:' PY '}});
 expect(screen.getByRole('alert')).toHaveTextContent('Python');
 expect(screen.getByRole('button',{name:'Lưu khái niệm'})).toBeDisabled();
 fireEvent.change(screen.getByLabelText('Tên chuẩn'),{target:{value:'Docker'}});
 fireEvent.click(screen.getByRole('button',{name:'Lưu khái niệm'}));
 await waitFor(()=>expect(save).toHaveBeenCalledWith('1.1.0',expect.objectContaining({canonical:'Docker',review_status:'ACCEPT'}),undefined));
});

it('discard deletes the draft and closes its open snapshot',async()=>{
 const overview=vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 const mutate=vi.spyOn(taxonomyApi,'action').mockImplementation(async()=>{overview.mockResolvedValue({default:published,draft:null,history:[published]});return {};});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Mở bản nháp'}));
 await screen.findByRole('button',{name:'Sửa Python'});
 fireEvent.click(screen.getByRole('button',{name:'Hủy bản nháp'}));
 fireEvent.click(screen.getByRole('button',{name:'Xác nhận thao tác'}));
 await waitFor(()=>expect(mutate).toHaveBeenCalledWith('1.1.0','discard'));
 await waitFor(()=>expect(screen.queryByRole('button',{name:'Sửa Python'})).not.toBeInTheDocument());
 expect(screen.queryByText('1.1.0')).not.toBeInTheDocument();
});

it('legacy discarded snapshots offer deletion instead of viewing',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft:null,history:[published,{...draft,status:'DISCARDED'}]});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 await screen.findByRole('button',{name:'Xóa bản nháp đã hủy 1.1.0'});
 expect(screen.queryByRole('button',{name:'Xem bản lưu 1.1.0'})).not.toBeInTheDocument();
});

it('published snapshot is read-only and default is explicit',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft:null,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Xem bản lưu 1.0.0'}));
 await screen.findByText('Bản lưu 1.0.0 · chỉ đọc');
 expect(screen.queryByRole('button',{name:'Sửa Python'})).not.toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'Thêm khái niệm'})).not.toBeInTheDocument();
});

it('single draft exposes editing and publish confirmation but no second clone',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 const mutate=vi.spyOn(taxonomyApi,'action').mockResolvedValue({});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Mở bản nháp'}));
 await screen.findByRole('button',{name:'Sửa Python'});
 expect(screen.queryByRole('button',{name:'Tạo bản nháp từ bản lưu'})).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Công bố bản nháp'}));
 expect(mutate).not.toHaveBeenCalled();
 fireEvent.click(screen.getByRole('button',{name:'Xác nhận thao tác'}));
 await waitFor(()=>expect(mutate).toHaveBeenCalledWith('1.1.0','publish'));
});

it.each(['1.1.0','2.0.0'])('allows confirmed type correction in %s while retaining concept ID',async version=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft:{...draft,version},history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 const save=vi.spyOn(taxonomyApi,'save').mockResolvedValue({});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Mở bản nháp'}));
 fireEvent.click(await screen.findByRole('button',{name:'Sửa Python'}));
 const type=screen.getByLabelText('Loại khái niệm');
 expect(type).not.toBeDisabled();
 fireEvent.change(type,{target:{value:'ROLE'}});
 const confirmation=screen.getByLabelText('Tôi xác nhận ý nghĩa khái niệm không đổi');
 expect(confirmation).toBeRequired();
 fireEvent.click(confirmation);
 fireEvent.click(screen.getByRole('button',{name:'Lưu khái niệm'}));
 await waitFor(()=>expect(save).toHaveBeenCalledWith(version,expect.objectContaining({entity_type:'ROLE',same_meaning:true}),concept.concept_id));
});

it.each(['1.0.0',undefined,'invalid'])('locks existing concept type for PATCH or missing/invalid base %s',async base_version=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft:{...draft,version:'1.0.1',base_version},history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Mở bản nháp'}));
 fireEvent.click(await screen.findByRole('button',{name:'Sửa Python'}));
 expect(screen.getByLabelText('Loại khái niệm')).toBeDisabled();
 expect(screen.getByText(/Muốn sửa loại khái niệm/)).toBeInTheDocument();
});



it('reviews a JD proposal into a draft without publishing',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 vi.spyOn(taxonomyApi,'proposals').mockResolvedValue([{id:'new',term:'Zig',suggested_entity_type:'TECHNICAL_SKILL',sources:[{job_id:'job',version_number:1,text:'Thành thạo Zig'}]}]);
 vi.spyOn(taxonomyApi,'suggestions').mockResolvedValue([]);
 const review=vi.spyOn(taxonomyApi,'reviewProposal').mockResolvedValue({status:'STAGED'});
 const publish=vi.spyOn(taxonomyApi,'action');
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Đề xuất thuật ngữ từ JD / CV'}));
 fireEvent.click(await screen.findByRole('button',{name:'Duyệt'}));
 await waitFor(()=>expect(screen.getByRole('button',{name:'Duyệt vào bản nháp'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Duyệt vào bản nháp'}));
 await waitFor(()=>expect(review).toHaveBeenCalledWith('new',expect.objectContaining({action:'ACCEPT',version:'1.1.0',concept:expect.objectContaining({canonical:'Zig',entity_type:'TECHNICAL_SKILL'})})));
 expect(publish).not.toHaveBeenCalled();
});


it('keeps the snapshot loaded when rejecting proposals',async()=>{
 const overview=vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 const concepts=vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 const proposals=vi.spyOn(taxonomyApi,'proposals').mockResolvedValue([{id:'one',term:'New term',suggested_entity_type:null,sources:[{text:'Full sentence'}]}]);
 vi.spyOn(taxonomyApi,'reviewProposal').mockResolvedValue({status:'REJECTED'});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Đề xuất thuật ngữ từ JD / CV'}));
 expect(screen.queryByRole('button',{name:'Cần làm rõ'})).not.toBeInTheDocument();
 await screen.findByRole('button',{name:'Bỏ qua'});
 fireEvent.click(screen.getByRole('button',{name:'Bỏ qua'}));
 await waitFor(()=>expect(screen.queryByText('New term')).not.toBeInTheDocument());
 expect(overview).toHaveBeenCalledTimes(1);expect(concepts).toHaveBeenCalledTimes(1);
});


it('prefills the concept chosen by the recruiter and offers semantic comparisons',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([concept]);
 vi.spyOn(taxonomyApi,'proposals').mockResolvedValue([{id:'alias',term:'Python programming',suggested_entity_type:'TECHNICAL_SKILL',sources:[{text:'Full sentence with Python programming',selected_concept_id:concept.concept_id,selected_concept_label:'Python'}]}]);
 vi.spyOn(taxonomyApi,'suggestions').mockResolvedValue([{concept_id:concept.concept_id,canonical:'Python',entity_type:'TECHNICAL_SKILL',similarity:.9}]);
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Đề xuất thuật ngữ từ JD / CV'}));
 fireEvent.click(await screen.findByRole('button',{name:'Duyệt'}));
 await waitFor(()=>expect(screen.getByLabelText('Cách thêm vào từ điển')).toHaveValue(concept.concept_id));
 expect(await screen.findByRole('button',{name:'Python · 90% liên quan'})).toBeInTheDocument();
 expect(screen.getByText(/Recruiter đã chọn:/)).toHaveTextContent('Python');
});


it('creates a concept with an existing or new group and semantic relation',async()=>{
 vi.spyOn(taxonomyApi,'overview').mockResolvedValue({default:published,draft,history:[published]});
 vi.spyOn(taxonomyApi,'concepts').mockResolvedValue([{...concept,group:'Programming'}]);
 vi.spyOn(taxonomyApi,'proposals').mockResolvedValue([{id:'rel',term:'New tool',suggested_entity_type:'TECHNICAL_SKILL',sources:[{text:'Full sentence'}]}]);
 vi.spyOn(taxonomyApi,'suggestions').mockResolvedValue([{concept_id:concept.concept_id,canonical:'Python',entity_type:'TECHNICAL_SKILL',similarity:.8}]);
 const review=vi.spyOn(taxonomyApi,'reviewProposal').mockResolvedValue({status:'STAGED'});
 app('/admin/taxonomy',{...user,role:'ADMIN'});
 fireEvent.click(await screen.findByRole('button',{name:'Đề xuất thuật ngữ từ JD / CV'}));
 fireEvent.click(await screen.findByRole('button',{name:'Duyệt'}));
 await screen.findByRole('button',{name:'Thêm quan hệ liên quan: Python'});
 expect(document.querySelector('datalist option[value="Programming"]')).toBeInTheDocument();
 fireEvent.change(screen.getByLabelText('Nhóm'),{target:{value:'New group'}});
 fireEvent.click(screen.getByRole('button',{name:'Thêm quan hệ liên quan: Python'}));
 expect(screen.getByLabelText('Cách thêm vào từ điển')).toHaveValue('');
 fireEvent.click(screen.getByRole('button',{name:'Duyệt vào bản nháp'}));
 await waitFor(()=>expect(review).toHaveBeenCalledWith('rel',expect.objectContaining({concept:expect.objectContaining({group:'New group',relations:[{type:'RELATED_TO',target_concept_id:concept.concept_id}]})})));
});
