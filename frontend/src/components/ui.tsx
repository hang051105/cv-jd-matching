import {labelVi} from '../labels';
import {useEffect, useRef, Children, cloneElement, isValidElement, Fragment, type ReactNode, type InputHTMLAttributes} from 'react';
import {errorText} from '../api/client';
export function Header({title,description,actions}:{title:string;description?:string;actions?:ReactNode}){return <header className="page-header"><div><h1>{title}</h1>{description&&<p className="muted mt-2">{description}</p>}</div>{actions&&<div className="actions">{actions}</div>}</header>;}
export function Card({title,children,meta}:{title?:string;children:ReactNode;meta?:ReactNode}){return <section className="card">{title&&<header className="card-heading"><h2>{title}</h2>{meta&&<span className="muted">{meta}</span>}</header>}{children}</section>;}
export function ErrorAlert({error}:{error:unknown}){return error?<div role="alert" className="alert error">{errorText(error)}</div>:null;}
export function Notice({children}:{children:ReactNode}){return <div role="status" className="alert">{children}</div>;}
export function Loading(){return <p role="status" className="empty">Đang tải dữ liệu…</p>;}
export function Empty({children='Chưa có dữ liệu.'}:{children?:ReactNode}){return <p className="empty">{children}</p>;}
export function Field({label,...props}:InputHTMLAttributes<HTMLInputElement>&{label:string}){return <label className="field"><span>{label}</span><input {...props}/></label>;}
export function Select({label,value,onChange,options,disabled}:{label:string;value:string;onChange:(value:string)=>void;options:readonly string[]|{value:string;label:string}[];disabled?:boolean}){return <label className="field"><span>{label}</span><select value={value} onChange={e=>onChange(e.target.value)} disabled={disabled}>{options.map(v=>typeof v==='string'?<option key={v} value={v}>{labelVi(v)||'Không chọn'}</option>:<option key={v.value} value={v.value}>{v.label}</option>)}</select></label>;}
export function Badge({value}:{value:string}){return <span className="badge" data-status={value}>{labelVi(value)}</span>;}
export function Table({headers,children,mobileCards=false}:{headers:string[];children:ReactNode;mobileCards?:boolean}){
 const rows=mobileCards?Children.map(children,row=>{
  if(!isValidElement<{children?:ReactNode}>(row))return row;
  let column=0;
  const annotate=(nodes:ReactNode):ReactNode=>Children.map(nodes,cell=>{
   if(!isValidElement<{children?:ReactNode;'data-label'?:string}>(cell))return cell;
   if(cell.type==='td')return cloneElement(cell,{'data-label':headers[column++]});
   if(cell.type===Fragment)return cloneElement(cell,{},annotate(cell.props.children));
   return cell;
  });
  return cloneElement(row,{},annotate(row.props.children));
 }):children;
 return <div className={`table-wrap ${mobileCards?'mobile-cards':''}`}><table><thead><tr>{headers.map(h=><th scope="col" key={h}>{h}</th>)}</tr></thead><tbody>{rows}</tbody></table></div>;
}
export function Pager({offset,count,onChange}:{offset:number;count:number;onChange:(n:number)=>void}){return <nav className="actions pagination" aria-label="Phân trang"><button disabled={!offset} onClick={()=>onChange(Math.max(0,offset-50))}>Trước</button><span>Trang {offset/50+1}</span><button disabled={count<50} onClick={()=>onChange(offset+50)}>Sau</button></nav>;}
export function ConfirmDialog({title,children,onCancel,onConfirm,busy,error}:{title:string;children:ReactNode;onCancel:()=>void;onConfirm:()=>void;busy:boolean;error?:unknown}){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{const dialog=ref.current;dialog?.showModal();return()=>dialog?.close();},[]);
  return <dialog ref={ref} onCancel={e=>{e.preventDefault();if(!busy)onCancel();}} aria-labelledby="confirm-title"><h2 id="confirm-title">{title}</h2><div>{children}</div><ErrorAlert error={error}/><div className="actions mt-6"><button autoFocus disabled={busy} onClick={onCancel}>Hủy</button><button className="danger" disabled={busy} onClick={onConfirm}>{busy?'Đang xử lý…':'Xác nhận thao tác'}</button></div></dialog>;
}
export const categoryLabels:Record<string,string>={technical:'Kỹ năng chuyên môn',experience:'Kinh nghiệm',education:'Học vấn',soft_skill:'Kỹ năng mềm',language:'Ngoại ngữ',certification:'Chứng chỉ'};
export function score(value: string|number|null|undefined){return value==null?'Chưa có dữ liệu':Number(value).toLocaleString('vi-VN',{maximumFractionDigits:2});}
export function percent(value: string|number|null|undefined){return value==null?'Chưa có dữ liệu':`${score(Number(value)*100)}%`;}
export function date(value:string|undefined){return value?new Date(value).toLocaleDateString('vi-VN'):'—';}

