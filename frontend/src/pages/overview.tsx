import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ArrowUpRight, CalendarClock, Wallet } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { currentMonth, MonthPicker, monthLabel, offsetMonth } from "@/components/month-picker";
import { Badge, Card, ErrorNotice, LoadingBlock, Money, PageHeader, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import type { MonthlyFinancePlan } from "@/types/finance";

export function OverviewPage() {
  const [month, setMonth] = useState(currentMonth);
  const plan = useQuery({ queryKey: ["monthly-plan", month], queryFn: () => api.monthPlan(month) });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: api.accounts });
  const budget = useQuery({ queryKey: ["budget-limit", month], queryFn: () => api.budgetLimit(month) });
  const lastBooking = accounts.data?.flatMap((account) => account.last_booked_date ? [account.last_booked_date] : []).sort().at(-1);
  const calendarLink = "/monthly-plan?month=" + month;
  return <div className="page-grid">
    <PageHeader title="Overview" description="See what is available, what has been spent and what is due next."
      actions={<MonthPicker month={month} onChange={setMonth} />} />
    {plan.isError && <ErrorNotice error={plan.error} />}
    {plan.isPending && <LoadingBlock label="Loading the month" />}
    {plan.data && <MonthSnapshot report={plan.data} lastBooking={lastBooking} />}
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
      <div className="grid gap-4">
        {plan.data && <Card className="p-5">
          <div className="flex items-center justify-between gap-3">
            <h2 className="section-title">Largest spending categories</h2>
            <Link to={"/analytics?month=" + month} className="inline-flex items-center gap-1 text-sm font-semibold text-primary">Analyze <ArrowUpRight className="size-4" /></Link>
          </div>
          <TopSpending report={plan.data} />
        </Card>}
        <Card className="p-5">
          <div className="flex items-center justify-between gap-3">
            <h2 className="section-title">Monthly spending limit</h2>
            <Link to={"/budgets?month=" + month} className="text-sm font-semibold text-primary">Manage budgets</Link>
          </div>
          {budget.isError && <ErrorNotice error={budget.error} />}
          {budget.data && <div className="mt-4">
            <p className="text-sm"><Money value={budget.data.spent} className="text-xl font-bold" /> spent
              {budget.data.amount != null && <> of <Money value={budget.data.amount} /></>}</p>
            {budget.data.amount == null ? <p className="mt-1 text-xs text-muted-foreground">No overall limit for {monthLabel(month)}.</p> : <>
              <Progress className="mt-3" value={Number(budget.data.spent) / Number(budget.data.amount) * 100}
                indicatorClassName={Number(budget.data.spent) > Number(budget.data.amount) ? "bg-red-500" : "bg-primary"} />
              <p className="mt-2 text-xs text-muted-foreground"><Money value={Number(budget.data.amount) - Number(budget.data.spent)} /> remaining</p>
            </>}
          </div>}
        </Card>
      </div>
      <div className="grid gap-4">
        {plan.data && !plan.data.forecast.closed_month && <Card className="p-5">
          <div className="flex items-center gap-2"><CalendarClock className="size-4 text-primary" /><h2 className="section-title">Payments still due</h2></div>
          {plan.data.forecast.due.length ? <>
            <ul className="mt-3 divide-y">
              {plan.data.forecast.due.slice(0, 4).map((payment, index) => <li key={index} className="flex items-start justify-between gap-3 py-2.5 text-sm">
                <span>{payment.name}<span className="block text-xs text-muted-foreground">{formatDate(payment.due)}</span></span>
                <Money value={payment.amount} className="shrink-0 font-semibold" />
              </li>)}
            </ul>
            <div className="mt-2 flex justify-between border-t pt-3 text-sm font-semibold"><span>Total still due</span><Money value={plan.data.forecast.scheduled_expenses} /></div>
          </> : <p className="mt-3 text-sm text-muted-foreground">No confirmed payments left on the schedule.</p>}
          <Link to={calendarLink} className="mt-3 inline-flex items-center gap-1 text-xs font-semibold text-primary">Open monthly details <ArrowRight className="size-3" /></Link>
        </Card>}
        <Card className="p-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2"><Wallet className="size-4 text-primary" /><h2 className="section-title">Reported balances</h2></div>
            <Link to="/accounts" className="text-xs font-semibold text-primary">Accounts</Link>
          </div>
          {accounts.isError && <ErrorNotice error={accounts.error} />}
          {accounts.isSuccess && !accounts.data.length && <p className="mt-3 text-sm text-muted-foreground">Import a statement to see reported balances.</p>}
          <ul className="mt-3 divide-y">
            {accounts.data?.map((account) => <li key={account.id} className="flex items-start justify-between gap-3 py-2.5 text-sm">
              <span>{account.name}<span className="block text-xs text-muted-foreground">{account.balance_as_of ? "As of " + formatDate(account.balance_as_of) : "No balance date provided"}</span></span>
              <span className="shrink-0 font-semibold">{account.balance != null
                ? <Money value={account.balance} currency={account.currency} /> : "Unavailable"}</span>
            </li>)}
          </ul>
        </Card>
      </div>
    </div>
  </div>;
}

