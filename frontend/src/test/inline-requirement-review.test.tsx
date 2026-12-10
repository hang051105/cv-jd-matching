import {render,screen,fireEvent} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {RequirementReview} from '../components/RequirementReview';
import type {Expression} from '../api/types';
import {version} from './fixtures';

function fixture(nested:boolean){
 const value=structuredClone(version);
 const labels=['n8n','Make','Zapier','Google Apps Script'];
 const source={...version.mentions[0].evidence,text:labels.join('/'),end:labels.join('/').length};
 value.mentions=labels.map((label,i)=>({...version.mentions[0],id:'m'+i,surface:label,canonical_name:null,concept_id:null,normalization_method:'UNRESOLVED',evidence:{...source,text:label,start:source.text.indexOf(label),end:source.text.indexOf(label)+label.length}}));
 value.requirement_atoms=labels.map((_,i)=>({...version.requirement_atoms[0],id:'a'+i,mention_ids:['m'+i],evidence:[source]}));
 const leaf=(i:number):Expression=>({type:'ATOM',atom_id:'a'+i,children:[],source_text:null});
 const children=nested?[leaf(0),leaf(1),leaf(2),{type:'OPEN_ANY_OF' as const,atom_id:null,children:[leaf(3)],source_text:null}]:labels.map((_,i)=>leaf(i));
 value.requirement_clauses=[{...version.requirement_clauses[0],expression:{type:'ANY_OF',atom_id:null,children,source_text:source.text},evidence:[source]}];
 value.mentions[1].semantic_suggestions=[{concept_id:'make',canonical:'Make (Automation Platform)',entity_type:'TECHNICAL_SKILL',similarity:.9,model:'fixture',taxonomy_version:value.taxonomy_version}];
 return value;
}

for(const nested of [false,true]){
 it(`opens review directly after the clicked chip, before later skills (nested=${nested})`,()=>{
  const value=fixture(nested);const change=vi.fn();
  render(<RequirementReview value={value} taxonomyVersion={value.taxonomy_version} readOnly={false} onChange={change}/>);
  const make=screen.getByRole('button',{name:'Make'});
  fireEvent.click(make);
  const panel=document.querySelector('.term-inline-review')!;
  expect(panel.previousElementSibling).toBe(make.closest('.chip'));
  expect(panel).toHaveTextContent('Concept liên quan');
  expect(panel.compareDocumentPosition(screen.getByRole('button',{name:'Zapier'}))&Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(make).toHaveAttribute('aria-expanded','true');
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Zapier'}));
  expect(document.querySelectorAll('.term-inline-review')).toHaveLength(1);
  expect(document.querySelector('.term-inline-review')!.previousElementSibling).toBe(screen.getByRole('button',{name:'Zapier'}).closest('.chip'));
  expect(make).toHaveAttribute('aria-expanded','false');
  fireEvent.click(screen.getByRole('button',{name:'Zapier'}));
  expect(document.querySelector('.term-inline-review')).not.toBeInTheDocument();
 });
}

it('selects a semantic suggestion from inline review without changing the condition tree',()=>{
 const value=fixture(true);const change=vi.fn();
 render(<RequirementReview value={value} taxonomyVersion={value.taxonomy_version} readOnly={false} onChange={change}/>);
 fireEvent.click(screen.getByRole('button',{name:'Make'}));
 fireEvent.click(screen.getByRole('button',{name:'Make (Automation Platform)'}));
 const next=change.mock.lastCall![0];
 expect(next.mentions.find((m:{id:string})=>m.id==='m1').concept_id).toBe('make');
 expect(next.requirement_clauses).toEqual(value.requirement_clauses);
 expect(document.querySelector('.term-inline-review')).not.toBeInTheDocument();
});
