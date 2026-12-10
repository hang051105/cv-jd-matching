import {render,screen,within,fireEvent} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {RequirementReview,prepareInterpretation} from '../components/RequirementReview';
import type {Expression} from '../api/types';
import {version} from './fixtures';
const leaf=(atom_id:string):Expression=>({type:'ATOM',atom_id,children:[],source_text:null});
const group=(type:Expression['type'],children:Expression[]):Expression=>({type,atom_id:null,children,source_text:null});
function fixture(){
 const v=structuredClone(version);
 const labels=['Angular','System Design','Database Design','Design Patterns','Docker','Containerization','Windows','Linux'];
 v.mentions=labels.map((label,i)=>({...version.mentions[0],id:'m'+i,surface:label,canonical_name:label}));
 v.requirement_atoms=labels.map((_,i)=>({...version.requirement_atoms[0],id:'a'+i,mention_ids:['m'+i]}));
 v.requirement_clauses=[leaf('a0'),group('ALL_OF',[leaf('a1'),leaf('a2'),leaf('a3')]),group('ANY_OF',[leaf('a4'),leaf('a5')])].map((expression,i)=>({...version.requirement_clauses[0],id:'c'+i,expression}));
 return v;
}
it('renders three clauses separately and edits only the selected clause',()=>{
 const v=fixture();const change=vi.fn();const original=structuredClone(v);
 render(<RequirementReview value={v} readOnly={false} onChange={change}/>);
 const cards=document.querySelectorAll('.requirement-clause-card');expect(cards).toHaveLength(3);
 expect(within(cards[0] as HTMLElement).getByLabelText('Kết hợp điều kiện')).toHaveValue('ATOM');
 expect(within(cards[1] as HTMLElement).getByLabelText('Kết hợp điều kiện')).toHaveValue('ALL_OF');
 expect(within(cards[2] as HTMLElement).getByLabelText('Kết hợp điều kiện')).toHaveValue('ANY_OF');
 expect(within(cards[0] as HTMLElement).getByRole('option',{name:'Một yêu cầu'})).toBeInTheDocument();
 expect(cards[0].querySelectorAll('.chip')).toHaveLength(1);
 fireEvent.change(within(cards[1] as HTMLElement).getByLabelText('Kết hợp điều kiện'),{target:{value:'ANY_OF'}});
 const next=change.mock.lastCall![0];expect(next.requirement_clauses).toHaveLength(3);
 expect(next.requirement_clauses[0]).toEqual(original.requirement_clauses[0]);expect(next.requirement_clauses[2]).toEqual(original.requirement_clauses[2]);
 expect(v).toEqual(original);
});
it('preserves nested expressions and the version clause tree without render normalization',()=>{
 const v=fixture();v.requirement_clauses=[{...v.requirement_clauses[0],expression:group('ALL_OF',[group('ANY_OF',[leaf('a4'),leaf('a5')]),leaf('a6'),leaf('a7'),group('ALL_OF',[leaf('a1'),leaf('a2')])])}];
 const original=structuredClone(v.requirement_clauses);const change=vi.fn();
 render(<RequirementReview value={v} readOnly onChange={change}/>);
 expect(document.querySelectorAll('.requirement-clause-card')).toHaveLength(1);
 expect(document.querySelectorAll('.requirement-clause-card .condition-box')).toHaveLength(2);
 expect(screen.getAllByLabelText('Kết hợp điều kiện').map(e=>(e as HTMLSelectElement).value)).toEqual(['ALL_OF','ANY_OF','ALL_OF']);
 expect(screen.getByRole('button',{name:'Windows'})).toBeInTheDocument();expect(screen.getByRole('button',{name:'Linux'})).toBeInTheDocument();
 expect(prepareInterpretation(v).requirement_clauses).toEqual(original);expect(change).not.toHaveBeenCalled();
 expect(screen.getAllByRole('combobox').every(e=>(e as HTMLSelectElement).disabled)).toBe(true);
 expect(screen.queryByRole('button',{name:'Thêm điều kiện'})).not.toBeInTheDocument();expect(screen.queryByRole('button',{name:/Xóa/})).not.toBeInTheDocument();
});
it('separates required and preferred without empty sections',()=>{
 const v=fixture();v.requirement_clauses[2].requiredness='PREFERRED';
 render(<RequirementReview value={v} readOnly onChange={vi.fn()}/>);
 const required=document.querySelector('[data-requiredness="REQUIRED"]')!;const preferred=document.querySelector('[data-requiredness="PREFERRED"]')!;
 expect(required.querySelectorAll('.requirement-clause-card')).toHaveLength(2);expect(preferred.querySelectorAll('.requirement-clause-card')).toHaveLength(1);
 expect(document.querySelectorAll('.compact-requirements>.card')).toHaveLength(1);
});
it('retains the empty state',()=>{const v=fixture();v.requirement_clauses=[];render(<RequirementReview value={v} readOnly onChange={vi.fn()}/>);expect(screen.getByText('Chưa có tiêu chí được nhận diện.')).toBeInTheDocument();expect(document.querySelectorAll('.requirement-clause-card')).toHaveLength(0);});
it('keeps long text inside wrapping chips without truncation',()=>{
 const v=fixture();const label='Một yêu cầu với nội dung rất dài '.repeat(12);v.mentions[0].surface=label;v.mentions[0].canonical_name=label;v.requirement_clauses=v.requirement_clauses.slice(0,1);
 render(<RequirementReview value={v} readOnly onChange={vi.fn()}/>);
 const chip=document.querySelector('.requirement-clause-card .chip')!;expect(chip.textContent).toBe(label);
});

