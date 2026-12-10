import {it,expect} from 'vitest';
import {languageItems} from '../pages/Results';
import type {CVExtraction} from '../api/types';

// Shape taken from candidate HS-junior-data-analyst-20261113-160317-146393:
// English is mentioned on three CV lines, producing three line-local facts.
const ev=(text:string,start:number)=>({document_id:'d',text,start,end:start+text.length,section:'SKILLS',block_id:'b',page:1});
const m=(id:string,entity_type:string,surface:string,concept_id:string|null,start:number)=>({id,entity_type,surface,concept_id,canonical_name:surface,normalization_method:'ALIAS',assertion:'STATED',evidence:ev(surface,start)});
const cv={
  mentions:[m('en1','LANGUAGE','English','lang_en',2096),m('en2','LANGUAGE','English','lang_en',2157),m('en3','LANGUAGE','English','lang_en',2330),
    m('ielts','CERTIFICATION','IELTS','cert_ielts',2339),m('vi','LANGUAGE','Vietnamese','lang_vi',2358)],
  employments:[],educations:[],certifications:[],
  languages:[
    {id:'f1',language_mention_id:'en1',proficiency_text:null,certificate_mention_id:null,score:null,assertion:'STATED',evidence:[ev('English',2096)]},
    {id:'f2',language_mention_id:'en2',proficiency_text:null,certificate_mention_id:null,score:null,assertion:'STATED',evidence:[ev('IELTS 6.5; writes reports and reads documentation in English',2104)]},
    {id:'f3',language_mention_id:'en3',proficiency_text:null,certificate_mention_id:'ielts',score:6.5,assertion:'STATED',evidence:[ev('English: IELTS 6.5 (2024)',2330)]},
    {id:'f4',language_mention_id:'vi',proficiency_text:'native',certificate_mention_id:null,score:null,assertion:'STATED',evidence:[ev('Vietnamese: native',2358)]},
  ],
} as unknown as CVExtraction;

it('shows one entry per language with all its evidence and certificate score',()=>{
  const items=languageItems(cv);
  expect(items.map(i=>i.title)).toEqual(['English','Vietnamese']);
  expect(items[0].detail).toBe('IELTS 6.5');
  expect(items[0].evidence.map(e=>e.text)).toEqual(['English','IELTS 6.5; writes reports and reads documentation in English','English: IELTS 6.5 (2024)']);
  expect(items[1].detail).toBe('native');
});

it('keeps different assertions of the same language apart',()=>{
  const learning={...cv,languages:[cv.languages[0],{...cv.languages[1],id:'f5',assertion:'LEARNING'}]} as CVExtraction;
  expect(languageItems(learning)).toHaveLength(2);
});
