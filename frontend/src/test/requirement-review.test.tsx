import {render,screen,fireEvent} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {EvidenceList,mergeEvidenceTexts,RequirementReview,hasBlockingReview,prepareInterpretation,flattenConjunction,groupExperienceFields} from '../components/RequirementReview';
import {version,evidence} from './fixtures';

it('renders a nested industry frame without changing the saved conjunction',()=>{
 const value=structuredClone(version);const first=value.requirement_atoms[0];first.category='experience';
 first.experience_constraint={duration:{comparator:'GTE',value:3,unit:'years',upper_value:null},role_mention_id:null,industry_mention_id:null};
 for(const id of ['finance','banking']){
  value.mentions.push({...value.mentions[0],id,entity_type:'INDUSTRY',surface:id,canonical_name:id});
  value.requirement_atoms.push({...first,id,mention_ids:[id],experience_constraint:null});
 }
 const expression={type:'ALL_OF' as const,atom_id:null,source_text:null,children:[first.id,'finance','banking'].map(atom_id=>({type:'ATOM' as const,atom_id,children:[],source_text:null}))};
 value.requirement_clauses[0].expression=expression;
 const grouped=groupExperienceFields(expression,value);
 expect(grouped.children).toHaveLength(2);expect(grouped.children[1].type).toBe('ALL_OF');
 expect(grouped.children[1].children.map(c=>c.atom_id)).toEqual(['finance','banking']);
 expect(expression.children).toHaveLength(3);
 render(<RequirementReview value={value} readOnly onChange={vi.fn()}/>);
 expect(screen.getAllByLabelText('Kết hợp điều kiện')).toHaveLength(2);
});

it('reunites a reclassified skill with its original source conjunction',()=>{
 const value=structuredClone(version);
 value.requirement_clauses[0].evidence=value.requirement_clauses[0].evidence.map(e=>({...e,source_parent_id:'original-clause'}));
 value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2',mention_ids:['m2']});
 value.mentions.push({...value.mentions[0],id:'m2',surface:'phản biện'});
 value.requirement_clauses.push({...value.requirement_clauses[0],id:'split',expression:{type:'ATOM',atom_id:'a2',children:[],source_text:null}});
 const before=structuredClone(value);
 const next=prepareInterpretation(value);
 expect(next.requirement_clauses).toHaveLength(1);
 expect(next.requirement_clauses[0].expression.type).toBe('ALL_OF');
 expect(next.requirement_clauses[0].expression.children.map(c=>c.atom_id)).toEqual([value.requirement_atoms[0].id,'a2']);
 expect(value).toEqual(before);
});

it('renders atomless ambiguous clauses so publication errors have an editable target',()=>{
 const value=structuredClone(version);
 value.requirement_clauses.push({...value.requirement_clauses[0],id:'intro',expression:{type:'AMBIGUOUS',atom_id:null,children:[],source_text:'Các yêu cầu sau:'},evidence:value.requirement_clauses[0].evidence.map(e=>({...e,text:'Các yêu cầu sau:'}))});
 const change=vi.fn();render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 expect(document.querySelector('[data-clause-id="intro"]')).toHaveTextContent('Các yêu cầu sau:');
 fireEvent.click(screen.getByRole('button',{name:'Không phải yêu cầu riêng'}));
 const next=change.mock.lastCall![0];
 expect(next.requirement_clauses.find((c:{id:string})=>c.id==='intro').requiredness).toBe('INFORMATIONAL');
 expect(hasBlockingReview(next)).toBe(false);
});

it('requires custom review then preserves source and category for confirmation',()=>{
 const value=structuredClone(version);value.mentions[0].concept_id=null;value.mentions[0].canonical_name=null;
 value.mentions[0].surface='Event Streaming';value.mentions[0].normalization_method='UNRESOLVED';
 const change=vi.fn();render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 expect(hasBlockingReview(value)).toBe(true);
 fireEvent.click(screen.getByRole('button',{name:'Event Streaming'}));
 fireEvent.click(screen.getByRole('button',{name:'Xác nhận giữ nguyên'}));
 const next=change.mock.lastCall![0];
 expect(next.requirement_atoms[0].resolution_status).toBe('RECRUITER_CONFIRMED_CUSTOM');
 expect(next.mentions[0].surface).toBe('Event Streaming');expect(next.mentions[0].concept_id).toBeNull();
 expect(hasBlockingReview(next)).toBe(false);
});

