import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { ArrowDownLeft, ArrowUpRight, ChevronRight, Eye, EyeOff, LayoutGrid, RefreshCw, X } from "lucide-react";
import { nav } from "@/components/layout";
import { api } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import { ErrorNotice, LoadingBlock, Money } from "@/components/ui";
import { currentMonth, MonthPicker } from "@/components/month-picker";

const tabs = ["/","/transactions","/monthly-plan","/subscriptions"];
const labels = ["Home","Activity","Cash flow","Bills"];
const sections = [
  ["Money", ["/accounts","/categories","/imports"]],
  ["Plan", ["/budgets","/goals","/planner","/what-if"]],
  ["Understand", ["/analytics","/insights","/forecast-performance","/forecast-settings"]],
] as const;
const item = (path: string) => nav.find(n => n.to === path)!;

export function MobileShell() {
  const menu = useRef<HTMLDialogElement>(null);
  const {pathname,key} = useLocation();
  const navigate = useNavigate();
  const type = useNavigationType();
  const history = useRef<string[]>([]);
  useEffect(()=>{
    const stack = history.current;
    if (stack.at(-1)!==key) {
      if (type==="REPLACE") stack.pop();
      if (type==="POP" && stack.includes(key)) stack.splice(stack.lastIndexOf(key));
      stack.push(key);
    }
    function back(event:Event) {
      const dialog = [...document.querySelectorAll<HTMLDialogElement>("dialog[open]")].at(-1);
      const overlay = document.querySelector<HTMLElement>('[role="dialog"][aria-modal="true"]');
      if (dialog) {
        if (dialog.dispatchEvent(new Event("cancel",{cancelable:true}))) dialog.close();
      } else if (overlay) {
        overlay.parentElement?.querySelector<HTMLButtonElement>('button[aria-label^="Close"]')?.click();
      } else if (stack.length>1) navigate(-1);
      else if (pathname!=="/") navigate("/",{replace:true});
      else return;
      event.preventDefault();
    }
    window.addEventListener("ledgerly-back",back);
    return ()=>window.removeEventListener("ledgerly-back",back);
  },[key,type,navigate,pathname]);
  useEffect(() => {
    document.title = (nav.find(i => i.to === pathname)?.label ?? "Details") + " · Ledgerly";
    window.scrollTo(0,0);
    if (menu.current?.open) menu.current.close();
  }, [pathname]);
  return <>
    <main className="mx-auto max-w-2xl px-4 pb-32 pt-4"><Outlet /></main>
    <nav aria-label="Mobile navigation" className="fixed inset-x-2 bottom-3 z-30 mx-auto grid max-w-md grid-cols-5 rounded-3xl border bg-white p-1.5 shadow-[0_6px_35px_#0d343622]">
      {tabs.map((to,i) => {
        const Icon = item(to).icon;
        return <NavLink key={to} to={to} end className={({isActive})=>cn("flex flex-col items-center gap-1 rounded-2xl py-2 text-[11px] font-medium",isActive ? "bg-primary text-white" : "text-slate-600")}>
          <Icon size={20}/>{labels[i]}</NavLink>;
      })}
      <button onClick={()=>menu.current?.showModal()} className="flex flex-col items-center gap-1 py-2 text-[11px] font-medium"><LayoutGrid size={20}/>More</button>
    </nav>
    <dialog ref={menu} aria-label="All tools" className="fixed inset-x-0 bottom-0 top-auto mx-auto mb-0 max-h-[85dvh] w-full max-w-lg overflow-auto rounded-t-[2rem] bg-white px-5 pb-10 text-foreground backdrop:bg-slate-950/45">
      <div className="sticky top-0 flex items-center justify-between bg-white py-3"><strong className="text-xl">All tools</strong><button className="p-3" aria-label="Close tools" onClick={()=>menu.current?.close()}><X/></button></div>
      {sections.map(([title, paths])=><section key={title} className="mb-5">
        <h2 className="eyebrow mb-2">{title}</h2>
        {paths.map(path=>{
          const {icon: Icon,label} = item(path);
          return <Link key={path} to={path} onClick={()=>menu.current?.close()} className="flex min-h-14 items-center gap-3 border-b py-2 text-sm font-medium">
            <Icon className="text-primary" size={20}/>{label}<ChevronRight size={16} className="ml-auto"/></Link>;
        })}
      </section>)}
    </dialog>
  </>;
}

