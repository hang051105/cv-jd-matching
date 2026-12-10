import type {CVFact,Mention} from '../api/types';

// Old snapshots may have mistaken words inside a certificate title for cues.
// Hide that unsupported display hint without rewriting extraction or scores.
export function certificateStatus(fact:CVFact,mention?:Mention):string {
  const pending=fact.status==='PREPARING'||['LEARNING','PREPARING'].includes(mention?.assertion||'');
  if(pending){
    if(!mention)return 'Đang học / chuẩn bị thi';
    const context=fact.evidence.map(e=>{
      if(e.document_id!==mention.evidence.document_id)return e.text;
      const start=Math.max(e.start,mention.evidence.start),end=Math.min(e.end,mention.evidence.end);
      return start<end?e.text.slice(0,start-e.start)+' '.repeat(end-start)+e.text.slice(end-e.start):e.text;
    }).join(' ');
    return /\b(?:currently learning|learning|preparing(?: for)?)\b|đang học|đang tìm hiểu|tự học|đang ôn|ôn thi|chuẩn bị thi/i.test(context)?'Đang học / chuẩn bị thi':'';
  }
  return ['ASPIRATIONAL','NEGATED'].includes(mention?.assertion||'')?'Chưa hoàn thành':'';
}
