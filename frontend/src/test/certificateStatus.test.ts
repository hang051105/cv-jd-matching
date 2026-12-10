import {it,expect} from 'vitest';
import {certificateStatus} from '../lib/certificateStatus';
import type {Mention,CVFact} from '../api/types';
function entry(prefix:string,name='AWS Certified Machine Learning – Specialty'){
 const text=prefix+name;
 const mention:Mention={id:'cert',entity_type:'CERTIFICATION',surface:name,canonical_name:name,concept_id:null,normalization_method:'UNRESOLVED',assertion:'LEARNING',evidence:{document_id:'cv',start:prefix.length,end:text.length,text:name}};
 const fact:CVFact={id:'fact',certification_mention_id:'cert',status:'UNKNOWN',evidence:[{document_id:'cv',start:0,end:text.length,text}]};
 return {mention,fact};
}
it('hides legacy learning hint caused solely by the certificate name',()=>{
 for(const name of ['AWS Certified Machine Learning – Specialty','DeepLearning.AI Deep Learning Specialization – Coursera']){
  const {fact,mention}=entry('2021 ',name);expect(certificateStatus(fact,mention)).toBe('');
  expect(mention.assertion).toBe('LEARNING');
 }
});
it('preserves explicit study or preparation outside the title',()=>{
 for(const prefix of ['Currently learning ','Đang học ','Preparing for ','Chuẩn bị thi ']){
  const {fact,mention}=entry(prefix);expect(certificateStatus(fact,mention)).toBe('Đang học / chuẩn bị thi');
 }
});
it('does not infer obtained status from absent cues',()=>{
 const {fact,mention}=entry('');mention.assertion='UNKNOWN';expect(certificateStatus(fact,mention)).toBe('');
});
