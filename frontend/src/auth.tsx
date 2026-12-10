import {createContext,useContext,useEffect,useRef,useState,type ReactNode} from 'react';
import {Navigate,Outlet,useLocation} from 'react-router-dom';
import {api} from './api/services';
import {ApiError,TOKEN_KEY} from './api/client';
import type {User,Role} from './api/types';
import {ErrorAlert,Loading} from './components/ui';
type Session={user:User|null;loading:boolean;error?:unknown;login:(email:string,password:string)=>Promise<User>;logout:()=>void;restore:()=>void};
const Context=createContext<Session|null>(null);
export const useAuth=()=>useContext(Context)!;
function approved(user:User){if(user.account_status!=='APPROVED'||!['ADMIN','RECRUITER'].includes(user.role))throw new ApiError(403,'ACCOUNT_NOT_APPROVED');return user;}
export function AuthProvider({children}:{children:ReactNode}){
  const [user,setUser]=useState<User|null>(null);const [loading,setLoading]=useState(true);const [error,setError]=useState<unknown>();const [retry,setRetry]=useState(0);const generation=useRef(0);
  function logout(){generation.current++;sessionStorage.removeItem(TOKEN_KEY);setUser(null);setLoading(false);setError(undefined);}
  useEffect(()=>{window.addEventListener('cvjd:unauthorized',logout);return()=>window.removeEventListener('cvjd:unauthorized',logout);},[]);
  useEffect(()=>{let active=true;const token=sessionStorage.getItem(TOKEN_KEY);const current=++generation.current;setError(undefined);
    if(!token){setLoading(false);return;}
    setLoading(true);api.me(token).then(approved).then(value=>{if(active&&current===generation.current)setUser(value);}).catch(error=>{if(active&&current===generation.current){setUser(null);setError(error);}}).finally(()=>{if(active&&current===generation.current)setLoading(false);});
    return()=>{active=false;};
  },[retry]);
  async function login(email:string,password:string){const current=++generation.current;const response=await api.login(email,password);const value=approved(await api.me(response.access_token));if(current!==generation.current)throw new ApiError(401,'UNAUTHENTICATED');sessionStorage.setItem(TOKEN_KEY,response.access_token);setUser(value);setError(undefined);return value;}
  return <Context.Provider value={{user,loading,error,login,logout,restore:()=>setRetry(v=>v+1)}}>{children}</Context.Provider>;
}
export function Protected({roles}: {roles:Role[]}){
  const {user,loading,error,restore}=useAuth();const location=useLocation();
  if(loading)return <Loading/>;
  if(error&&sessionStorage.getItem(TOKEN_KEY))return <main className="standalone"><ErrorAlert error={error}/><button onClick={restore}>Thử khôi phục phiên</button></main>;
  if(!user)return <Navigate to="/login" replace state={{from:location.pathname}}/>;
  if(user.must_change_password&&location.pathname!=='/profile')return <Navigate to="/profile" replace/>;
  if(!roles.includes(user.role))return <main className="standalone"><h1>Không có quyền truy cập</h1><p>Tài khoản của bạn không có quyền truy cập trang này.</p></main>;
  return <Outlet/>;
}
