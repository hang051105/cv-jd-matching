import {it,expect} from 'vitest';
import {certificateItems} from '../pages/Results';
import type {CVExtraction} from '../api/types';

// Shape taken from candidate HS-junior-data-analyst-20261113-160317-146393:
// "IELTS 6.5" appears on a SKILLS line and a LANGUAGES line.
const ev=(text:string,start:number)=>({document_id:'d',text,start,end:start+text.length,section:'SKILLS',block_id:'b',page:1});
const m=(id:string,surface:string,concept_id:string|null,start:number)=>({id,entity_type:'CERTIFICATION',surface,concept_id,canonical_name:concept_id?surface:null,normalization_method:'ALIAS',assertion:'STATED',evidence:ev(surface,start)});
const cv={
  mentions:[m('i1','IELTS','cert_ielts',2104),m('g','Google Data Analytics Certificate (2024)',null,2275),m('i2','IELTS','cert_ielts',2339)],
  employments:[],educations:[],languages:[],
  certifications:[
    {id:'c1',certification_mention_id:'i1',status:'UNKNOWN',score:6.5,evidence:[ev('IELTS 6.5; writes reports and reads documentation in English',2104)]},
    {id:'c2',certification_mention_id:'g',status:'OBTAINED',score:null,evidence:[ev('Google Data Analytics Certificate (2024)',2275)]},
    {id:'c3',certification_mention_id:'i2',status:'UNKNOWN',score:6.5,evidence:[ev('English: IELTS 6.5 (2024)',2330)]},
  ],
} as unknown as CVExtraction;

it('shows a certificate mentioned on several lines once, with its score and all evidence',()=>{
  const items=certificateItems(cv);
  expect(items.map(i=>[i.title,i.detail])).toEqual([['IELTS','6.5'],['Google Data Analytics Certificate (2024)','']]);
  expect(items[0].evidence.map(e=>e.text)).toEqual(['IELTS 6.5; writes reports and reads documentation in English','English: IELTS 6.5 (2024)']);
});

it('keeps different scores or statuses of the same certificate apart',()=>{
  const c=cv.certifications;
  expect(certificateItems({...cv,certifications:[c[0],{...c[2],score:6}]} as CVExtraction)).toHaveLength(2);
  expect(certificateItems({...cv,certifications:[c[0],{...c[2],status:'PREPARING'}]} as CVExtraction)).toHaveLength(2);
});
