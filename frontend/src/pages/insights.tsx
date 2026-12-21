import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowUpRight, CircleAlert, Lightbulb, LockKeyhole, Send, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { currentMonth, MonthPicker, monthLabel } from "@/components/month-picker";
import { Button, Card, ErrorNotice, Input, LoadingBlock, Money, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import type { InsightReport } from "@/types/finance";

const filters = { highlights: "Highlights", risk: "Risks & checks", action: "Ways to save", all: "All findings" };
type Answer = Awaited<ReturnType<typeof api.askInsights>> & { question: string };

function Conversation({ report }: { report: InsightReport }) {
  const [question, setQuestion] = useState("");
  const [model, setModel] = useState(false);
  const [answers, setAnswers] = useState<Answer[]>([]);
  const ask = useMutation({
    mutationFn: (q: string) => api.askInsights(report.month, q, model),
    onSuccess: (data, q) => {
      setAnswers(previous => [{ ...data, question: q }, ...previous].slice(0, 8));
      setQuestion("");
    },
  });
  return <Card className="p-5">
    <div className="flex items-center gap-2"><Sparkles className="size-5 text-primary" /><h2 className="section-title">Ask about this month</h2></div>
    <p className="mt-1 text-xs text-muted-foreground">Private on this device. Each question uses the selected month’s report.</p>
    <form className="mt-4 flex gap-2" onSubmit={event => {
      event.preventDefault();
      if (question.trim() && !ask.isPending) ask.mutate(question.trim());
    }}>
      <Input aria-label="Financial question" dir="auto" maxLength={400} value={question} disabled={ask.isPending}
        onChange={event => setQuestion(event.target.value)} placeholder="What changed in my spending?" />
      <Button type="submit" disabled={!question.trim() || ask.isPending} aria-label="Ask question"><Send className="size-4" /></Button>
    </form>
    <div className="mt-3 flex flex-wrap gap-2">
      {["What could I cut to save more?", "Why did my spending change?", ...(report.outlook.length ? ["Can I buy a €600 guitar?", "What if income drops by €200?"] : [])].map(q =>
        <button key={q} type="button" disabled={ask.isPending} onClick={() => {setQuestion(q); ask.mutate(q);}}
          className="rounded-full border px-3 py-1 text-left text-xs font-medium text-primary hover:bg-muted">{q}</button>)}
    </div>
    {report.model ? <label className="mt-4 flex items-start gap-2 text-xs text-muted-foreground">
      <input type="checkbox" checked={model} disabled={ask.isPending} onChange={e => setModel(e.target.checked)} />
      Use local Qwen for interpretation · GPU required, may take up to 150 seconds. Scenarios use direct calculations.
    </label> : <p className="mt-3 text-xs text-muted-foreground">Local calculations active. No language model found.</p>}
    <div aria-live="polite">
      {ask.isPending && <p className="mt-4 text-sm text-primary">Checking your monthly figures…</p>}
      {ask.isError && <ErrorNotice error={ask.error} />}
      {answers.map((answer, i) => <div key={i} className="mt-4 border-t pt-4 text-sm leading-6">
        <p dir="auto" className="font-semibold">{answer.question}</p>
        <span className="text-xs text-muted-foreground">{answer.model ? "Qwen · interpretation" : "Local calculations"}</span>
        {answer.comment && <p dir="auto">{answer.comment}</p>}
        {answer.facts.map((text, j) => <p key={j} className="mt-2 border-l-2 border-teal-500 pl-3">{text}</p>)}
      </div>)}
    </div>
  </Card>;
}

function Findings({ report }: { report: InsightReport }) {
  const [filter, setFilter] = useState<keyof typeof filters>("highlights");
  const cards = report.cards.filter(c => c.id !== "health" && c.id !== "forecast" || c.group === "risk")
    .sort((a,b) => Number(b.importance === "High") - Number(a.importance === "High"));
  const highlights = ["shortfall", "forecast", "category0", "relief", "price", "save", "category1", "fixed", "runway", "largest", "living", "quality"]
    .flatMap(prefix => cards.filter(c => c.id.startsWith(prefix)).slice(0, 1)).slice(0, 5);
  const select = (key: keyof typeof filters) => key === "highlights" ? highlights : cards.filter(c => key === "all" || c.group === key);
  const shown = select(filter);
  const max = Math.max(1,...report.outlook.map(r => Math.abs(Number(r.surplus))));
  return <>
    <Card className="overflow-hidden">
      <div className="grid gap-5 bg-gradient-to-br from-teal-950 to-teal-800 p-6 text-white md:grid-cols-[1.4fr_1fr]">
        <div><p className="text-xs font-semibold uppercase tracking-widest text-teal-200">{monthLabel(report.month)} · Monthly summary</p>
          <p className="mt-3 max-w-xl leading-7">{report.summary}</p>
          <Link className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-teal-100 hover:underline" to={"/monthly-plan?month="+report.month}>Open cash flow <ArrowUpRight className="size-4"/></Link>
        </div>
        <div className="grid content-center gap-4 rounded-xl bg-white/10 p-4 sm:grid-cols-2">
          {[[Number(report.projected)<0 ? "Monthly shortfall" : "Income left after costs",report.projected],["Account balance at month end",report.balance]].map(([label,value]) =>
            <div key={label}><p className="text-xs text-teal-100">{label}</p><p className="mt-1 text-xl font-bold">{value == null ? "—" : <Money value={value}/>}</p></div>)}
          {!!report.outlook.length && <span className="text-xs text-teal-100 sm:col-span-2">Projected at month end · EUR accounts</span>}
        </div>
      </div>
      <details className="px-5 py-3 text-xs text-muted-foreground"><summary className="cursor-pointer">Which months are included?</summary>
        <p className="mt-2">{report.history.map(monthLabel).join(" · ") || "No covered months yet"}. We use months you confirmed or months with activity near both ends. Individual comparisons may use a shorter period.</p>
      </details>
    </Card>
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
      <section className="grid min-w-0 gap-3">
        <div className="flex flex-wrap gap-1.5">
          {(Object.keys(filters) as Array<keyof typeof filters>).map(k =>
            <button type="button" key={k} aria-pressed={filter===k} onClick={()=>setFilter(k)}
              className={"rounded-full px-3 py-2 text-xs font-semibold "+(k===filter?"bg-primary text-white":"border bg-white text-slate-600 hover:bg-muted")}>
              {filters[k]} · {select(k).length}
            </button>)}
        </div>
        {!shown.length && <Card className="p-5 text-sm text-muted-foreground">{filter==="action" ? "No repeated flexible spending found across at least two covered months." : "No findings for this selection yet."}</Card>}
        {shown.map(c => <Card key={c.id} className="min-w-0 p-5">
          <div className="flex items-start gap-3">
            <div className={"rounded-xl p-2 "+(c.group==="risk"?"bg-amber-50 text-amber-700":"bg-teal-50 text-primary")}>
              {c.group==="risk"?<CircleAlert className="size-5"/>:<Lightbulb className="size-5"/>}
            </div>
            <div className="min-w-0 flex-1">
              <h3 className="break-words font-semibold">{c.title}</h3>
            </div>
          </div>
          <p className="my-3 break-words text-sm leading-6">{c.text}</p>
          {c.id.startsWith("price") || c.id.startsWith("relief") || c.id === "fixed" ?
            <Link to="/subscriptions" className="mb-3 inline-flex items-center gap-1 text-sm font-medium text-primary">Review payment schedule <ArrowUpRight className="size-4"/></Link>
            : c.group === "action" ? <Link to="/budgets" className="mb-3 inline-flex items-center gap-1 text-sm font-medium text-primary">Set a spending limit <ArrowUpRight className="size-4"/></Link>
            : c.id === "income" ? <Link to="/forecast-settings" className="mb-3 inline-flex items-center gap-1 text-sm font-medium text-primary">Review income settings <ArrowUpRight className="size-4"/></Link> : null}
          <details className="border-t pt-3 text-xs">
            <summary className="cursor-pointer font-semibold text-primary">How this was calculated {c.sources.length ? " · "+c.sources.length+" records" : ""}</summary>
            <p className="mt-2 leading-5 text-muted-foreground">{c.method}</p>
            <p className="mt-2 text-muted-foreground">{c.importance} priority · {c.confidence === "Estimate" || c.confidence === "Exploratory" ? c.confidence : c.confidence+" confidence"}</p>
            {c.sources.length > 0 && <div className="mt-2 max-h-56 divide-y overflow-auto">
              {c.sources.map(id => {
                const tx=report.evidence[id];
                return <Link key={id} to={"/transactions?transaction_id="+encodeURIComponent(id)} className="flex items-center gap-2 py-2 hover:text-primary">
                  <span>{tx.date}</span><span className="min-w-0 flex-1 truncate">{tx.label}</span><Money value={tx.amount}/><ArrowUpRight className="size-3"/>
                </Link>;
              })}
            </div>}
          </details>
        </Card>)}
      </section>
      <aside className="grid min-w-0 gap-4">
        <Conversation report={report}/>
        {!!report.outlook.length && <Card className="p-5">
          <h2 className="section-title">Six-month outlook</h2>
          <p className="mt-1 text-xs text-muted-foreground">Bars compare monthly surpluses and deficits.</p>
          <div className="mt-3 overflow-x-auto"><table className="w-full text-right text-xs">
            <thead className="text-muted-foreground"><tr><th className="text-left">Month</th><th>Fixed</th><th>Result</th><th>Balance</th></tr></thead>
            <tbody>{report.outlook.map(r=><tr key={r.month} className="border-b">
              <td className="py-3 text-left"><Link className="font-semibold text-primary" to={"/monthly-plan?month="+r.month}>{monthLabel(r.month)}</Link></td>
              <td><Money value={r.fixed}/></td>
              <td className="px-2">{r.surplus == null?"—":<><Money value={r.surplus}/><div className="mt-1 h-1 rounded bg-muted"><div className={"ml-auto h-full rounded "+(Number(r.surplus)<0?"bg-rose-500":"bg-teal-600")} style={{width:Math.abs(Number(r.surplus))/max*100+"%"}}/></div></>}</td>
              <td>{r.balance == null?"—":<Money value={r.balance}/>}</td>
            </tr>)}</tbody>
          </table></div>
          <Link className="mt-4 inline-flex items-center text-sm font-semibold text-primary" to="/what-if">Try a purchase scenario <ArrowUpRight className="size-4"/></Link>
        </Card>}
      </aside>
    </div>
  </>;
}

export default function InsightsPage() {
  const [params,setParams]=useSearchParams();
  const raw=params.get("month") ?? "";
  const month=/^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(raw) && raw<=currentMonth()?raw:currentMonth();
  const query=useQuery({queryKey:["insights",month],queryFn:()=>api.insights(month),refetchOnMount:"always"});
  return <div className="page-grid">
    <PageHeader title="Financial insights" description="Explore spending patterns, upcoming risks and ways to save."
      actions={<><span className="inline-flex items-center gap-1 text-xs text-muted-foreground"><LockKeyhole className="size-3"/>Local only</span><MonthPicker month={month} max={currentMonth()} onChange={value=>setParams({month:value})}/></>} />
    {query.isPending?<LoadingBlock label="Comparing monthly reports"/>:query.isError?<ErrorNotice error={query.error}/>:<Findings key={month} report={query.data}/>}
  </div>;
}