it('published custom has no confirmation or category edit action',()=>{
 const value=structuredClone(version);value.mentions[0].concept_id=null;value.requirement_atoms[0].resolution_status='RECRUITER_CONFIRMED_CUSTOM';
 render(<RequirementReview value={value} readOnly onChange={vi.fn()}/>);
 expect(screen.queryByText(/Đã được nhà tuyển dụng rà soát/)).not.toBeInTheDocument();
 expect(screen.queryByRole('button',{name:'Xác nhận giữ nguyên'})).not.toBeInTheDocument();
 expect(screen.queryByLabelText('Nhóm chấm điểm tùy chỉnh')).not.toBeInTheDocument();
});

it('shows terms once without technical controls or repeated warnings',()=>{
  render(<RequirementReview value={version} readOnly onChange={vi.fn()}/>);
  expect(screen.getAllByText('Python')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button',{name:'Python'}));
  expect(screen.getAllByText('Python')).toHaveLength(2);
  expect(screen.queryByText('Ràng buộc số')).not.toBeInTheDocument();
  expect(screen.queryByText('Ràng buộc kinh nghiệm')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('Cách kết hợp')).not.toBeInTheDocument();
});
it('preserves uncertain source and blocks publication until grouping is reviewed',()=>{
  const value=structuredClone(version);
  value.requirement_clauses[0].expression.type='AMBIGUOUS';
  value.requirement_clauses[0].expression.atom_id=null;
  value.requirement_clauses[0].expression.children=[version.requirement_clauses[0].expression];
  value.review_items=[{id:'r',source_id:'c1',message:'AMBIGUOUS_INTERPRETATION: original',mandatory:true,resolved:false}];
  const prepared=prepareInterpretation(value);
  expect(hasBlockingReview(prepared)).toBe(true);
  expect(prepared.requirement_tree?.type).toBe('AMBIGUOUS');
  expect(prepared.review_items[0].resolved).toBe(false);
});
it('preserves the complete mixed expression in each category during review',()=>{
  const value=structuredClone(version);
  value.mentions.push({...value.mentions[0],id:'m2',entity_type:'DEGREE',surface:'Đại học',canonical_name:'Đại học'});
  value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2',category:'education',mention_ids:['m2']});
  value.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:[{type:'ATOM',atom_id:'a1',children:[],source_text:null},{type:'ATOM',atom_id:'a2',children:[],source_text:null}]};
  render(<RequirementReview value={value} readOnly onChange={vi.fn()}/>);
  expect(document.querySelectorAll('.chip')).toHaveLength(4);
  for(const card of document.querySelectorAll('.requirement-clause-card')){expect(card.textContent).toContain('Python');expect(card.textContent).toContain('Đại học');}
});
it('lets recruiters change group logic and avoids duplicate requiredness badges',()=>{
  const value=structuredClone(version);
  value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2'});
  value.requirement_clauses[0].expression={type:'AMBIGUOUS',atom_id:null,source_text:null,children:['a1','a2'].map(atom_id=>({type:'ATOM',atom_id,children:[],source_text:null}))};
  const change=vi.fn();
  render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
  fireEvent.change(screen.getByLabelText('Kết hợp điều kiện'),{target:{value:'ANY_OF'}});
  expect(change.mock.calls[0][0].requirement_clauses[0].expression.type).toBe('ANY_OF');
  expect(document.querySelectorAll('.requirement-level-group>.requirement-card-head .badge')).toHaveLength(1);
  expect(screen.queryByText(/nội dung chưa đủ rõ/)).not.toBeInTheDocument();
});
it('keeps simple soft skills in separate source clause cards',()=>{
  const value=structuredClone(version);
  value.requirement_atoms[0].category='soft_skill';
  value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2'});
  value.requirement_clauses.push({...value.requirement_clauses[0],id:'c2',expression:{type:'ATOM',atom_id:'a2',children:[],source_text:null}});
  const change=vi.fn();render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
  expect(document.querySelectorAll('.compact-requirement-row')).toHaveLength(2);
  expect(change).not.toHaveBeenCalled();
  expect(screen.getAllByLabelText('Kết hợp điều kiện').map(e=>(e as HTMLSelectElement).value)).toEqual(['ATOM','ATOM']);
  expect(change).not.toHaveBeenCalled();
});

