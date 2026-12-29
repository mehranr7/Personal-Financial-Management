import { useEffect, useRef, useState } from "react";
import { ArrowRight, Fingerprint, LockKeyhole, MonitorSmartphone, Plus, ScanLine, ShieldCheck } from "lucide-react";
import { Button, Input } from "@/components/ui";
import { seal, unlock, type Saved } from "./sync";
import { pickingFile } from "./files";

export const legacy = "ledgerly.forecast.v1";
const prefix = "ledgerly.device.";
const last = "ledgerly.active";
export const deviceAction = (action: string) => window.__TAURI__!.core.invoke("device_action", {action});

export function invitation(text: string) {
  const data = JSON.parse(text);
  if (data.app !== "ledgerly" || data.v !== 1 || typeof data.name !== "string" ||
      typeof data.code !== "string" || !/^[0-9a-f]{32}$/i.test(data.code) ||
      typeof data.host !== "string" || !/^\d{1,3}(\.\d{1,3}){3}$/.test(data.host)) throw Error();
  return {host: data.host, code: data.code, name: data.name.slice(0,40)};
}

type Vault = {password: string; selected: string; entries: Record<string, Saved>};
export type DeviceProps = {cache: string; password: string; initial?: Saved; lock: () => void; home: () => void};

export function DeviceHome({session: Session}: {session: React.ComponentType<DeviceProps>}) {
  const [vault, setVault] = useState<Vault>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [old, setOld] = useState(!!localStorage.getItem(legacy));
  const scanning = useRef(false);
  const epoch = useRef(0);

  function lock() {
    epoch.current++;
    setVault(undefined);
    setError("");
  }
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    function background() {
      clearTimeout(timer);
      if (!document.hidden) return;
      if (pickingFile() || scanning.current) timer = setTimeout(lock, 120000);
      else if (vault) lock();
    }
    document.addEventListener("visibilitychange", background);
    return () => {clearTimeout(timer); document.removeEventListener("visibilitychange", background);};
  }, [vault]);

  async function load(password: string, selectLast: boolean, previous?: string) {
    const id = epoch.current;
    const entries: Record<string, Saved> = {};
    if (previous) {
      const saved = await unlock(localStorage.getItem(legacy)!, previous);
      if (id !== epoch.current) return;
      localStorage.setItem(prefix + "original", await seal({...saved, name:"My desktop"}, password));
      localStorage.removeItem(legacy);
      setOld(false);
    }
    for (const slot of Object.keys(localStorage).filter(k => k.startsWith(prefix))) {
      entries[slot] = await unlock(localStorage.getItem(slot)!, password);
    }
    if (id !== epoch.current || document.hidden) return;
    const active = localStorage.getItem(last) || "";
    const keys = Object.keys(entries);
    setVault({password, entries, selected: selectLast ? (entries[active] ? active : keys.length === 1 ? keys[0] : "") : ""});
  }

  async function open(previous?: string) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const secret = await deviceAction("unlock");
      await load(secret, true, previous);
    } catch {
      setError(old ? "Check the previous passphrase and confirm your screen lock." :
        "Unlock cancelled or unavailable. Use Android 11 or later with a secure screen lock.");
    } finally {setBusy(false);}
  }

  const slot = vault?.selected;
  if (vault && slot) return <Session key={slot} cache={slot} initial={vault.entries[slot]} password={vault.password}
    lock={lock} home={() => {void load(vault.password,false).catch(lock);}} />;

  return <main className="mx-auto flex min-h-[100dvh] max-w-lg flex-col bg-[#f2f7f6]">
    <div className="rounded-b-[2.4rem] bg-[#0d3436] px-7 pb-16 pt-[max(3.5rem,env(safe-area-inset-top))] text-white">
      <div className="flex items-center justify-between">
        <span className="text-xl font-extrabold tracking-tight">Ledgerly</span>
        {vault ? <button aria-label="Lock" className="p-3" onClick={lock}><LockKeyhole size={21}/></button> : <ShieldCheck className="text-teal-200"/>}
      </div>
      <h1 className="mt-12 text-3xl font-semibold tracking-tight">{vault ? "Your desktops" : "Private by design"}</h1>
      <p className="mt-2 text-sm leading-6 text-teal-100">{vault ? "Switch ledgers or scan a new code." : "Unlock your financial overview with your device."}</p>
    </div>
    <div className="mx-5 -mt-9 grid gap-3">
      {!vault ? <form className="rounded-3xl border bg-white p-6 text-center shadow-card"
        onSubmit={e => {e.preventDefault(); void open(old ? String(new FormData(e.currentTarget).get("old")) : undefined);}}>
        <Fingerprint className="mx-auto my-6 text-primary" size={70} strokeWidth={1.3}/>
        {old && <label className="mb-4 block text-left text-sm">Enter your old passphrase once to migrate this device<Input type="password" autoComplete="off" name="old" required /></label>}
        <Button type="submit" className="h-14 w-full rounded-2xl" disabled={busy}>{busy ? "Unlocking…" : "Unlock Ledgerly"}</Button>
        <p className="mt-3 text-xs text-muted-foreground">Fingerprint or device screen lock</p>
        {old && <button type="button" className="mt-5 text-xs text-red-700" onClick={()=>{
          if (window.confirm("Remove the old local copy including unsent changes?")) {localStorage.removeItem(legacy);setOld(false);}
        }}>Remove old copy</button>}
      </form> : <>
        {Object.entries(vault.entries).map(([id,entry]) => <button key={id}
          className="flex items-center gap-4 rounded-2xl border bg-white p-5 text-left shadow-card"
          onClick={() => {localStorage.setItem(last,id); setVault({...vault,selected:id});}}>
          <MonitorSmartphone className="text-primary"/><span className="flex-1"><strong>{entry.name || entry.host}</strong>
          <span className="block text-xs text-muted-foreground">{entry.host} · {entry.full ? "Full access" : entry.review ? "Review" : "Forecast"}</span>
          {!!entry.pending?.length && <span className="text-xs text-amber-700">{entry.pending.length} pending</span>}</span><ArrowRight size={18}/></button>)}
        <Button className="h-14 rounded-2xl" disabled={busy} onClick={async () => {
          scanning.current=true; setBusy(true); setError("");
          const id=epoch.current;
          try {
            const info=invitation(await deviceAction("scan"));
            if (id!==epoch.current) return;
            const found = Object.keys(vault.entries).find(k => vault.entries[k].code === info.code);
            const selected = found || prefix + crypto.randomUUID();
            const cached=vault.entries[selected];
            if (cached) localStorage.setItem(selected,await seal({...cached,...info},vault.password));
            if (id!==epoch.current) return;
            setVault({...vault,selected,entries:{...vault.entries,[selected]:cached ? {...cached,...info} :
              {...info,revision:0,forecast:{currency:"EUR",version:1,months:[]}}}});
          } catch {setError("Scan the private QR from Paired devices on your desktop.");}
          finally {scanning.current=false;setBusy(false);}
        }}>{Object.keys(vault.entries).length ? <Plus/> : <ScanLine/>}Scan desktop QR</Button>
        <p className="px-3 text-sm leading-6 text-muted-foreground">Open Start Companion Sync on your PC. Choose Add and pair, then scan the code on the same Wi-Fi.</p>
      </>}
      <p role="status" className="text-center text-sm text-red-700">{error}</p>
    </div>
  </main>;
}
