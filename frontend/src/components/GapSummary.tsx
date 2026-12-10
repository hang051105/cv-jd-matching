import {Card,categoryLabels} from './ui';

export function GapSummary({items}:{items:string[]}){
 const groups=new Map<string,{detail:string;names:string[]}[]>();
 for(const text of items){
  const colon=text.indexOf(':');const heading=colon<0?'Yêu cầu khác':text.slice(0,colon);
  const separator=heading.indexOf(' - ');const category=separator<0?heading:heading.slice(0,separator);
  const detail=separator<0?'Cần kiểm tra':heading.slice(separator+3);
  const names=colon<0?[text]:text.slice(colon+1).split(', ').map(n=>n.trim()).filter(Boolean);
  const rows=groups.get(category)||[];rows.push({detail,names});groups.set(category,rows);
 }
 const order=['technical','experience','education','soft_skill','language','certification'].map(k=>categoryLabels[k]);
 const statuses=['thiếu','chỉ có kỹ năng liên quan','đáp ứng một phần','đang học','chưa chấm được'];
 const index=(list:string[],value:string)=>{const i=list.indexOf(value);return i<0?list.length:i;};
 return <Card title="Cần bổ sung">{[...groups].sort(([a],[b])=>index(order,a)-index(order,b)).map(([category,rows])=><section className="gap-category" key={category}><h3>{category}</h3>{rows.sort((a,b)=>index(statuses,a.detail)-index(statuses,b.detail)).map(({detail,names},i)=><div className="gap-group" key={i}><p>{detail.charAt(0).toLocaleUpperCase()+detail.slice(1)}</p><div className="chip-row">{names.map(name=><span className="chip gap-chip" key={name}>{name}</span>)}</div></div>)}</section>)}</Card>;
}