it('removes a concept and creates a nested group without duplicate leaves',()=>{
 const value=structuredClone(version);const change=vi.fn();
 value.mentions.push({...value.mentions[0],id:'m2',surface:'Java',canonical_name:'Java'});
 value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2',mention_ids:['m2']});
 value.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:['a1','a2'].map(atom_id=>({type:'ATOM',atom_id,children:[],source_text:null}))};
 render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 fireEvent.click(screen.getByRole('button',{name:'Xóa Java'}));
 expect(change.mock.lastCall![0].requirement_clauses[0].expression.children).toHaveLength(1);
 fireEvent.click(screen.getByRole('button',{name:'Thêm điều kiện'}));
 fireEvent.click(screen.getByRole('button',{name:'+ Kết hợp điều kiện'}));
 fireEvent.click(screen.getByRole('button',{name:'Java',pressed:false}));
 fireEvent.click(screen.getByRole('button',{name:'Thêm nhóm'}));
 const expression=change.mock.lastCall![0].requirement_clauses[0].expression;
 expect(expression.children[1].type).toBe('ANY_OF');
 expect(expression.children[1].children[0].atom_id).toBe('a2');
 expect(expression.children[0].atom_id).toBe('a1');
});

it('has one add menu per group and adds a source-backed skill',()=>{
 const value=structuredClone(version);const change=vi.fn();
 value.requirement_clauses[0].evidence[0].text='Python và Java';
 value.requirement_clauses[0].evidence[0].end=value.requirement_clauses[0].evidence[0].start+14;
 render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 expect(screen.getAllByRole('button',{name:'Thêm điều kiện'})).toHaveLength(1);
 fireEvent.click(screen.getByRole('button',{name:'Thêm điều kiện'}));
 fireEvent.click(screen.getByRole('button',{name:'+ kỹ năng'}));
 fireEvent.change(screen.getByLabelText('Thêm kỹ năng từ câu JD'),{target:{value:'Java'}});
 fireEvent.click(screen.getByRole('button',{name:'Thêm kỹ năng'}));
 const next=change.mock.lastCall![0];
 expect(next.mentions.at(-1).surface).toBe('Java');
 expect(next.mentions.at(-1).evidence.text).toBe('Java');
 expect(next.requirement_atoms.at(-1).mention_ids).toEqual([next.mentions.at(-1).id]);
});
it('allows clearing and replacing the required years',()=>{
 const value=structuredClone(version);const change=vi.fn();
 value.requirement_atoms[0].category='experience';
 value.requirement_atoms[0].experience_constraint={duration:{comparator:'GTE',value:3,upper_value:null,unit:'years'},role_mention_id:null,industry_mention_id:null};
 render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 const input=screen.getByLabelText('Tối thiểu (năm)');
 fireEvent.change(input,{target:{value:''}});expect(input).toHaveValue(null);
 fireEvent.change(input,{target:{value:'5'}});
 expect(change.mock.lastCall![0].requirement_atoms[0].experience_constraint.duration.value).toBe(5);
});
it('preserves single-child ambiguity and prevents add menus on each leaf',()=>{
 const value=structuredClone(version);
 value.requirement_clauses[0].expression={type:'AMBIGUOUS',atom_id:null,source_text:null,children:[value.requirement_clauses[0].expression]};
 render(<RequirementReview value={value} readOnly={false} onChange={vi.fn()}/>);
 expect(screen.getByLabelText('Kết hợp điều kiện')).toHaveValue('AMBIGUOUS');
 expect(screen.getAllByRole('button',{name:'Thêm điều kiện'})).toHaveLength(1);
});

