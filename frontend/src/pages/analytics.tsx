import { useQuery } from "@tanstack/react-query";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { currentMonth, MonthPicker, monthLabel, offsetMonth } from "@/components/month-picker";
import { Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import type { MonthlyFinancePlan } from "@/types/finance";

type Recorded = NonNullable<MonthlyFinancePlan["transactions"]>;
const scaledMoney = (value: string | number) => Math.round(Number(value) * 10_000);
const dayOf = (date: string) => Number(date.slice(8, 10));

function categoryAmounts(transactions: Recorded) {
  const values = new Map<string, number>();
  for (const tx of transactions) for (const part of tx.allocations) {
    const name = part.path[0];
    values.set(name, (values.get(name) ?? 0) + scaledMoney(part.net));
  }
  return values;
}

function complete(report: MonthlyFinancePlan | undefined, last: string | undefined) {
  if (!report?.forecast.closed_month || !last) return false;
  const lastDay = new Date(Number(report.month.slice(0, 4)), Number(report.month.slice(5)), 0).getDate();
  const first = report.transactions?.map((row) => row.date).sort()[0];
  return report.assumptions.coverage_confirmed || Boolean(first && dayOf(first) <= 5 && dayOf(last) >= lastDay - 4);
}

export function AnalyticsPage() {
  const [params, setParams] = useSearchParams();
  const requested = params.get("month");
  const explicitMonth = requested && /^\d{4}-(0[1-9]|1[0-2])$/.test(requested) && requested <= currentMonth() ? requested : null;
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: api.accounts, enabled: !explicitMonth });
  const latest = accounts.data?.flatMap((account) => account.last_booked_date ? [account.last_booked_date.slice(0, 7)] : []).sort().at(-1);
  const month = explicitMonth ?? latest ?? currentMonth();
  const [custom, setCustom] = useState(false);
  return <div className="page-grid">
    <PageHeader title="Spending analysis" description="See what drove spending and how it changed over comparable periods."
      actions={<>
        {!custom && <MonthPicker month={month} onChange={(value) => setParams({ month: value })} max={currentMonth()} />}
        <Button type="button" variant="outline" aria-pressed={custom} onClick={() => setCustom(!custom)}>{custom ? "Monthly view" : "Custom dates"}</Button>
      </>} />
    {!explicitMonth && accounts.isPending ? <LoadingBlock label="Finding the latest month with activity" />
      : custom ? <RangeAnalysis month={month} /> : <MonthlyAnalysis month={month} onMonth={(value) => setParams({ month: value })} />}
  </div>;
}

