import {screen,fireEvent,waitFor} from '@testing-library/react';import {it,expect,vi} from 'vitest';import {api} from '../api/services';import {app} from './helpers';import {job,version} from './fixtures';
import {ApiError} from '../api/client';
function detailMocks(){vi.spyOn(api,'job').mockResolvedValue(job);vi.spyOn(api,'versions').mockResolvedValue([version]);}
it('uses displayed revision and leaves stale review for explicit reload after conflict',async()=>{
 const load=vi.spyOn(api,'version').mockResolvedValue({...version,content_revision:7});
 const transition=vi.spyOn(api,'versionAction').mockRejectedValue(new ApiError(409,'STATE_CONFLICT'));
 app(`/jobs/${job.id}/versions/1`);
 fireEvent.click(await screen.findByRole('button',{name:'Công bố JD'}));
 await waitFor(()=>expect(transition).toHaveBeenCalledWith(job.id,'1','confirm',7));
 await screen.findByRole('alert');
 expect(load).toHaveBeenCalledTimes(1);
 expect(transition.mock.calls).toHaveLength(1);
 expect(screen.getByRole('button',{name:'Tải lại'})).toBeEnabled();
});
it('previews JD without saving job or version; explicit Save persists',async()=>{
  const create=vi.spyOn(api,'createJob').mockResolvedValue(job);
  const createVersion=vi.spyOn(api,'savePreview').mockResolvedValue(version);
  vi.spyOn(api,'version').mockResolvedValue(version);
  const preview=vi.spyOn(api,'previewJD').mockResolvedValue({...version,taxonomy_version:'1.0.0'});
  app('/jobs/new');
  fireEvent.change(await screen.findByLabelText('Tên vị trí tuyển dụng'),{target:{value:'Backend'}});
  fireEvent.change(screen.getByLabelText('Nội dung JD'),{target:{value:'Python'}});
  fireEvent.click(screen.getByRole('button',{name:'Phân tích yêu cầu JD'}));
  await screen.findByRole('button',{name:'Lưu'});
  expect(preview).toHaveBeenCalledWith({raw_jd_text:'Python',input_context:'AUTO',taxonomy_version:'1.0.0',title:'Backend'});
  expect(create).not.toHaveBeenCalled();expect(createVersion).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Mức yêu cầu'),{target:{value:'PREFERRED'}});
  fireEvent.click(screen.getByRole('button',{name:'Lưu'}));
  await waitFor(()=>expect(createVersion).toHaveBeenCalledWith(job.id,expect.objectContaining({raw_jd_text:'Python',taxonomy_version:'1.0.0',interpretation:expect.any(Object)})));
  expect(create).toHaveBeenCalledWith({title:'Backend'});
  const savedBody=createVersion.mock.calls[0][1];
  if(savedBody instanceof FormData)throw new Error('Expected JSON');
  expect(savedBody.interpretation.requirement_clauses[0].requiredness).toBe('PREFERRED');
});
it('previews file source without creating a version',async()=>{
  const create=vi.spyOn(api,'createVersion');
  vi.spyOn(api,'job').mockResolvedValue(job);
  const preview=vi.spyOn(api,'previewJD').mockResolvedValue(version);
  app('/jobs/'+job.id+'/versions/new');
  fireEvent.click(await screen.findByRole('button',{name:'Tải file PDF/DOCX'}));
  const Native=FormData;vi.stubGlobal('FormData',class extends Native{constructor(form?:HTMLFormElement){super();if(form){this.set('file',new File(['docx'],'jd.docx'));this.set('taxonomy_version','1.0.0');}}});
  fireEvent.submit(screen.getByRole('button',{name:'Phân tích yêu cầu JD'}).closest('form')!);
  await screen.findByRole('button',{name:'Lưu'});
  expect([...((preview.mock.calls[0][0]) as FormData).keys()].sort()).toEqual(['file','input_context','taxonomy_version','title']);
  expect(create).not.toHaveBeenCalled();
});
it('saves dirty review during confirm then publishes; published is read only',async()=>{let current=structuredClone(version);vi.spyOn(api,'version').mockImplementation(async()=>structuredClone(current));const patch=vi.spyOn(api,'patchVersion').mockImplementation(async(_id,_n,body)=>{current={...current,...body,content_revision:current.content_revision+1};return current;});const transition=vi.spyOn(api,'versionAction').mockImplementation(async(_id,_n,action)=>{current={...current,status:action==='confirm'?'CONFIRMED':'PUBLISHED'};return current;});app(`/jobs/${job.id}/versions/1`);fireEvent.change(await screen.findByLabelText('Mức yêu cầu'),{target:{value:'PREFERRED'}});const confirm=screen.getByRole('button',{name:'Lưu & công bố JD'});expect(confirm).toBeEnabled();fireEvent.click(confirm);await waitFor(()=>expect(patch).toHaveBeenCalled());await waitFor(()=>expect(transition).toHaveBeenCalledWith(job.id,'1','confirm',1));await screen.findByText('Đã công bố');expect(screen.queryByLabelText('Mức yêu cầu')).not.toBeInTheDocument();expect(transition.mock.calls.map(c=>c[2])).toEqual(['confirm','publish']);expect(screen.queryByRole('button',{name:'Lưu'})).not.toBeInTheDocument();});
it('keeps mandatory review blocking publication without a repeated error summary',async()=>{vi.spyOn(api,'version').mockResolvedValue({...version,requirement_tree:{type:'AMBIGUOUS',source_text:'Python hoặc SQL',atom_id:null,children:[]},review_items:[{id:'r1',message:'Rà soát cấu trúc',source_id:null,mandatory:true,resolved:false}]});const transition=vi.spyOn(api,'versionAction');app(`/jobs/${job.id}/versions/1`);fireEvent.click(await screen.findByRole('button',{name:'Công bố JD'}));expect(screen.queryByRole('alert')).not.toBeInTheDocument();expect(screen.getByText('Cần hoàn tất rà soát')).toBeInTheDocument();expect(transition).not.toHaveBeenCalled();expect(screen.queryByRole('checkbox',{name:/Rà soát cấu trúc/})).not.toBeInTheDocument();});
it('closes only after confirmation',async()=>{detailMocks();const close=vi.spyOn(api,'closeJob').mockResolvedValue({...job,status:'CLOSED'});app(`/jobs/${job.id}`);fireEvent.click(await screen.findByRole('button',{name:'Đóng tuyển dụng'}));expect(close).not.toHaveBeenCalled();fireEvent.click(screen.getByRole('button',{name:'Xác nhận thao tác'}));await waitFor(()=>expect(close).toHaveBeenCalledWith(job.id));});
it('saves edited review before checking the server-reconciled blockers',async()=>{
 const pending={id:'parent',message:'UNCLASSIFIED_SOURCE_PROPOSALS: Pending source coverage',source_id:'c1',mandatory:true,resolved:false};
 vi.spyOn(api,'version').mockResolvedValue({...version,review_items:[pending]});
 const patch=vi.spyOn(api,'patchVersion').mockImplementation(async(_id,_n,body)=>({...version,...body,content_revision:2,review_items:[{...pending,resolved:true}]}));
 const transition=vi.spyOn(api,'versionAction').mockResolvedValue({...version,status:'PUBLISHED'});
 app(`/jobs/${job.id}/versions/1`);fireEvent.change(await screen.findByLabelText('Mức yêu cầu'),{target:{value:'PREFERRED'}});
 fireEvent.click(screen.getByRole('button',{name:'Lưu & công bố JD'}));
 await waitFor(()=>expect(patch).toHaveBeenCalledTimes(1));
 await waitFor(()=>expect(transition).toHaveBeenCalledWith(job.id,'1','confirm',2));
 expect(transition.mock.calls.map(c=>c[2])).toEqual(['confirm','publish']);
});
it('does not publish or claim success when saving leaves a mandatory review unresolved',async()=>{
 const pending={id:'parent',message:'UNCLASSIFIED_SOURCE_PROPOSALS: Unknown sibling',source_id:'c1',mandatory:true,resolved:false};
 vi.spyOn(api,'version').mockResolvedValue({...version,review_items:[pending]});
 const patch=vi.spyOn(api,'patchVersion').mockImplementation(async(_id,_n,body)=>({...version,...body,content_revision:2,review_items:[pending]}));
 const transition=vi.spyOn(api,'versionAction');
 app(`/jobs/${job.id}/versions/1`);fireEvent.change(await screen.findByLabelText('Mức yêu cầu'),{target:{value:'PREFERRED'}});
 fireEvent.click(screen.getByRole('button',{name:'Lưu & công bố JD'}));
 await waitFor(()=>expect(patch).toHaveBeenCalledTimes(1));
 await screen.findByText('Cần hoàn tất rà soát');expect(transition).not.toHaveBeenCalled();
 expect(screen.queryByText('Đã công bố JD.')).not.toBeInTheDocument();
});
it('does not expose public apply link before a JD version is published',async()=>{vi.spyOn(api,'job').mockResolvedValue({...job,active_version_id:null});vi.spyOn(api,'versions').mockResolvedValue([version]);app(`/jobs/${job.id}`);expect(await screen.findByText(/Chưa sẵn sàng/)).toBeInTheDocument();expect(screen.queryByRole('link',{name:/Mở trang ứng tuyển/})).not.toBeInTheDocument();});
it('updates taxonomy results without navigating to a new JD version',async()=>{detailMocks();vi.spyOn(api,'taxonomyStatus').mockResolvedValue({current_taxonomy_version:'1.0.0',latest_taxonomy_version:'1.1.0',stale:true});const upgrade=vi.spyOn(api,'upgrade').mockResolvedValue({taxonomy_version:'1.1.0',status:'UPDATED'});app(`/jobs/${job.id}`);fireEvent.click(await screen.findByRole('button',{name:'Cập nhật kết quả theo từ điển mới'}));await waitFor(()=>expect(upgrade).toHaveBeenCalledWith(job.id,''));expect(screen.queryByRole('heading',{name:'JD · Phiên bản 2'})).not.toBeInTheDocument();expect(await screen.findByText(/Đã có từ điển mới/)).toBeInTheDocument();});




