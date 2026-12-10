import {render,screen} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {JDValidation,reviewProblems} from '../components/JDValidation';
import {ApiError} from '../api/client';
import {version} from './fixtures';
import {RequirementReview} from '../components/RequirementReview';

it('identifies years OR industry as an invalid scope and points to that clause',()=>{
 const value=structuredClone(version);
 const first=value.requirement_atoms[0];first.category='experience';
 first.experience_constraint={duration:{comparator:'GTE',value:3,upper_value:null,unit:'years'},role_mention_id:null,industry_mention_id:null};
 value.mentions.push({...value.mentions[0],id:'bank',entity_type:'INDUSTRY',surface:'Banking'});
 value.requirement_atoms.push({...first,id:'domain',mention_ids:['bank'],experience_constraint:null});
 value.requirement_clauses[0].expression={type:'ANY_OF',atom_id:null,source_text:null,children:[first.id,'domain'].map(atom_id=>({type:'ATOM',atom_id,children:[],source_text:null}))};
 expect(reviewProblems(value)).toEqual(expect.arrayContaining([expect.objectContaining({clauseId:'c1',message:expect.stringContaining('Số năm không thể thay thế')})]));
});

it('scrolls to the real atomless clause instead of the error summary',()=>{
 const value=structuredClone(version);
 value.requirement_clauses.push({...value.requirement_clauses[0],id:'empty-intro',expression:{type:'AMBIGUOUS',atom_id:null,children:[],source_text:'Các yêu cầu sau:'}});
 const scroll=vi.fn();const previous=HTMLElement.prototype.scrollIntoView;HTMLElement.prototype.scrollIntoView=scroll;
 try{
  render(<><JDValidation error={undefined} value={value} problems={reviewProblems(value)}/><RequirementReview value={value} readOnly={false} onChange={vi.fn()}/></>);
  const target=document.querySelector('[data-clause-id="empty-intro"]');
  expect(target).toHaveClass('jd-validation-target');expect(target).toHaveFocus();
  expect(scroll.mock.contexts[0]).toBe(target);
 }finally{HTMLElement.prototype.scrollIntoView=previous;}
});
it('automatically focuses and highlights the erroneous group without a jump button',()=>{
 const value=structuredClone(version);value.requirement_clauses[0].expression={type:'AMBIGUOUS',atom_id:null,children:[value.requirement_clauses[0].expression],source_text:'Python'};
 const target=document.createElement('section');target.dataset.clauseId='c1';target.scrollIntoView=vi.fn();document.body.append(target);
 render(<JDValidation error={undefined} value={value} problems={reviewProblems(value)}/>);
 expect(screen.queryByRole('alert')).not.toBeInTheDocument();expect(screen.queryByText('Cần sửa các mục dưới đây trước khi công bố.')).not.toBeInTheDocument();expect(document.getElementById(target.getAttribute('aria-describedby')!)).toHaveTextContent('Chưa xác định');expect(screen.queryByRole('button',{name:'Đến mục cần sửa'})).not.toBeInTheDocument();expect(target.scrollIntoView).toHaveBeenCalled();expect(target).toHaveClass('jd-validation-target');expect(target).toHaveFocus();target.remove();
});
it('maps a backend atom validation location to its original JD clause',()=>{
 render(<JDValidation error={new ApiError(422,'VALIDATION_ERROR',[{path:['body','requirement_atoms',0,'numeric_constraint','value'],type:'greater_than'}])} value={version}/>);
 expect(screen.getByRole('alert')).toHaveTextContent('điều kiện → 1 → điều kiện số → giá trị');expect(screen.getByRole('alert')).toHaveTextContent('Python');expect(screen.queryByRole('button',{name:'Đến mục cần sửa'})).not.toBeInTheDocument();
});

it('clears highlighting after corrections and navigates again on a repeated submit',()=>{
 const value=structuredClone(version);const problems=[{clauseId:'c1',message:'Sửa nhóm này'}];
 const target=document.createElement('section');target.dataset.clauseId='c1';target.scrollIntoView=vi.fn();document.body.append(target);
 const {rerender,unmount}=render(<JDValidation error={undefined} value={value} problems={problems}/>);
 expect(target).toHaveClass('jd-validation-target');
 rerender(<JDValidation error={undefined} value={value} problems={[]}/>);expect(target).not.toHaveClass('jd-validation-target');expect(target).not.toHaveAttribute('data-validation-message');
 rerender(<JDValidation error={undefined} value={value} problems={[...problems]}/>);expect(target.scrollIntoView).toHaveBeenCalledTimes(2);
 unmount();expect(target).not.toHaveClass('jd-validation-target');target.remove();
});

it('does not tell recruiters that upper experience limits require a minimum comparator',()=>{
 render(<JDValidation error={new ApiError(422,'VALIDATION_ERROR',[{path:['body','requirement_atoms',0,'experience_constraint','duration','comparator'],type:'EXPERIENCE_COMPARATOR_UNSUPPORTED'}])} value={version}/>);
 expect(screen.getByRole('alert')).toHaveTextContent('tối đa');
 expect(screen.getByRole('alert')).not.toHaveTextContent('Kinh nghiệm phải dùng mức tối thiểu, lớn hơn hoặc khoảng thời gian.');
});
