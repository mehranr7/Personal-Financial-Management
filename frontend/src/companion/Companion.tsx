import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { pickingFile } from "./files";
import { forgetPages } from "./vault";
import { LockKeyhole, RefreshCw, Smartphone } from "lucide-react";
import { Button, Input, Select } from "@/components/ui";
import { formatMoney } from "@/lib/utils";
import { ForecastCard } from "./ForecastCard";
import { refresh, seal, unlock, type Saved } from "./sync";

declare global {
  interface Window {
    __TAURI__?: { core: { invoke: (name: string, args: Record<string, string>) => Promise<string> } };
  }
}

import { DeviceHome, legacy, type DeviceProps } from "./DeviceHome";
const FullApp = lazy(() => import("./FullApp"));
const fetchSnapshot = (host: string, request: string) =>
  window.__TAURI__!.core.invoke("fetch_forecast", {host, request});

export function Companion() {
  return /Android/i.test(navigator.userAgent) ? <DeviceHome session={Session} /> : <Session />;
}

function Session({cache = legacy, password: deviceKey, initial, home, lock: deviceLock}: Partial<DeviceProps>) {
  const [address, setAddress] = useState(initial?.host || "");
  const [editing, setEditing] = useState(false);
  const started = useRef(false);
  const firstConnection = useRef(!initial?.full);
  const [live, setLive] = useState(!!initial?.full && !initial.pending?.length);
  const [saved, setSaved] = useState<Saved | undefined>(initial?.revision ? initial : undefined);
  const [selected, select] = useState("");
  const [stored, setStored] = useState(() => !!localStorage.getItem(cache));
  const [pairing, setPairing] = useState(!stored);
  const [message, status] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef(false);
  const generation = useRef(0);
  const pass = useRef(deviceKey || "");
  const form = useRef<HTMLFormElement>(null);

  function lock() {
    setLive(false);
    generation.current++;
    if (deviceLock) return deviceLock();
    pass.current = "";
    setSaved(undefined);
    setPairing(!localStorage.getItem(cache));
    form.current?.reset();
    status("");
  }

  useEffect(() => () => {generation.current++; pass.current = "";}, []);

  async function run(fields?: FormData, host?: string) {
    if (active.current) return;
    active.current = true;
    setBusy(true);
    const id = generation.current;
    try {
      const password = deviceKey || (fields ? String(fields.get("password")) : pass.current);
      if (fields && !pairing) {
        const previous = await unlock(localStorage.getItem(cache)!, password);
        if (generation.current !== id) return;
        pass.current = password;
        setSaved(previous);
        status("Offline copy · checking desktop");
        return;
      }
      const pair = deviceKey && initial ? {...initial, host:host || address} : fields ? {host: String(fields.get("host")).trim(), code: String(fields.get("code"))} : saved;
      if (!pair) return;
      if (!deviceKey && fields && password !== fields.get("repeat")) {
        status("Passphrases must match.");
        return;
      }
      const next = await refresh(pair, fetchSnapshot, saved?.revision, fields ? [] : saved?.pending);
      if (fields && saved?.pending?.length) {
        if (!next.review || !saved.pending.every(edit => next.review?.rows.some(row => row.id === edit.id))) {
          status("Pending purchases not found. Pair with the same desktop in EDIT mode.");
          return;
        }
        next.pending = saved.pending;
      }
      next.name = initial?.name;
      const text = await seal(next, password);
      if (generation.current !== id) return;
      localStorage.setItem(cache, text);
      if (deviceKey) localStorage.setItem("ledgerly.active", cache);
      pass.current = password;
      setEditing(false);
      setStored(true);
      setSaved(next);
      setPairing(false);
      if (deviceKey && firstConnection.current && next.full && !next.pending?.length && !next.review?.conflicts.length) setLive(true);
      firstConnection.current = false;
      status(next.review?.conflicts.length ? "Desktop changes kept · "+next.review.conflicts.length+" edits skipped" : next.pending?.length ? "Changes pending · review purchases below" : "Up to date");
    } catch {
      if (generation.current !== id) return;
      firstConnection.current = false;
      status(fields ? (pairing ? "Could not pair. Check the Wi-Fi, address, code and device storage." :
        "Could not unlock this copy. Check the passphrase.") : "Offline · showing last saved forecast");
    } finally {
      active.current = false;
      setBusy(false);
    }
  }

  async function queue(id: string, base: string, choice: string) {
    if (!saved || active.current) return;
    const pending = (saved.pending ?? []).filter(e => e.id !== id);
    if (choice) pending.push({id, base, choice});
    const next = {...saved, pending};
    active.current = true;
    setBusy(true);
    const session = generation.current;
    try {
      const text = await seal(next, pass.current);
      if (session !== generation.current) return;
      localStorage.setItem(cache, text);
      setSaved(next);
      status(pending.length ? "Saved locally · sync pending" : "Pending change removed");
    } catch {
      status("Could not save your change on this device.");
    } finally {
      active.current = false;
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!saved || pairing || live) return;
    const sync = () => { if (!document.hidden) void run(); };
    if (message.startsWith("Offline copy") || (initial && !started.current)) {started.current = true; sync();}
    const timer = window.setInterval(sync, 120000);
    window.addEventListener("online", sync);
    return () => { clearInterval(timer); window.removeEventListener("online", sync); };
  }, [saved, pairing, live, address]);

  useEffect(() => {
    if (deviceKey) return;
    let timer: ReturnType<typeof setTimeout>;
    const hide = () => {
      clearTimeout(timer);
      if (!document.hidden) return;
      if (pickingFile()) timer = setTimeout(lock, 120000);
      else lock();
    };
    document.addEventListener("visibilitychange", hide);
    return () => { clearTimeout(timer); document.removeEventListener("visibilitychange", hide); };
  }, []);

  useEffect(()=>{
    if (live || !home) return;
    function back(event:Event) {
      event.preventDefault();
      if (busy) return;
      if (editing) {setEditing(false); setAddress(saved?.host || "");}
      else home?.();
    }
    window.addEventListener("ledgerly-back",back);
    return ()=>window.removeEventListener("ledgerly-back",back);
  },[live,home,busy,editing,saved]);

  if (live && saved?.full) return <Suspense fallback={<p role="status">Opening ledger…</p>}>
    <FullApp host={saved.host} code={saved.code} password={pass.current} lock={lock} close={() => {
      setLive(false); void run();
    }} />
  </Suspense>;

  return <main className="mx-auto max-w-md px-4 py-8">
    <header className="mb-5 flex items-center justify-between">
      <div><p className="eyebrow">Ledgerly · Companion</p>
        <h1 className="mt-1 text-2xl font-bold">{pairing ? "Pair desktop" : saved ? "Monthly outlook" : "Unlock forecast"}</h1>
      </div>
      {saved ? <Button variant="outline" aria-label="Lock" onClick={lock}><LockKeyhole /></Button> : <Smartphone />}
    </header>
    {home && <div className="mb-4 flex justify-between text-sm font-semibold text-primary">
      <button disabled={busy} onClick={home}>‹ Desktops</button>
      {saved && <button onClick={()=>setEditing(!editing)}>{address} · Edit</button>}
    </div>}
    {editing && <form className="mb-4 flex gap-2" onSubmit={e=>{e.preventDefault(); const ip=String(new FormData(e.currentTarget).get("ip")).trim(); setAddress(ip); void run(undefined,ip);}}>
      <Input name="ip" aria-label="Desktop address" defaultValue={address} required/><Button disabled={busy}>Connect</Button>
    </form>}
    {saved && !pairing ? <>
      {saved.full ? <div className="mb-5">
        <Button className="h-12 w-full" disabled={busy || !!saved.pending?.length} onClick={() => setLive(true)}>Open full Ledgerly</Button>
        <p className="mt-2 text-xs text-muted-foreground">{saved.pending?.length
          ? "Sync or discard pending categories first." : "Saved pages and individual edits work offline. Reconnect for updated totals."}</p>
      </div> : <p className="mb-4 text-sm">For all features, pair a device with FULL access on your PC.</p>}
      <div className="rounded-3xl border bg-card p-4 shadow-card">
        <ForecastCard {...saved.forecast} selected={selected} onSelect={select} />
      </div>
      <p className="mt-4 text-sm">Desktop snapshot · {new Date(saved.revision).toLocaleString()}</p>
      <Button className="mt-4 w-full" disabled={busy} onClick={() => run()}><RefreshCw />{saved.pending?.length ? "Sync changes" : "Refresh now"}</Button>
      {saved.review && <details className="mt-4 rounded-2xl border bg-card p-4">
        <summary className="cursor-pointer font-semibold">Review purchases · {saved.review.rows.length}</summary>
        <p className="my-3 text-xs">Up to 40 purchases, uncategorized first. Changes sync automatically while open. Forecasts update after sync.</p>
        {saved.pending?.map(edit => <div key={edit.id} className="mb-2 rounded-xl bg-secondary p-3 text-sm">
          {saved.review?.conflicts.includes(edit.id) ? "Desktop changed · kept desktop choice" : "Pending"}
          {" · "}{saved.review?.rows.find(r => r.id === edit.id)?.name ?? "Unavailable purchase"}
          {" → "}{saved.review?.choices[edit.choice] ?? "Removed category"}
          <Button type="button" disabled={busy} variant="ghost" onClick={() => queue(edit.id, edit.base, "")}>Discard</Button>
        </div>)}
        {saved.review.rows.map(row => <div key={row.id} className="border-t py-3 text-sm">
          <div className="flex justify-between gap-2"><strong className="break-all">{row.name}</strong>{formatMoney(row.amount)}</div>
          <div className="mb-2 text-xs text-muted-foreground">{row.date} · {row.current ?? "Uncategorized"}</div>
          {row.editable && !saved.review?.conflicts.includes(row.id) && <Select
            aria-label={"Category for " + row.name} disabled={busy}
            value={saved.pending?.find(e => e.id === row.id)?.choice ?? ""}
            onChange={event => queue(row.id, row.base, event.target.value)}>
            <option value="">Keep desktop category</option>
            {Object.entries(saved.review!.choices).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </Select>}
        </div>)}
      </details>}
      {!home && <Button className="mt-2 w-full" disabled={busy} variant="ghost" onClick={() => {setPairing(true); status("");}}>Pair a new session</Button>}
    </> : <form key={String(pairing)} ref={form} className="grid gap-4 rounded-3xl border bg-card p-5 text-sm shadow-card"
      onSubmit={event => {event.preventDefault(); void run(new FormData(event.currentTarget));}}>
      {deviceKey ? <>
        <p>Confirm your desktop address. You can edit it if your network changed.</p>
        <Input aria-label="Desktop address" value={address} required onChange={event=>setAddress(event.target.value)} />
        <Button type="submit" className="h-12" disabled={busy}>{busy ? "Connecting…" : "Connect desktop"}</Button>
      </> : <>
      {pairing && <>
        <p>On trusted Wi-Fi, enter the address and private code from the command-line publisher. For Android, open Paired devices in Ledgerly on your PC and scan the QR with your phone.</p>
        <label>Desktop IPv4<Input name="host" required placeholder="192.168.1.10" autoComplete="off" /></label>
        <label>Pairing code<Input name="code" type="password" autoComplete="off" required /></label>
        <p>Choose a separate passphrase for this device. You will need it to open the encrypted offline copy.</p>
      </>}
      <label>Device passphrase<Input type="password" name="password" autoComplete="off" minLength={12} required placeholder="At least 12 characters" /></label>
      {pairing && <label>Repeat passphrase<Input type="password" name="repeat" autoComplete="off" required /></label>}
      <Button disabled={busy} type="submit">{busy ? "Working…" : pairing ? "Pair and save forecast" : "Unlock"}</Button>
      </>}
      {saved && <Button variant="ghost" type="button" onClick={() => setPairing(false)} disabled={busy}>Cancel</Button>}
    </form>}
    <p role="status" className="my-3 text-center text-sm text-muted-foreground">{message}</p>
    {stored && <Button className="w-full" variant="ghost" disabled={busy || !saved} onClick={async () => {
      if (!saved || !window.confirm("Remove pairing, saved pages and all unsynced edits from this device?")) return;
      try {await forgetPages(saved.code);} catch {status("Could not remove offline data.");return;}
      localStorage.removeItem(cache); setStored(false); if (home) home(); else lock();
    }}>Forget this device</Button>}
  </main>;
}
