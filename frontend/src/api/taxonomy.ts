import {request,json} from './client';
export type TaxonomyVersion = {version:string;status:string;is_default?:boolean;base_version?:string;change_note?:string;concept_count:number;change_count?:number;changes?:{added:number;removed:number;modified:number}};
export type Concept = {concept_id:string;entity_type:string;canonical:string;aliases:string[];group:string|null;relations?:{type:string;target_concept_id:string}[];review?:{status?:string}};
export type ConceptInput = Omit<Concept,'concept_id'|'review'> & {review_status:string;same_meaning:boolean};
export type Proposal={id:string;status?:string;term:string;suggested_entity_type:string|null;detected_entity_type?:string;occurrence_count?:number;document_count?:number;source_types?:string[];sources:{selected_concept_id?:string;selected_concept_label?:string;source_type?:string;job_id?:string;job_code?:string;version_number?:number;version_numbers?:number[];document_id?:string;section?:string;page?:number;context?:string;text:string}[]};
const root='/admin/taxonomy';const enc=encodeURIComponent;
export const taxonomyApi={
 suggestions:(id:string,version:string,kind='')=>request<{concept_id:string;canonical:string;entity_type:string;similarity:number}[]>(`${root}/proposals/${enc(id)}/suggestions?version=${enc(version)}${kind?'&kind='+enc(kind):''}`),
 proposals:(offset=0)=>request<Proposal[]>(`${root}/proposals?offset=${offset}`),
 reviewProposal:(id:string,body:{action:'ACCEPT'|'MERGE'|'REJECT';version?:string;concept?:ConceptInput;target_concept_id?:string;relations?:{type:string;target_concept_id:string}[]})=>request(`${root}/proposals/${enc(id)}/review`,{method:'POST',body:json(body)}),
 overview:()=>request<{default:TaxonomyVersion|null;draft:TaxonomyVersion|null;history:TaxonomyVersion[]}>(`${root}/overview`),
 concepts:(version:string)=>request<Concept[]>(`${root}/${enc(version)}/concepts`),
 clone:(version:string,base_version:string,change_note:string)=>request(`${root}/draft`,{method:'POST',body:json({version,base_version,change_note})}),
 action:(version:string,action:'validate'|'publish'|'discard'|'default')=>request(`${root}/${enc(version)}/${action}`,{method:'POST'}),
 save:(version:string,body:ConceptInput,id?:string)=>request(`${root}/${enc(version)}/concepts${id?'/'+enc(id):''}`,{method:id?'PUT':'POST',body:json(body)}),
 remove:(version:string,id:string)=>request(`${root}/${enc(version)}/concepts/${enc(id)}`,{method:'DELETE'}),
 merge:(version:string,survivor_id:string,removed_id:string)=>request(`${root}/${enc(version)}/merge`,{method:'POST',body:json({survivor_id,removed_id,equivalent_meaning_confirmed:true})}),
};