function MonthlyAnalysis({ month, onMonth }: { month: string; onMonth: (value: string) => void }) {
  const previousMonth = offsetMonth(month, -1);
  const selected = useQuery({ queryKey: ["monthly-plan", month], queryFn: () => api.monthPlan(month) });
  const prior = useQuery({ queryKey: ["monthly-plan", previousMonth], queryFn: () => api.monthPlan(previousMonth) });
  if (selected.isError) return <ErrorNotice error={selected.error} />;
  if (selected.isPending) return <LoadingBlock label="Loading spending analysis" />;
  const report = selected.data;
  const transactions = report.transactions ?? [];
  if (!transactions.length) return <EmptyState title={"No activity for " + monthLabel(month)} description="This view uses booked transactions from your imports."
    action={<Button type="button" variant="outline" onClick={() => onMonth(previousMonth)}>View {monthLabel(previousMonth)}</Button>} />;
  const priorTransactions = prior.data?.transactions ?? [];
  const last = transactions.map((tx) => tx.date).sort().at(-1);
  const priorLast = priorTransactions.map((tx) => tx.date).sort().at(-1);
  const wholeMonth = complete(report, last) && complete(prior.data, priorLast);
  const sharedDay = last && priorLast && !wholeMonth ? Math.min(dayOf(last), dayOf(priorLast)) : null;
  const comparable = priorTransactions.length > 0;
  const comparisonRows = sharedDay == null ? transactions : transactions.filter((tx) => dayOf(tx.date) <= sharedDay);
  const earlierRows = sharedDay == null ? priorTransactions : priorTransactions.filter((tx) => dayOf(tx.date) <= sharedDay);
  const thisPeriod = categoryAmounts(comparisonRows);
  const lastPeriod = categoryAmounts(earlierRows);
  const categories = [...categoryAmounts(transactions)].sort((a, b) => b[1] - a[1]);
  const changes = [...new Set([...thisPeriod.keys(), ...lastPeriod.keys()])]
    .map((name) => {
      const current = thisPeriod.get(name) ?? 0;
      const previous = lastPeriod.get(name) ?? 0;
      return { name, current, previous, difference: current - previous };
    })
    .filter((row) => row.difference !== 0)
    .sort((a, b) => Math.abs(b.difference) - Math.abs(a.difference)).slice(0, 6);
  const purchases = transactions.flatMap((tx) => {
    const amount = tx.allocations.reduce((sum, part) => sum + scaledMoney(part.net), 0);
    return amount > 0 ? [{ tx, amount }] : [];
  }).sort((a, b) => b.amount - a.amount);
  const merchants = new Map<string, { amount: number; count: number }>();
  for (const { tx, amount } of purchases) {
    if (!tx.merchant_name) continue;
    const previous = merchants.get(tx.merchant_name) ?? { amount: 0, count: 0 };
    merchants.set(tx.merchant_name, { amount: previous.amount + amount, count: previous.count + 1 });
  }
  return <>
    <Card className="p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="section-title">{monthLabel(month)}</h2>
        <span className="text-xs text-muted-foreground">Last booked entry · {formatDate(last)}</span>
      </div>
      <dl className="mt-4 grid gap-3 sm:grid-cols-4">
        {([["Income", report.actual.income], ["Net spending", report.actual.net], ["Surplus", report.actual.surplus], ["Refunds and credits", report.actual.credits]] as const).map(([label, amount]) =>
          <div key={label} className="rounded-xl bg-slate-50 p-3"><dt className="text-xs text-muted-foreground">{label}</dt><dd className="mt-1 text-lg font-bold"><Money value={amount} /></dd></div>)}
      </dl>
    </Card>
    <div className="grid items-start gap-4 xl:grid-cols-2">
      <Card className="p-5">
        <h2 className="section-title">Net spending by category</h2>
        <CategoryBars rows={categories} month={month} />
      </Card>
      <Card className="p-5">
        <h2 className="section-title">What changed from {monthLabel(previousMonth)}</h2>
        <p className="mt-1 text-xs text-muted-foreground">{prior.isPending ? "Loading comparison…" : !comparable ? "No previous-month activity is available."
          : wholeMonth ? "Comparison of recorded full-month totals." : "Comparing booked entries through day " + sharedDay + " in both months."}</p>
        {prior.isError && <ErrorNotice error={prior.error} />}
        {comparable && <ul className="mt-3 divide-y">
          {changes.map((row) => <li key={row.name} className="flex justify-between gap-3 py-2.5 text-sm">
            <span>{row.name}<span className="block text-xs text-muted-foreground"><Money value={row.previous / 10_000} /> → <Money value={row.current / 10_000} /></span></span>
            <span className={row.difference > 0 ? "flex shrink-0 items-center gap-1 font-semibold text-amber-800" : "flex shrink-0 items-center gap-1 font-semibold text-emerald-700"}>
              {row.difference > 0 ? <ArrowUpRight className="size-4" /> : <ArrowDownRight className="size-4" />}
              <Money value={row.difference / 10_000} />
            </span>
          </li>)}
          {!changes.length && <li className="mt-2 text-sm text-muted-foreground">No category changes in the comparison period.</li>}
        </ul>}
      </Card>
      <Card className="p-5">
        <h2 className="section-title">Largest booked purchases</h2>
        <ul className="mt-3 divide-y">
          {purchases.slice(0, 6).map(({ tx, amount }) => <li key={tx.id}>
            <Link to={"/transactions?transaction_id=" + encodeURIComponent(tx.id)} className="flex items-start justify-between gap-3 py-2.5 text-sm hover:text-primary">
              <span className="min-w-0 break-words">{tx.merchant_name || tx.description}<span className="block text-xs text-muted-foreground">{formatDate(tx.date)}</span></span>
              <Money value={amount / 10_000} className="shrink-0 font-semibold" />
            </Link>
          </li>)}
        </ul>
        {!purchases.length && <p className="mt-2 text-sm text-muted-foreground">No purchases in this month.</p>}
      </Card>
      <Card className="p-5">
        <h2 className="section-title">Top merchants</h2>
        <p className="mt-1 text-xs text-muted-foreground">Booked purchase totals before refunds.</p>
        <ul className="mt-3 divide-y">
          {[...merchants].sort((a, b) => b[1].amount - a[1].amount).slice(0, 6).map(([name, row]) =>
            <li key={name} className="flex justify-between gap-3 py-2.5 text-sm"><span>{name}
              <span className="block text-xs text-muted-foreground">{row.count} purchases</span></span><Money value={row.amount / 10_000} className="shrink-0 font-semibold" /></li>)}
        </ul>
        {!merchants.size && <p className="mt-2 text-sm text-muted-foreground">No merchant details in this month.</p>}
      </Card>
    </div>
  </>;
}