it.each(['soft_skill','experience','education','language','certification'] as const)('keeps clause boundaries for %s',category=>{
 const v=fixture();v.requirement_atoms.forEach(a=>a.category=category);
 if(category==='experience')v.requirement_atoms[0].experience_constraint={duration:{comparator:'BETWEEN',value:3,upper_value:8,unit:'years'},role_mention_id:null,industry_mention_id:null};
 if(category==='language')v.requirement_atoms[0].numeric_constraint={comparator:'GTE',value:6.5,upper_value:null,unit:'score'};
 render(<RequirementReview value={v} readOnly onChange={vi.fn()}/>);
 expect(document.querySelectorAll('.requirement-clause-card')).toHaveLength(3);
 expect(document.querySelector('[data-requiredness="PREFERRED"]')).toBeNull();
 if(category==='experience'){expect(screen.getByLabelText('Từ (năm)')).toHaveValue(3);expect(screen.getByLabelText('Đến (năm)')).toHaveValue(8);expect(screen.getByLabelText('Từ (năm)')).toBeDisabled();}
 if(category==='language')expect(screen.getByLabelText('Tối thiểu (điểm)')).toHaveValue(6.5);
});

it('allows editing mixed-category clauses without deleting hidden atoms',()=>{
 const v=fixture();v.requirement_clauses=v.requirement_clauses.slice(0,1);
 v.requirement_atoms[1].category='soft_skill';
 v.requirement_clauses[0].expression=group('ALL_OF',[leaf('a0'),leaf('a1')]);
 const change=vi.fn();render(<RequirementReview value={v} readOnly={false} onChange={change}/>);
 const selectors=screen.getAllByLabelText('Kết hợp điều kiện');expect(selectors.every(e=>!(e as HTMLSelectElement).disabled)).toBe(true);
 expect(screen.getAllByRole('button',{name:'Thêm điều kiện'})).toHaveLength(2);
 fireEvent.change(selectors[0],{target:{value:'ANY_OF'}});
 expect(change.mock.lastCall![0].requirement_clauses[0].expression.children).toEqual([leaf('a0'),leaf('a1')]);
});
