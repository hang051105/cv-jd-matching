import {render,screen,fireEvent} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {ExtractionAssistance} from '../components/ExtractionAssistance';
import {hasBlockingReview} from '../components/RequirementReview';
import {version} from './fixtures';

it('chooses one Tester scope without combining manual and automation requirements',()=>{
 const value=structuredClone(version);value.requirement_clauses[0]={...value.requirement_clauses[0],scope:'manual',requiredness:'INFORMATIONAL'};
 value.requirement_clauses.push({...value.requirement_clauses[0],id:'auto',scope:'automation'});
 value.review_items=[{id:'scope',message:'BRANCH_SCOPE_REQUIRED: select',source_id:'doc',mandatory:true,resolved:false,details:{branches:['manual','automation'],original_requiredness:{c1:'REQUIRED',auto:'PREFERRED'}}}];
 const onChange=vi.fn();render(<ExtractionAssistance value={value} readOnly={false} onChange={onChange}/>);
 fireEvent.change(screen.getByLabelText('Vị trí áp dụng'),{target:{value:'automation'}});
 const next=onChange.mock.calls[0][0];expect(next.requirement_clauses[0].requiredness).toBe('INFORMATIONAL');expect(next.requirement_clauses[1].requiredness).toBe('PREFERRED');expect(next.review_items[0].resolved).toBe(true);
});

it('a source-backed auto semantic concept does not require per-concept confirmation',()=>{
 const value=structuredClone(version);value.mentions[0]={...value.mentions[0],normalization_method:'SEMANTIC',canonical_name:'Python',semantic_suggestions:[]};
 expect(hasBlockingReview(value)).toBe(false);
});