it('puts requirements into two outer groups and keeps alternatives inside',()=>{
 const value=structuredClone(version);
 value.mentions.push({...value.mentions[0],id:'m2',surface:'Java',canonical_name:'Java'});
 value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2',mention_ids:['m2']});
 value.requirement_clauses.push({...value.requirement_clauses[0],id:'c2',requiredness:'PREFERRED',expression:{type:'ANY_OF',atom_id:null,source_text:null,children:[{type:'ATOM',atom_id:'a2',children:[],source_text:null}]}});
 render(<RequirementReview value={value} readOnly={false} onChange={vi.fn()}/>);
 expect(document.querySelectorAll('.compact-requirement-row')).toHaveLength(2);
 expect(screen.getAllByLabelText('Kết hợp điều kiện').map(e=>(e as HTMLSelectElement).value)).toEqual(['ATOM','ANY_OF']);
 expect(screen.queryByText('Xem câu gốc')).not.toBeInTheDocument();
});
it('uses one evidence box with a separate role-first line for each employment',()=>{
 const ev=(text:string,start:number)=>({document_id:'cv',text,start,end:start+text.length,page:1,section:'WORK_EXPERIENCE'});
 const items=[ev('Company A',0),ev('Engineer',20),ev('2022 - Nay',40),ev('Built APIs.',60),ev('Company B',90),ev('Developer',110),ev('2020 - 2022',130)];
 render(<EvidenceList items={items} employments={[{id:'one',position_raw:'Engineer',company:'Company A',start_date:{raw:'2022'},end_date:{raw:'Nay'},evidence:items.slice(0,4)},{id:'two',position_raw:'Developer',company:'Company B',start_date:{raw:'2020'},end_date:{raw:'2022'},evidence:items.slice(4)}]}/>);
 expect(document.querySelectorAll('blockquote')).toHaveLength(1);
 expect([...document.querySelectorAll('blockquote p')].map(p=>p.textContent)).toEqual(['Engineer · 2022 → Nay · Company A','Built APIs.','Developer · 2020 → 2022 · Company B']);
});

it('flattens a chosen conjunction into its conjunctive parent and persists root logic',()=>{
 const value=structuredClone(version);const change=vi.fn();
 value.mentions.push({...value.mentions[0],id:'m2',surface:'Java',canonical_name:'Java'});
 value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2',mention_ids:['m2']});
 const leaf=(atom_id:string)=>({type:'ATOM' as const,atom_id,children:[],source_text:null});
 value.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:[leaf('a1'),{type:'AMBIGUOUS',atom_id:null,source_text:null,children:[leaf('a2')]}]};
 const view=render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 fireEvent.change(screen.getAllByLabelText('Kết hợp điều kiện')[1],{target:{value:'ALL_OF'}});
 const next=change.mock.lastCall![0];
 expect(next.requirement_clauses[0].expression.children.map((n:{type:string})=>n.type)).toEqual(['ATOM','ATOM']);
 view.rerender(<RequirementReview value={next} readOnly={false} onChange={change}/>);
 expect(screen.getAllByLabelText('Kết hợp điều kiện')).toHaveLength(1);
 fireEvent.change(screen.getByLabelText('Kết hợp điều kiện'),{target:{value:'ANY_OF'}});
 view.rerender(<RequirementReview value={change.mock.lastCall![0]} readOnly={false} onChange={change}/>);
 expect(screen.getByLabelText('Kết hợp điều kiện')).toHaveValue('ANY_OF');
});
it('keeps conjunctions nested inside alternatives',()=>{
 const leaf={type:'ATOM' as const,atom_id:'a1',children:[],source_text:null};
 const expression=flattenConjunction({type:'ANY_OF',atom_id:null,source_text:null,children:[{type:'ALL_OF',atom_id:null,source_text:null,children:[leaf]}]});
 expect(expression.children[0].type).toBe('ALL_OF');
});
it('shows the same disabled combination selector on published requirements',()=>{
 render(<RequirementReview value={version} readOnly onChange={vi.fn()}/>);
 expect(screen.getByLabelText('Kết hợp điều kiện')).toBeDisabled();
 expect(screen.getByRole('option',{name:'Cần ít nhất một'})).toBeInTheDocument();
});

