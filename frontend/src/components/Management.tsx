import {useEffect,useRef,type ReactNode} from 'react';
import {Field,Select} from './ui';

export function ManagementToolbar({search,onSearch,placeholder,children,onReset,count,total,onReload,reloadTitle}:{search:string;onSearch:(s:string)=>void;placeholder:string;children?:ReactNode;onReset:()=>void;count:number;total:number;onReload?:()=>void;reloadTitle?:string}){
 return <section className="management-toolbar" aria-label="Tìm kiếm và lọc"><div className="management-filters"><Field label="Tìm kiếm" type="search" placeholder={placeholder} value={search} onChange={e=>onSearch(e.target.value)}/>{children}<button type="button" className="subtle" onClick={onReset}>Đặt lại</button>{onReload&&<button type="button" className="subtle" title={reloadTitle} onClick={onReload}>Tải lại</button>}</div><p className="list-count" role="status">{count} / {total} kết quả</p></section>;
}
export function SortControl({value,onChange}:{value:string;onChange:(v:string)=>void}){
 return <Select label="Sắp xếp" value={value} onChange={onChange} options={[{value:'newest',label:'Mới nhất'},{value:'oldest',label:'Cũ nhất'},{value:'name',label:'Tên A–Z'}]}/>;
}
export function ListPagination({page,total,pageSize=20,onChange}:{page:number;total:number;pageSize?:number;onChange:(p:number)=>void}){
 const pages=Math.max(1,Math.ceil(total/pageSize));
 return <nav className="list-pagination" aria-label="Phân trang"><span>{total?`${page*pageSize+1}–${Math.min(total,(page+1)*pageSize)} / ${total}`:'0 kết quả'}</span><div className="actions"><button disabled={!page} onClick={()=>onChange(page-1)}>Trước</button><span>Trang {page+1} / {pages}</span><button disabled={page+1>=pages} onClick={()=>onChange(page+1)}>Sau</button></div></nav>;
}
export function DetailDialog({title,onClose,children}:{title:string;onClose:()=>void;children:ReactNode}){
 const ref=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const previous=document.activeElement as HTMLElement|null;ref.current?.showModal();return()=>{ref.current?.close();previous?.focus();};},[]);
 return <dialog ref={ref} className="management-detail" aria-label={title} onCancel={e=>{e.preventDefault();onClose();}}><header className="detail-heading"><h2>{title}</h2><button type="button" onClick={onClose}>Đóng</button></header>{children}</dialog>;
}