it('deletes a version only after confirmation and reloads the list',async()=>{
 vi.spyOn(api,'job').mockResolvedValue(job);
 const draft={...version,id:'e'.repeat(24),version_number:2};
 const listing=vi.spyOn(api,'versions').mockResolvedValue([version,draft]);
 const remove=vi.spyOn(api,'deleteVersion').mockResolvedValue({});
 app(`/jobs/${job.id}`);
 const button=await screen.findByRole('button',{name:'Xóa phiên bản 2'});
 expect(screen.getByRole('button',{name:'Xóa phiên bản 1'})).toBeDisabled();
 fireEvent.click(button);expect(remove).not.toHaveBeenCalled();
 listing.mockResolvedValue([version]);
 fireEvent.click(screen.getByRole('button',{name:'Xác nhận thao tác'}));
 await waitFor(()=>expect(remove).toHaveBeenCalledWith(job.id,2));
 await waitFor(()=>expect(screen.queryByRole('link',{name:'Phiên bản 2'})).not.toBeInTheDocument());
});

it('reviews the published version requested in the URL independently of the latest version',async()=>{
 const selected={...structuredClone(version),version_number:2,status:'PUBLISHED' as const};
 const fetchVersion=vi.spyOn(api,'version').mockResolvedValue(selected);
 const latest=vi.spyOn(api,'versions');
 app(`/jobs/${job.id}/versions/2`);
 await screen.findByRole('heading',{name:'JD · Phiên bản 2'});
 expect(fetchVersion).toHaveBeenCalledWith(job.id,'2');expect(latest).not.toHaveBeenCalled();
 expect(screen.getByLabelText('Kết hợp điều kiện')).toBeDisabled();
 expect(screen.getByRole('option',{name:'Một yêu cầu'})).toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'Thêm điều kiện'})).not.toBeInTheDocument();
});
