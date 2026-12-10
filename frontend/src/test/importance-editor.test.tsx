import {render,screen,fireEvent} from '@testing-library/react';
import {describe,it,expect,vi} from 'vitest';
import {ImportanceEditor} from '../components/ImportanceEditor';
import {version} from './fixtures';
it('excludes narrative and displays all scoring categories and shows an actionable default with source access',()=>{
 const v=structuredClone(version);v.requirement_clauses[0].importance=null;
 v.requirement_clauses.push({...v.requirement_clauses[0],id:'narrative',requiredness:'RESPONSIBILITY',expression:{type:'ATOM',atom_id:null,children:[],source_text:'Long company narrative'},evidence:[{...v.requirement_clauses[0].evidence[0],text:'Long company narrative'}]});
 const change=vi.fn();const save=vi.fn();
 const view=render(<ImportanceEditor version={v} overrides={{}} saved={{}} onChange={change} onSave={save} busy={false}/>);
 expect(screen.getByRole('option',{name:'Mặc định · Bình thường'})).toBeInTheDocument();
 expect(screen.queryByText('Long company narrative')).not.toBeInTheDocument();
 expect(screen.getAllByRole('heading',{level:3})).toHaveLength(6);
 expect(screen.getByRole('option',{name:'Chứng chỉ'})).toBeInTheDocument();
 expect(screen.getAllByText('Xem câu gốc')).toHaveLength(1);
 expect(screen.getByRole('button',{name:'Lưu mức quan trọng'})).toBeDisabled();
 fireEvent.change(screen.getByLabelText('Python'),{target:{value:'HIGH'}});
 expect(change).toHaveBeenCalledWith({c1:'HIGH'});
 view.rerender(<ImportanceEditor version={v} overrides={{c1:'HIGH'}} saved={{}} onChange={change} onSave={save} busy={false}/>);
 expect(screen.getByText('1 thay đổi chưa lưu')).toBeInTheDocument();
 fireEvent.change(screen.getByLabelText('Tìm yêu cầu'),{target:{value:'missing'}});
 expect(screen.getByText('Không tìm thấy yêu cầu phù hợp.')).toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Lưu mức quan trọng'}));expect(save).toHaveBeenCalled();
 fireEvent.click(screen.getByRole('button',{name:'Hủy thay đổi'}));expect(change).toHaveBeenLastCalledWith({});
});

it('includes a mixed requirement in every matching scoring category',()=>{
 const v=structuredClone(version);
 v.requirement_atoms.push({...v.requirement_atoms[0],id:'a2',category:'soft_skill'});
 v.requirement_clauses[0].expression={type:'ALL_OF',atom_id:null,source_text:null,children:['a1','a2'].map(atom_id=>({type:'ATOM',atom_id,children:[],source_text:null}))};
 render(<ImportanceEditor version={v} overrides={{}} saved={{}} onChange={vi.fn()} onSave={vi.fn()} busy={false}/>);
 fireEvent.change(screen.getByLabelText('Nhóm yêu cầu'),{target:{value:'soft_skill'}});
 expect(screen.getByLabelText('Python')).toBeInTheDocument();
 expect(screen.getByRole('heading',{name:'Kỹ năng mềm (1)'})).toBeInTheDocument();
});

it.each([
 ['LT',1,null,'Dưới 1 năm'],
 ['LTE',1,null,'Tối đa 1 năm'],
 ['EQ',1,null,'Đúng 1 năm'],
 ['GTE',0,null,'Tối thiểu 0 năm'],
 ['GT',2,null,'Trên 2 năm'],
 ['BETWEEN',0,5,'0–5 năm'],
] as const)('shows %s experience constraint without losing its comparison', (comparator,value,upper_value,label)=>{
 const v=structuredClone(version);
 v.requirement_atoms[0].category='experience';
 v.requirement_atoms[0].experience_constraint={duration:{comparator,value,upper_value,unit:'years'},role_mention_id:null,industry_mention_id:null};
 render(<ImportanceEditor version={v} overrides={{}} saved={{}} onChange={vi.fn()} onSave={vi.fn()} busy={false}/>);
 expect(screen.getByLabelText(label+' · Python')).toBeInTheDocument();
 expect(screen.getByText(label+' · Python',{selector:'strong'})).toBeInTheDocument();
});

it('preserves an upper bound in months on a skill duration',()=>{
 const v=structuredClone(version);
 v.requirement_atoms[0].skill_duration={comparator:'LTE',value:6,upper_value:null,unit:'months'};
 render(<ImportanceEditor version={v} overrides={{}} saved={{}} onChange={vi.fn()} onSave={vi.fn()} busy={false}/>);
 expect(screen.getByLabelText('Tối đa 6 tháng · Python')).toBeInTheDocument();
});