it('keeps domains in a separate editable group from role and duration',()=>{
 const value=structuredClone(version);const change=vi.fn();
 value.mentions[0]={...value.mentions[0],entity_type:'ROLE',surface:'FULLSTACK',canonical_name:'FULLSTACK'};
 value.requirement_atoms[0].category='experience';
 value.requirement_atoms[0].experience_constraint={duration:{comparator:'BETWEEN',value:3,upper_value:8,unit:'years'},role_mention_id:'m1',industry_mention_id:null};
 for(const [id,label] of [['2','Tài chính'],['3','Ngân hàng']]){
  value.mentions.push({...value.mentions[0],id:'m'+id,entity_type:'INDUSTRY',surface:label,canonical_name:label});
  value.requirement_atoms.push({...value.requirement_atoms[0],id:'a'+id,mention_ids:['m'+id],experience_constraint:null});
 }
 value.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:[{type:'ATOM',atom_id:'a1',children:[],source_text:null},{type:'ANY_OF',atom_id:null,source_text:null,children:['a2','a3'].map(atom_id=>({type:'ATOM',atom_id,children:[],source_text:null}))}]};
 const view=render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 const selectors=screen.getAllByLabelText('Kết hợp điều kiện');
 expect(selectors.map(e=>(e as HTMLSelectElement).value)).toEqual(['ALL_OF','ANY_OF']);
 expect(document.querySelector('.logic-help')).toBeNull();
 fireEvent.change(selectors[1],{target:{value:'ALL_OF'}});
 const next=change.mock.lastCall![0];
 expect(next.requirement_clauses[0].expression.children[1].type).toBe('ALL_OF');
 expect(next.requirement_clauses[0].expression.children[1].children.map((n:{atom_id:string})=>n.atom_id)).toEqual(['a2','a3']);
 view.rerender(<RequirementReview value={next} readOnly={false} onChange={change}/>);
 expect(screen.getAllByLabelText('Kết hợp điều kiện')).toHaveLength(2);
 expect(screen.getByLabelText('Từ (năm)')).toHaveValue(3);
});

it.each(['NORMAL','RELATED_ALLOWED','EQUIVALENT_ALLOWED'] as const)('keeps specialization separately editable for %s',qualifier=>{
 const value=structuredClone(version);const change=vi.fn();
 value.mentions[0]={...value.mentions[0],entity_type:'DEGREE',surface:'Đại học',canonical_name:'Đại học'};
 value.requirement_atoms[0].category='education';
 value.mentions.push({...value.mentions[0],id:'m2',entity_type:'MAJOR',surface:'CNTT',canonical_name:'Công nghệ thông tin'});
 value.requirement_atoms.push({...value.requirement_atoms[0],id:'a2',mention_ids:['m2'],qualifier});
 const leaf=(atom_id:string)=>({type:'ATOM' as const,atom_id,children:[],source_text:null});
 value.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:[leaf('a1'),{type:qualifier==='EQUIVALENT_ALLOWED'?'OPEN_ANY_OF':'ALL_OF',atom_id:null,source_text:null,children:[leaf('a2')]}]};
 const view=render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 expect(screen.getAllByLabelText('Kết hợp điều kiện')).toHaveLength(2);
 fireEvent.change(screen.getAllByLabelText('Kết hợp điều kiện')[1],{target:{value:'ALL_OF'}});
 const next=change.mock.lastCall![0];
 expect(next.requirement_atoms[1].qualifier).toBe(qualifier);
 expect(next.requirement_clauses[0].expression.children[1].children[0].atom_id).toBe('a2');
 view.rerender(<RequirementReview value={next} readOnly={false} onChange={change}/>);
 expect(screen.getAllByLabelText('Kết hợp điều kiện')).toHaveLength(2);
 expect(screen.queryByText('Chấp nhận chuyên ngành liên quan theo JD.')).not.toBeInTheDocument();
});

it('keeps only one nested add menu open and closes with Escape or outside click',()=>{
 const value=structuredClone(version);const leaf=value.requirement_clauses[0].expression;
 value.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:[{type:'ANY_OF',atom_id:null,source_text:null,children:[leaf]}]};
 render(<RequirementReview value={value} readOnly={false} onChange={vi.fn()}/>);
 const buttons=screen.getAllByRole('button',{name:'Thêm điều kiện'});
 fireEvent.click(buttons[0]);expect(document.querySelectorAll('.condition-menu')).toHaveLength(1);
 fireEvent.click(buttons[1]);expect(document.querySelectorAll('.condition-menu')).toHaveLength(1);
 expect(buttons[0]).toHaveAttribute('aria-expanded','false');expect(buttons[1]).toHaveAttribute('aria-expanded','true');
 fireEvent.keyDown(document,{key:'Escape'});expect(document.querySelectorAll('.condition-menu')).toHaveLength(0);
 fireEvent.click(buttons[0]);fireEvent.pointerDown(document.body);expect(document.querySelectorAll('.condition-menu')).toHaveLength(0);
});

