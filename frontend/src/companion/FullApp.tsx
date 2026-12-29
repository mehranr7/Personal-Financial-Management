import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { LockKeyhole, ArrowLeft } from "lucide-react";
import App from "@/App";
import { MobileOverview, MobileShell } from "./MobileShell";
import { connectDesktop } from "@/lib/api";
import { desktopRequest, type Pair } from "./sync";

export default function FullApp({host, code, close, lock}: Pair & {close: () => void; lock: () => void}) {
  const [client] = useState(() => new QueryClient({defaultOptions: {
    queries: {retry: false, staleTime: 15000, refetchOnWindowFocus: false, refetchInterval: 60000},
    mutations: {retry: false},
  }}));
  const [ready, setReady] = useState(false);
  const [warning, setWarning] = useState("");
  useEffect(() => {
    let open = true;
    const disconnect = connectDesktop(async (path, options) => {
      try {
        const response = await desktopRequest({host, code}, (host, request) =>
          window.__TAURI__!.core.invoke("fetch_forecast", {host, request}), path, options);
        if (!open) throw Error();
        if (response.ok && path === "/health") setWarning("");
        return response;
      } catch {
        const message = options.method && options.method !== "GET"
          ? "Connection lost. Check the desktop before repeating the change."
          : "Check Paired devices on your PC, or return to the offline forecast.";
        if (open) setWarning(message);
        throw Error(message);
      }
    });
    setReady(true);
    return () => { open = false; disconnect(); client.clear(); };
  }, [client, host, code]);
  return <div className="mobile-ledger">
    <div className="sticky top-0 z-30 flex h-12 items-center justify-between bg-[#102f32] px-4 text-sm font-semibold text-white">
      <button className="flex h-full items-center gap-2" onClick={close}><ArrowLeft size={17} />Devices</button>
      <span className="text-sm font-bold tracking-tight">Ledgerly</span>
      <button className="flex h-full items-center gap-2" onClick={lock}><LockKeyhole size={16}/>Lock</button>
    </div>
    {warning && <p className="bg-amber-50 p-3 text-sm text-amber-900" role="alert">{warning}</p>}
    {ready && <QueryClientProvider client={client}><MemoryRouter><App Home={MobileOverview} Layout={MobileShell}/></MemoryRouter></QueryClientProvider>}
  </div>;
}