export function MobileOverview() {
  const [month, setMonth] = useState(currentMonth);
  const [hide, setHide] = useState(false);
  const query = useQuery({queryKey:["monthly-plan",month],queryFn:()=>api.monthPlan(month)});
  const client = useQueryClient();
  const data = query.data;
  const money = (value: string | number | null | undefined) => hide ? "••••" : value == null ? "—" : <Money value={value}/>;
  const due = [...(data?.forecast.due ?? [])].sort((a,b)=>a.due.localeCompare(b.due));
  const top = (data?.category_tree ?? []).filter(r=>r.path.length===1 && Number(r.net)>0).sort((a,b)=>Number(b.net)-Number(a.net)).slice(0,4);
  return <div className="grid gap-4">
    <div className="flex items-center justify-between"><MonthPicker month={month} onChange={setMonth}/><button aria-label="Refresh ledger" className="p-3" onClick={()=>void client.invalidateQueries()}><RefreshCw size={19} className={query.isFetching ? "animate-spin":""}/></button></div>
    {query.isError && <ErrorNotice error={query.error}/>}
    {query.isPending && <LoadingBlock/>}
    {data && <>
      <section className="rounded-[1.7rem] bg-gradient-to-br from-[#0b3436] to-[#146664] p-5 text-white shadow-card">
        <div className="flex items-center justify-between text-sm text-teal-100">Current balance · EUR<button className="p-2" aria-label={hide?"Reveal amounts":"Hide amounts"} onClick={()=>setHide(!hide)}>{hide?<EyeOff size={20}/>:<Eye size={20}/>}</button></div>
        <div className="text-3xl font-semibold tabular-nums">{money(data.account_balance?.current)}</div>
        <Link to={"/monthly-plan?month="+month} className="mt-4 flex items-center justify-between rounded-xl bg-white/10 p-3 text-sm">
          Month-end balance <strong>{money(data.account_balance?.month_end)}</strong><ChevronRight size={16}/>
        </Link>
        <div className="mt-5 grid grid-cols-2 gap-3 text-sm">
          <div><p className="mb-1 flex items-center gap-1 text-teal-100"><ArrowDownLeft size={16}/>Income</p><strong>{money(data.forecast.income)}</strong></div>
          <div><p className="mb-1 flex items-center gap-1 text-teal-100"><ArrowUpRight size={16}/>Spending</p><strong>{money(data.forecast.expenses)}</strong></div>
        </div>
        <p className="mt-4 border-t border-white/20 pt-3 text-xs text-teal-50">{data.forecast.closed_month ? "Recorded net flow" : "Forecast net flow"} · {money(data.forecast.surplus)}</p>
      </section>
      <div className="grid grid-cols-4 gap-1">
        {["/imports","/budgets","/what-if","/insights"].map((p,i)=>{
          const Icon = item(p).icon;
          return <Link key={p} to={p} className="flex flex-col items-center gap-1.5 py-1 text-xs font-medium">
            <span className="rounded-2xl border bg-white p-3.5 text-primary"><Icon size={21}/></span>{["Import","Budget","What if","Insights"][i]}</Link>;
        })}
      </div>
      <section className="rounded-3xl border bg-white p-4">
        <Link to="/subscriptions" className="mb-3 flex items-center justify-between font-semibold">Still due<span className="text-primary">{money(data.forecast.scheduled_expenses)}</span></Link>
        {due.slice(0,3).map((row,i)=><div key={i} className="flex items-center justify-between gap-2 border-t py-3 text-sm">
          <span className="min-w-0 truncate">{row.name}<span className="block text-xs text-muted-foreground">{formatDate(row.due)}</span></span>
          <strong>{money(row.amount)}</strong></div>)}
        {!due.length && <p className="text-sm text-muted-foreground">No more scheduled payments this month.</p>}
      </section>
      {!!top.length && <section className="rounded-3xl border bg-white p-4">
        <Link to={"/analytics?month="+month} className="flex justify-between font-semibold">Top spending<ChevronRight size={18}/></Link>
        {top.map(row=><div key={row.path[0]} className="mt-4 text-sm">
          <div className="flex justify-between gap-2">{row.path[0]}<strong>{money(row.net)}</strong></div>
          {!hide && <div className="mt-1 h-1.5 rounded-full bg-secondary"><div className="h-full rounded-full bg-primary" style={{width:100*Number(row.net)/Number(top[0].net)+"%"}}/></div>}
        </div>)}
      </section>}
    </>}
  </div>;
}