it('edits a skill duration without converting it to general experience',()=>{
 const value=structuredClone(version);const change=vi.fn();
 value.requirement_atoms[0].skill_duration={comparator:'GTE',value:3,unit:'years',upper_value:null};
 render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 expect(screen.getByText(/Thời lượng sử dụng kỹ năng/)).toBeInTheDocument();
 fireEvent.change(screen.getByRole('spinbutton'),{target:{value:'5'}});
 const atom=change.mock.lastCall![0].requirement_atoms[0];
 expect(atom.skill_duration.value).toBe(5);
 expect(atom.experience_constraint).toBeNull();
});
it('names the role on each duration field when one clause has several experience thresholds',()=>{
 const value=structuredClone(version);const change=vi.fn();
 const ev={...evidence,text:'6 months of experience in Data Engineering or Software Engineering'};
 const role=(id:string,name:string)=>({id,entity_type:'ROLE',surface:name,concept_id:id,canonical_name:name,normalization_method:'EXACT',evidence:ev});
 value.mentions=[role('r1','Data Engineer'),role('r2','Developer')] as typeof value.mentions;
 const atom=(id:string,mention:string)=>({id,category:'experience' as const,mention_ids:[mention],qualifier:'NORMAL' as const,numeric_constraint:null,
  experience_constraint:{duration:{comparator:'GTE' as const,value:6,upper_value:null,unit:'months' as const},role_mention_id:mention,industry_mention_id:null},evidence:[ev]});
 value.requirement_atoms=[atom('e1','r1'),atom('e2','r2')];
 value.requirement_clauses=[{id:'c1',requiredness:'REQUIRED',importance:'NORMAL',evidence:[ev],
  expression:{type:'ANY_OF',atom_id:null,source_text:ev.text,children:[{type:'ATOM',atom_id:'e1',children:[],source_text:null},{type:'ATOM',atom_id:'e2',children:[],source_text:null}]}}];
 render(<RequirementReview value={value} readOnly={false} onChange={change}/>);
 expect(screen.queryByLabelText('Tối thiểu (tháng)')).not.toBeInTheDocument();
 fireEvent.change(screen.getByLabelText('Developer · Tối thiểu (tháng)'),{target:{value:'12'}});
 const atoms=change.mock.lastCall![0].requirement_atoms;
 expect(atoms.find((a:{id:string})=>a.id==='e2').experience_constraint.duration.value).toBe(12);
 expect(atoms.find((a:{id:string})=>a.id==='e1').experience_constraint.duration.value).toBe(6);
 expect(screen.getByLabelText('Data Engineer · Tối thiểu (tháng)')).toHaveValue(6);
});
it('stitches wrapped, overlapping CV evidence into one passage in source order',()=>{
 const doc='cv';const line=(start:number,text:string)=>({document_id:doc,text,start,end:start+Array.from(text).length,page:1,section:'EDUCATION'});
 // "Đại học Công nghệ Hà\nThành – Cử nhân Kỹ thuật\nphần mềm | 2022 – 2026 (dự\nkiến tốt nghiệp)" starting at 284
 const items=[line(284,'Đại học Công nghệ Hà'),line(305,'Thành – Cử nhân Kỹ thuật'),line(330,'phần mềm | 2022 – 2026 (dự'),
  line(330,'phần mềm | 2022 – 2026 (dự\nkiến tốt nghiệp)'),line(305,'Thành – Cử nhân Kỹ thuật\nphần mềm | 2022 – 2026 (dự')];
 expect(mergeEvidenceTexts([items[0],items[3],items[4],items[1],items[2]]).map(t=>t.replace(/\s+/g,' '))).toEqual(['Đại học Công nghệ Hà Thành – Cử nhân Kỹ thuật phần mềm | 2022 – 2026 (dự kiến tốt nghiệp)']);
 render(<EvidenceList items={items}/>);
 expect(document.querySelectorAll('.evidence-list p')).toHaveLength(1);
 expect(document.querySelector('.evidence-list p')).toHaveTextContent('Đại học Công nghệ Hà Thành – Cử nhân Kỹ thuật phần mềm | 2022 – 2026 (dự kiến tốt nghiệp)');
});
it('keeps evidence from distant places or other documents as separate passages',()=>{
 const e=(document_id:string,start:number,text:string)=>({document_id,text,start,end:start+text.length,page:1,section:'SKILLS'});
 expect(mergeEvidenceTexts([e('cv',50,'SQL'),e('cv',0,'Python'),e('jd',3,'Git')])).toEqual(['Python','SQL','Git']);
 expect(mergeEvidenceTexts([{...e('cv',0,'Python'),end:99}])).toEqual(['Python']);
});
