import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { currentMonth, MonthPicker, monthLabel, offsetMonth } from "@/components/month-picker";
import { Card, ErrorNotice, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import { request } from "@/lib/api";

const labels = {
  income: "Income", recurring: "Fixed after cashback", living: "Living expenses",
  other_expenses: "Other spending", expenses: "Total spending", surplus: "Surplus",
};
type Amounts = Record<string, string | null>;
type Snapshot = {
  time: string; reason: string; version: string; latest: string; status: string;
  prediction: Amounts; actual: Amounts; errors: Amounts; window: number; income_window: number;
  manual: boolean; interval: (string | null)[]; spent: string;
};
type Score = {method: string; n: number; mae: number; rmse: number; bias: number; wape: number | null};
type Audit = {
  scores: Score[]; window: number; estimate?: number;
  folds: {month: string; actual: number; predicted: number; previous: number}[];
  detail?: {low?: string; high?: string; rows: {path:string[]; method:string; remaining:string}[]};
};
type Report = { snapshots: Snapshot[]; audit: Audit; last: string | null };
const table = "w-full whitespace-nowrap text-right text-sm [&_td]:px-2 [&_th]:px-2 [&_td]:py-3 [&_th]:py-2 [&_tr]:border-b [&_td:first-child]:text-left [&_th:first-child]:text-left";
const hint = "text-sm text-muted-foreground";
const heading = "text-lg font-semibold";

function Saved({ snapshots, last }: Pick<Report,"snapshots"|"last">) {
  const [stamp, setStamp] = useState("");
  const item = snapshots.find(s => s.time === stamp) ?? snapshots[0];
  if (!item) return <p className={hint}>No forecast was saved for this month. The desktop records each active day, after imports and for next month on the last day. Missed dates stay empty.</p>;
  const scored = Object.keys(item.errors).length > 0;
  return <>
    <Select aria-label="Saved forecast" value={item.time} onChange={e=>setStamp(e.target.value)}>
      {snapshots.map(s=><option key={s.time} value={s.time}>{s.reason} · {new Date(s.time).toLocaleString()}</option>)}
    </Select>
    <p className={hint}>{item.status} · Latest booking at capture {item.latest} · {item.version} · Income {item.income_window} mo · Living {item.manual ? "manual" : item.window+" mo"}</p>
    <div className="overflow-x-auto">
      <table className={table}>
        <thead><tr><th>Month totals</th><th>Forecast</th><th>{scored ? "Actual" : "Booked so far"}</th>{scored && <th>Error</th>}</tr></thead>
        <tbody>{Object.entries(labels).map(([key,label])=><tr key={key} className={["expenses","surplus"].includes(key) ? "bg-primary/5 font-semibold" : ""}>
          <td>{label}</td><td>{item.prediction[key] == null ? "—" : <Money value={item.prediction[key]}/>}</td><td><Money value={item.actual[key]}/></td>
          {scored && <td>{item.errors[key] == null ? "—" : <Money value={item.errors[key]}/>}</td>}
        </tr>)}</tbody>
      </table>
    </div>
    {item.interval[0] != null && <p className={hint}>Living expenses still expected at capture <Money value={item.interval[0]}/> – <Money value={item.interval[1]}/> beyond <Money value={item.spent}/> already spent.</p>}
    <p className={hint}>{last ? "Latest booking this month "+last+". " : ""}
      {scored ? "Error = forecast minus actual. Positive means overestimated. " : "Scoring waits for month-end and sufficient account history. "}
      {item.status==="Estimated coverage" && "Bookings near both ends suggest coverage. Missing imports may still affect the score."}</p>
  </>;
}

function Replay({audit}: {audit: Audit}) {
  const [active, prior] = audit.scores;
  if (!active) return <p className={hint}>Not enough covered months for this lookback. Each test needs earlier months to learn from.</p>;
  const change = prior.mae-active.mae;
  return <>
    <div className="grid gap-3 sm:grid-cols-3">
      {[["Mean absolute error",active.mae],["Previous method",prior.mae],["Average bias",active.bias]].map(([label,value])=>
        <div className="rounded-xl bg-primary/5 p-4" key={label}><p className={hint}>{label}</p><Money className="text-xl font-semibold" value={value}/></div>)}
    </div>
    <p className="text-sm">{change === 0 ? "Same average error" : <><Money value={Math.abs(change)}/> {change>0?"less":"more"} average error</>} across {active.n} test months. Each prediction uses up to {audit.window} earlier months and purchases through the selected day.</p>
    <div className="overflow-x-auto"><table className={table}>
      <thead><tr><th>Test month</th><th>Previous</th><th>Adaptive</th><th>Actual</th><th>Error</th></tr></thead>
      <tbody>{audit.folds.map(f=><tr key={f.month}><td>{monthLabel(f.month)}</td><td><Money value={f.previous}/></td><td><Money value={f.predicted}/></td><td><Money value={f.actual}/></td><td><Money value={f.predicted-f.actual}/></td></tr>)}</tbody>
    </table></div>
    <details>
      <summary className="cursor-pointer font-semibold">Compare all methods</summary>
      <p className={hint}>Lower MAE is better. RMSE gives large misses more weight. WAPE measures absolute errors against total actual spending. Positive bias means overestimation.</p>
      <div className="overflow-x-auto"><table className={table}>
        <thead><tr><th>Method</th><th>MAE</th><th>RMSE</th><th>WAPE</th><th>Bias</th></tr></thead>
        <tbody>{[...audit.scores].sort((a,b)=>a.mae-b.mae).map(s=><tr key={s.method} className={s.method==="Adaptive"?"bg-primary/10 font-semibold":""}>
          <td>{s.method}</td><td><Money value={s.mae}/></td><td><Money value={s.rmse}/></td><td>{s.wape==null?"—":s.wape+"%"}</td><td><Money value={s.bias}/></td>
        </tr>)}</tbody>
      </table></div>
    </details>
    {audit.detail && <details>
      <summary className="cursor-pointer font-semibold">Current month simulation by category</summary>
      <p className={hint}>Remaining at this checkpoint <Money value={audit.estimate}/>
        {audit.detail.low && <> · Planning range <Money value={audit.detail.low}/> – <Money value={audit.detail.high}/></>}. Based on past errors, with no guaranteed coverage.</p>
      {audit.detail.rows.map(r=><div key={JSON.stringify(r.path)} className="flex justify-between gap-2 border-b py-2 text-sm"><div>{r.path.join(" / ")}<p className={hint}>{r.method}</p></div><Money value={r.remaining}/></div>)}
    </details>}
  </>;
}

export default function PerformancePage() {
  const [month,setMonth] = useState(currentMonth);
  const [day,setDay] = useState(0);
  const query = useQuery({queryKey:["forecast-performance",month,day],
    queryFn:()=>request<Report>("/forecast-performance?month="+month+"&day="+day)});
  return <div className="min-w-0 space-y-5">
    <PageHeader eyebrow="Monthly cash flow" title="Forecast performance" description="Compare saved expectations with bookings and test how well each method predicted everyday spending."/>
    {query.isError && <ErrorNotice error={query.error}/>}
    <Card className="min-w-0 space-y-4 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={heading}>Saved forecasts</h2>
        <MonthPicker month={month} onChange={setMonth} max={offsetMonth(currentMonth(),1)}/>
      </div>
      {query.data ? <Saved key={month} {...query.data}/> : query.isPending && <LoadingBlock/>}
    </Card>
    <Card className="min-w-0 space-y-4 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={heading}>Historical test · remaining living expenses</h2>
        <Select className="w-auto" aria-label="Test checkpoint" value={day} onChange={e=>setDay(Number(e.target.value))}>
          {[0,1,7,14,21].map(d=><option value={d} key={d}>{d?"After day "+d:"Before month"}</option>)}
        </Select>
      </div>
      <p className={hint}>Simulation using current category selections and today's classifications, independent of the saved month and manual amounts. Includes unexpected purchases within scope. Excludes identified one-offs and commitments.</p>
      {query.data ? <Replay audit={query.data.audit}/> : query.isPending && <LoadingBlock/>}
    </Card>
  </div>;
}
