import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { QrCode, Smartphone, Wifi } from "lucide-react";
import { Button, Card, ErrorNotice, Input, LoadingBlock, PageHeader, Select } from "@/components/ui";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { request } from "@/lib/api";

type Device = {id:string; name:string; mode:string; seen:string|null};
type Status = {hosts:string[]; active:string|null; devices:Device[]};
type Result = Status & {matrix?:boolean[][]; identity?:string};
const key = ["desktop-devices"];
const send = (action:string, fields:Record<string,string> = {}) =>
  request<Result>("/desktop/devices", {method:"POST", body:JSON.stringify({action,...fields})});

export default function Devices() {
  const client = useQueryClient();
  const status = useQuery({queryKey:key, queryFn:()=>send("status"), refetchInterval:5000});
  const [address, choose] = useState("");
  const [name, rename] = useState("");
  const [mode, access] = useState("VIEW");
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [code, show] = useState<{id:string; matrix:boolean[][]}>();
  const [remove, confirm] = useState<Device>();
  const data = status.data;
  const host = data?.active || (data?.hosts.includes(address) ? address : data?.hosts[0]) || "";
  const paired = data?.devices.find(d=>d.id===code?.id);

  useEffect(()=>{
    if (!code) return;
    const hide = ()=>show(undefined);
    const timer = setTimeout(hide,90000);
    document.addEventListener("visibilitychange",hide);
    return ()=>{clearTimeout(timer); document.removeEventListener("visibilitychange",hide);};
  },[code]);

  async function change(action:string, identity="") {
    wait(true); fail(""); confirm(undefined);
    try {
      await client.cancelQueries({queryKey:key});
      const {matrix,identity:id,...state} = await send(action,{identity,host,label:name,mode});
      client.setQueryData(key,state);
      if (matrix && id && !document.hidden) show({matrix,id});
      if (action==="add") {rename(""); access("VIEW");}
    } catch (e) {
      fail(e instanceof Error ? e.message : "Could not update devices.");
      void status.refetch();
    } finally { wait(false); }
  }

  return <div className="space-y-6">
    <PageHeader title="Paired devices" description="Connect your phone on trusted Wi-Fi. Sync continues while the desktop server runs." />
    {status.isLoading && <LoadingBlock label="Checking devices" />}
    {status.isError && <ErrorNotice error={status.error} />}
    {error && <p role="alert" className="rounded-xl bg-red-50 p-4 text-sm text-red-800">{error}</p>}
    {data && <>
      <Card className="flex flex-wrap items-center gap-4 p-5">
        <Wifi className={data.active ? "text-primary":"text-slate-400"}/>
        <div className="mr-auto"><h2 className="font-bold">{data.active ? "Sync running":"Sync paused"}</h2>
          <p className="text-sm text-muted-foreground">{!data.hosts.length ? "Connect to a private network." :
            data.active && !data.hosts.includes(data.active) ? "Address changed. Pause and select the new IP." :
            data.active ? "Pause to change your desktop IP." : "Select your desktop IP."}</p></div>
        <div><Select aria-label="Desktop IP" value={host} disabled={busy || !!data.active} onChange={e=>choose(e.target.value)}>
          {data.hosts.map(ip=><option key={ip}>{ip}</option>)}
        </Select></div>
        {data.devices.length>0 && <Button variant="outline" disabled={busy || !host} onClick={()=>change(data.active?"pause":"start")}>{data.active?"Pause sync":"Resume sync"}</Button>}
      </Card>
      <div className="grid items-start gap-5 xl:grid-cols-[1fr_21rem]">
        <Card className="divide-y">
          <h2 className="p-5 font-bold">Your devices · {data.devices.length}</h2>
          {!data.devices.length && <p className="p-5 text-sm text-muted-foreground">Add a phone, then choose Scan desktop QR in Ledgerly on Android.</p>}
          {data.devices.map(d=><div key={d.id} className="flex flex-wrap items-center gap-3 p-5">
            <Smartphone className="text-primary"/>
            <div className="mr-auto min-w-0"><strong className="break-all">{d.name}</strong>
              <p className="text-xs text-muted-foreground">{d.mode} · {d.seen ? "Last connected "+d.seen:"Not connected yet"}</p></div>
            <Button variant="outline" disabled={busy || !data.active} onClick={()=>change("qr",d.id)}><QrCode size={16}/>Show QR</Button>
            <Button variant="ghost" className="text-red-700" disabled={busy} onClick={()=>confirm(d)}>Revoke</Button>
          </div>)}
        </Card>
        <Card className="p-5"><form className="space-y-4" onSubmit={e=>{e.preventDefault(); void change("add");}}>
          <h2 className="font-bold">Add a device</h2>
          <label className="block text-sm">Device name<Input required maxLength={40} placeholder="My phone" value={name} onChange={e=>rename(e.target.value)}/></label>
          <label className="block text-sm">Access<Select value={mode} onChange={e=>access(e.target.value)}>
            <option value="VIEW">View · Forecast only</option><option value="EDIT">Edit · Review categories</option><option value="FULL">Full · All financial data</option>
          </Select></label>
          {mode==="FULL" && <p className="text-sm text-amber-800">Full access includes editing and deleting financial records.</p>}
          <Button className="w-full" disabled={busy || !host || !name.trim()}><QrCode size={17}/>Add and pair</Button>
          <p className="text-xs text-muted-foreground">Pairing starts sync and resumes it on restart at this IP until you pause it.</p>
        </form></Card>
      </div>
    </>}
    {code && paired && data?.active && <CommitmentDialog title={"Pair "+paired.name} description="Choose Scan desktop QR on your phone." onClose={()=>show(undefined)}>
      <svg className="mx-auto w-full max-w-[min(38dvh,22rem)] bg-white" role="img" aria-label="Private pairing QR" shapeRendering="crispEdges" viewBox={"0 0 "+code.matrix.length+" "+code.matrix.length}>
        <path d={code.matrix.map((row,y)=>row.map((black,x)=>black?"M"+x+" "+y+"h1v1h-1z":"").join("")).join("")}/>
      </svg>
      <p className="mb-4 text-sm">Keep this QR private. It hides after 90 seconds and remains valid until revoked.</p>
      <Button className="w-full" onClick={()=>show(undefined)}>Done</Button>
    </CommitmentDialog>}
    {remove && <CommitmentDialog title={"Revoke "+remove.name+"?"} onClose={()=>confirm(undefined)}>
      <p className="mb-4 text-sm">Blocks future sync. Offline copies remain on the device.</p>
      <Button onClick={()=>change("remove",remove.id)}>Revoke access</Button>
    </CommitmentDialog>}
  </div>;
}