function CategoryBars({ rows, month }: { rows: Array<[string, number]>; month?: string }) {
  const maximum = Math.max(1, ...rows.map((entry) => Math.abs(entry[1])));
  if (!rows.length) return <p className="mt-3 text-sm text-muted-foreground">No spending in this period.</p>;
  return <ul className="mt-4 space-y-3">
    {rows.map(([name, total]) => {
      const detail = <>
        <span className="flex justify-between gap-3"><span>{name}</span><Money value={total / 10_000} className="font-semibold" /></span>
        <span className="mt-1 block h-1.5 rounded-full bg-slate-100"><span className={total < 0 ? "block h-full rounded-full bg-emerald-500" : "block h-full rounded-full bg-primary/80"}
          style={{ width: Math.abs(total) / maximum * 100 + "%" }} /></span>
      </>;
      return <li key={name} className="text-sm">{month
        ? <Link className="block hover:text-primary" to={"/monthly-plan?" + new URLSearchParams({ month, category: name })}>{detail}</Link>
        : detail}</li>;
    })}
  </ul>;
}

function RangeAnalysis({ month }: { month: string }) {
  const [from, setFrom] = useState(month + "-01");
  const [to, setTo] = useState(() => {
    const day = new Date(Number(month.slice(0, 4)), Number(month.slice(5)), 0).getDate();
    return month + "-" + String(day).padStart(2, "0");
  });
  const valid = Boolean(from && to && from <= to);
  const result = useQuery({ queryKey: ["analytics", from, to], queryFn: () => api.analytics(from, to), enabled: valid });
  return <>
    <Card className="flex flex-wrap items-end gap-3 p-5">
      <label className="text-sm">From<Input type="date" value={from} max={to} onChange={(event) => setFrom(event.target.value)} /></label>
      <label className="text-sm">To<Input type="date" value={to} min={from} onChange={(event) => setTo(event.target.value)} /></label>
    </Card>
    {valid && result.isPending && <LoadingBlock label="Loading the selected dates" />}
    {result.isError && <ErrorNotice error={result.error} />}
    {result.data && <Card className="p-5">
      <h2 className="section-title">Spending by category in this range</h2>
      <CategoryBars rows={result.data.category_trends.map((row) => [row.category, scaledMoney(row.amount)])} />
      <h3 className="mt-5 border-t pt-4 text-sm font-semibold">Monthly income and net spending in the selected dates</h3>
      <ul className="mt-2 divide-y text-sm">
        {result.data.monthly.map((row) => <li key={row.month} className="flex flex-wrap justify-between gap-2 py-2">
          <span>{monthLabel(row.month)}</span><span>Income <Money value={row.income} className="font-semibold" /> · Spending <Money value={row.expenses} className="font-semibold" /></span>
        </li>)}
      </ul>
    </Card>}
  </>;
}
