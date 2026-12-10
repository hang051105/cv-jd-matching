import {useEffect, useRef, useState, useCallback} from 'react';
export function useLoad<T>(loader:()=>Promise<T>, key:string, pollWhile?:(data:T)=>boolean) {
  const [state,setState]=useState<{data?:T;error?:unknown;loading:boolean}>({loading:true});
  const [revision,setRevision]=useState(0); const fn=useRef(loader); fn.current=loader;
  const polling=useRef(pollWhile);polling.current=pollWhile;
  useEffect(()=>{
    let active=true;let timer:ReturnType<typeof setTimeout>|undefined;
    setState({loading:true});
    const load=async()=>{
      try{const data=await fn.current();if(!active)return;setState({data,loading:false});
        if(polling.current?.(data))timer=setTimeout(load,2500);
      }catch(error){if(active)setState(previous=>({...previous,error,loading:false}));}
    };
    void load();return()=>{active=false;clearTimeout(timer);};
  },[key,revision]);
  return {...state,reload:useCallback(()=>setRevision(v=>v+1),[])};
}
export function useAction() {
  const [busy,setBusy]=useState(false); const [error,setError]=useState<unknown>(); const [success,setSuccess]=useState('');
  const pending=useRef(false);
  async function run<T>(action:()=>Promise<T>, done?:(value:T)=>void) {
    if(pending.current)return; pending.current=true; setBusy(true);setError(undefined);setSuccess('');
    try { const result=await action();done?.(result); } catch(error){setError(error);} finally {pending.current=false;setBusy(false);}
  }
  return {busy,error,success,setSuccess,run};
}