function MonthSnapshot({ report, lastBooking }: { report: MonthlyFinancePlan; lastBooking?: string }) {
  const { actual, forecast, month } = report;
  const future = month > currentMonth();
  const metrics = [
    { label: "Income", recorded: actual.income, projected: forecast.income },
    { label: "Net spending", recorded: actual.net, projected: forecast.expenses },
    { label: "Monthly surplus", recorded: actual.surplus, projected: forecast.surplus },
  ];
  return <section className="overflow-hidden rounded-2xl bg-[#163f42] text-white shadow-card">
    <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-5 sm:px-7">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-display text-xl font-bold">{monthLabel(month)}</h2>
          <Badge tone={forecast.closed_month ? "neutral" : "info"}>{forecast.closed_month ? "Past month" : future ? "Forecast" : "In progress"}</Badge>
        </div>
        <p className="mt-2 text-xs text-teal-100/85">{lastBooking ? "Latest booking across accounts: " + formatDate(lastBooking) : "No booked transactions imported yet."}</p>
      </div>
      <Link to={"/monthly-plan?month=" + month} className="inline-flex items-center gap-1 rounded-lg border border-white/40 px-3 py-2 text-xs font-semibold hover:bg-white/10">
        Monthly cash flow <ArrowUpRight className="size-3.5" />
      </Link>
    </div>
    <dl className="mt-5 grid divide-y divide-white/15 border-t border-white/15 sm:grid-cols-3 sm:divide-x sm:divide-y-0">
      {metrics.map((metric) => <div key={metric.label} className="p-5 sm:px-7">
        <dt className="text-sm text-teal-50/90">{metric.label}</dt>
        <dd className="mt-1 text-2xl font-bold">{future && metric.projected == null ? "Unavailable" : <Money value={future ? metric.projected : metric.recorded} />}</dd>
        {!forecast.closed_month && !future && <dd className="mt-1 text-xs text-teal-100/85">By month end · {metric.projected == null ? "Unavailable" : <Money value={metric.projected} />}</dd>}
      </div>)}
    </dl>
  </section>;
}

function TopSpending({ report }: { report: MonthlyFinancePlan }) {
  const rows = report.category_tree.filter((row) => row.path.length === 1 && Number(row.net) > 0)
    .sort((a, b) => Number(b.net) - Number(a.net)).slice(0, 5);
  if (!rows.length) return <p className="mt-4 text-sm text-muted-foreground">
    No spending recorded for {monthLabel(report.month)}.{" "}
    <Link to={"/analytics?month=" + offsetMonth(report.month, -1)} className="font-semibold text-primary hover:underline">See the previous month</Link>
  </p>;
  const max = Number(rows[0].net);
  return <ul className="mt-4 space-y-3">
    {rows.map((row) => <li key={row.path[0]}>
      <Link to={"/monthly-plan?" + new URLSearchParams({ month: report.month, category: row.path[0] })} className="block rounded-md text-sm hover:text-primary">
        <span className="flex justify-between gap-3"><span>{row.path[0]}</span><Money value={row.net} className="font-semibold" /></span>
        <span className="mt-1 block h-1.5 rounded-full bg-slate-100"><span className="block h-full rounded-full bg-primary/75" style={{ width: Number(row.net) / max * 100 + "%" }} /></span>
      </Link>
    </li>)}
  </ul>;
}
