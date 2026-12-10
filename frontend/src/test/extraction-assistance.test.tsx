import {render,screen,fireEvent} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {ExtractionAssistance} from '../components/ExtractionAssistance';
import {version,evidence} from './fixtures';

it('keeps semantic section proposals inactive until explicitly applied',()=>{
 const value=structuredClone(version);value.requirement_clauses[0].requiredness='INFORMATIONAL';
 value.review_items=[{id:'section',message:'SEMANTIC_SECTION_SUGGESTION: Talent blueprint',source_id:'doc',mandatory:false,resolved:false,details:{suggested_section:'requirements',clause_ids:['c1'],evidence:{...evidence,text:'Talent blueprint'}}}];
 const onChange=vi.fn();render(<ExtractionAssistance value={value} readOnly={false} onChange={onChange}/>);
 expect(onChange).not.toHaveBeenCalled();fireEvent.click(screen.getByRole('button',{name:'Áp dụng phân loại'}));
 const next=onChange.mock.calls[0][0];expect(next.requirement_clauses[0].requiredness).toBe('REQUIRED');expect(next.review_items[0].details.review_status).toBe('ACCEPTED');expect(value.requirement_clauses[0].requiredness).toBe('INFORMATIONAL');
});

it('rejects a proposal without activating its criteria',()=>{
 const value=structuredClone(version);value.requirement_clauses[0].requiredness='INFORMATIONAL';value.review_items=[{id:'s',message:'SEMANTIC_SECTION_SUGGESTION: title',source_id:'doc',mandatory:false,resolved:false,details:{clause_ids:['c1']}}];
 const onChange=vi.fn();render(<ExtractionAssistance value={value} readOnly={false} onChange={onChange}/>);fireEvent.click(screen.getByRole('button',{name:'Bỏ qua gợi ý'}));expect(onChange.mock.calls[0][0].requirement_clauses[0].requiredness).toBe('INFORMATIONAL');expect(onChange.mock.calls[0][0].review_items[0].details.review_status).toBe('REJECTED');
});

it('keeps source coverage diagnostics out of recruiter tasks',()=>{
 const value=structuredClone(version);
 value.review_items=['UNEXPLAINED_SPAN: Basic understanding','EXTRACTION_COVERAGE: concepts'].map((message,i)=>({id:String(i),source_id:'c1',message,mandatory:false,resolved:false,details:{evidence}}));
 const onChange=vi.fn();const {container}=render(<ExtractionAssistance value={value} readOnly={false} onChange={onChange}/>);
 expect(container.textContent).toBe('');expect(onChange).not.toHaveBeenCalled();
});

it.each([false,true])('does not display retained non-scoring source (readOnly=%s)',readOnly=>{
 const value=structuredClone(version);
 value.review_items=[{id:'metadata',source_id:'c1',message:'NON_SCORING_METADATA: Am hiểu nghiệp vụ ngân hàng',mandatory:false,resolved:true,details:{policy:'DOMAIN_KNOWLEDGE_NOT_SCORED_V1',ignored_kind:'DOMAIN_KNOWLEDGE',evidence:{...evidence,text:'Am hiểu nghiệp vụ ngân hàng'}}}];
 const onChange=vi.fn();render(<ExtractionAssistance value={value} readOnly={readOnly} onChange={onChange}/>);
 expect(screen.queryByRole('region',{name:'Thông tin không chấm điểm'})).not.toBeInTheDocument();
 expect(screen.queryByText(/Am hiểu nghiệp vụ ngân hàng/)).not.toBeInTheDocument();
 expect(screen.queryByRole('button')).not.toBeInTheDocument();
 expect(onChange).not.toHaveBeenCalled();
});

