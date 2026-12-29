import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { LockKeyhole, ArrowLeft } from "lucide-react";
import App from "@/App";
import { MobileOverview, MobileShell } from "./MobileShell";
import { connectDesktop } from "@/lib/api";
import { desktopRequest, type Pair } from "./sync";
import { encryptedPages } from "./vault";
import { offlineLedger, type SyncState } from "./offline";

export default function FullApp({host, code, password, close, lock}: Pair & {password:string;close: () => void; lock: () => void}) {
  const [client] = useState(() => new QueryClient({defaultOptions: {
    queries: {networkMode:"always",retry: false, staleTime: 15000, refetchOnWindowFocus: false, refetchInterval: 60000},
    mutations: {networkMode:"always",retry: false},
  }}));
  const [ledger, setLedger] = useState<Awaited<ReturnType<typeof offlineLedger>>>();
  const [state,setState]=useState<SyncState>();
  const [warning, setWarning] = useState("");
  useEffect(() => {
    let open = true;
    let stop=()=>{};
    void encryptedPages(code,password).then(store=>offlineLedger(store,(path,options)=>
      desktopRequest({host, code}, (host, request) =>
        window.__TAURI__!.core.invoke("fetch_forecast", {host, request}), path, options),
      setState,()=>{if(open) void client.invalidateQueries();})).then(service=>{
        if (!open) return service.close();
        const disconnect=connectDesktop(service.request);
        setLedger(service);
        const check=()=>{if (!document.hidden) void service.sync();};
        const timer=window.setInterval(check,30000);
        window.addEventListener("online",check);
        check();
        stop=()=>{clearInterval(timer);window.removeEventListener("online",check);service.close();disconnect();};
      }).catch(()=>{if(open)setWarning("Cannot unlock offline storage. Return to Devices and check device storage.");});
    return () => { open = false; stop(); client.clear(); };
  }, [client, host, code,password]);
  return <div className="mobile-ledger">
    <div className="sticky top-0 z-30 flex h-12 items-center justify-between bg-[#102f32] px-4 text-sm font-semibold text-white">
      <button className="flex h-full items-center gap-2" onClick={close}><ArrowLeft size={17} />Devices</button>
      <span className="text-sm font-bold tracking-tight">Ledgerly</span>
      <button className="flex h-full items-center gap-2" onClick={lock}><LockKeyhole size={16}/>Lock</button>
    </div>
    {warning && <p className="bg-amber-50 p-3 text-sm text-amber-900" role="alert">{warning}</p>}
    {ledger && <div className="flex items-center justify-between gap-2 bg-teal-50 px-4 py-2 text-xs text-teal-950" role="status">
      <span>{!state?"Checking connection…":state.online?state.preparing?"Updating offline copy…":"Connected":"Offline · Saved data"}
        {!state?.online && state?.saved && " · Transactions as of "+new Date(state.saved).toLocaleString()}
        {!!state?.pending && " · "+state.pending+" pending · Totals update after sync"}</span>
      <button className="shrink-0 p-2 font-semibold" onClick={()=>void ledger.sync(true)}>Sync now</button>
    </div>}
    {!!state && (state.error || state.conflicts>0) && <div className="bg-amber-50 p-3 text-sm text-amber-950" role="alert">
      {state.error} {state.conflicts>0 && state.conflicts+" edits not applied. Desktop values kept."}
      <button className="ml-3 font-semibold" onClick={()=>ledger?.dismiss()}>Dismiss</button>
    </div>}
    {ledger && <QueryClientProvider client={client}><MemoryRouter><App Home={MobileOverview} Layout={MobileShell}/></MemoryRouter></QueryClientProvider>}
  </div>;
}
