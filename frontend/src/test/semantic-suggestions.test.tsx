import {render,screen,fireEvent} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {CustomRequirementReview} from '../components/CustomRequirementReview';
import {version} from './fixtures';
it('does not show a legacy top-k approval queue, but keeps deliberate editing',()=>{
 const value=structuredClone(version);
 value.mentions[0]={...value.mentions[0],surface:'giao tiếp',concept_id:null,normalization_method:'UNRESOLVED',semantic_suggestions:[{concept_id:'communication',canonical:'Communication',entity_type:'SOFT_SKILL',similarity:.91,model:'fixture',taxonomy_version:value.taxonomy_version}]};
 const onChange=vi.fn();render(<CustomRequirementReview atom={value.requirement_atoms[0]} value={value} sources={[]} taxonomyVersion={value.taxonomy_version} readOnly={false} onChange={onChange} onClose={vi.fn()}/>);
 expect(screen.queryByRole('button',{name:/91% tương đồng/})).not.toBeInTheDocument();
 expect(screen.getByRole('button',{name:'Chọn thuật ngữ có sẵn'})).toBeInTheDocument();expect(onChange).not.toHaveBeenCalled();
});

it('shows the full original JD sentence inside custom review',()=>{
 const value=structuredClone(version);const source={...value.mentions[0].evidence,text:'Basic understanding of Python and testing processes.',end:51};
 render(<CustomRequirementReview atom={value.requirement_atoms[0]} value={value} sources={[source]} readOnly={false} onChange={vi.fn()} onClose={vi.fn()}/>);
 expect(screen.getByLabelText('Câu gốc trong JD')).toHaveTextContent(source.text);
});

it('shows at most four concepts and selecting one preserves the original source',()=>{
 const value=structuredClone(version);value.mentions[0].concept_id=null;
 value.mentions[0].semantic_suggestions=Array.from({length:6},(_,i)=>({concept_id:'c'+i,canonical:'Concept '+i,entity_type:'TECHNICAL_SKILL',similarity:.75,model:'fixture',taxonomy_version:value.taxonomy_version}));
 const onChange=vi.fn();const onClose=vi.fn();render(<CustomRequirementReview atom={value.requirement_atoms[0]} value={value} sources={value.requirement_clauses[0].evidence} taxonomyVersion={value.taxonomy_version} readOnly={false} onChange={onChange} onClose={onClose}/>);
 expect(screen.getAllByRole('button',{name:/^Concept /})).toHaveLength(4);
 expect(onChange).not.toHaveBeenCalled();fireEvent.click(screen.getByRole('button',{name:'Concept 1'}));
 const [atom,mention]=onChange.mock.calls[0];expect(atom.selected_concept_id).toBe('c1');expect(mention.evidence).toEqual(value.mentions[0].evidence);expect(mention.surface).toBe(value.mentions[0].surface);expect(mention.normalization_method).toBe('RECRUITER_SELECTED');expect(onClose).toHaveBeenCalled();
});
it('does not show suggestions belonging to another taxonomy version',()=>{
 const value=structuredClone(version);value.mentions[0].concept_id=null;value.mentions[0].semantic_suggestions=[{concept_id:'old',canonical:'Stale concept',entity_type:'TECHNICAL_SKILL',similarity:.8,model:'fixture',taxonomy_version:'old-version'}];
 render(<CustomRequirementReview atom={value.requirement_atoms[0]} value={value} sources={[]} taxonomyVersion={value.taxonomy_version} readOnly={false} onChange={vi.fn()} onClose={vi.fn()}/>);expect(screen.queryByRole('button',{name:'Stale concept'})).not.toBeInTheDocument();
});
