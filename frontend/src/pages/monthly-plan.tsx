import { saveReport } from "@/companion/files";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowDownToLine, ArrowUp, ArrowUpDown, ArrowUpRight, ChevronDown, ChevronLeft, ChevronRight, Minus } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Badge, Button, Card, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { CashbackLabel, CashbackList, netAfterCashback, type CashbackRule } from "@/components/cashback";
import { byPaymentAmount, formatMoney } from "@/lib/utils";
import type { Category, MonthlyFinancePlan, MonthlyPlanInput, RecurringPayment } from "@/types/finance";

function monthAtOffset(month: string, offset: number) {
  const day = new Date(Number(month.slice(0, 4)), Number(month.slice(5)) - 1 + offset, 1);
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}`;
}

const currentMonth = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
};

const sections = ["Overview", "Plan settings", "Commitments", "Export"] as const;
type Section = typeof sections[number];
type ReportTransaction = NonNullable<MonthlyFinancePlan["transactions"]>[number];

export function MonthlyPlanPage() {
  const [params, setParams] = useSearchParams();
  const requestedMonth = params.get("month");
  const month = requestedMonth && /^\d{4}-(0[1-9]|1[0-2])$/.test(requestedMonth) ? requestedMonth : currentMonth();
  const setMonth = (next: string) => setParams({ month: next });
  const [section, setSection] = useState<Section>(params.has("commitment") ? "Commitments" : "Overview");
  const plan = useQuery({ queryKey: ["monthly-plan", month], queryFn: () => api.monthPlan(month) });
  return <div className="page-grid">
    <PageHeader title="Monthly cash flow" description={plan.data?.scope}
      actions={<div className="flex flex-wrap items-center gap-1">
        <Button type="button" variant="outline" size="icon" aria-label="Previous month" onClick={() => setMonth(monthAtOffset(month, -1))}><ChevronLeft className="size-4" /></Button>
        <Input className="w-auto" aria-label="Report month" type="month" value={month} onChange={(event) => { if (/^\d{4}-\d{2}$/.test(event.target.value)) setMonth(event.target.value); }} />
        <Button type="button" variant="outline" size="icon" aria-label="Next month" onClick={() => setMonth(monthAtOffset(month, 1))}><ChevronRight className="size-4" /></Button>
        <Button type="button" variant="ghost" size="sm" onClick={() => setMonth(currentMonth())} disabled={month === currentMonth()}>This month</Button>
      </div>} />
    <nav aria-label="Monthly cash flow views" className="flex flex-wrap gap-1 border-b pb-2">
      {sections.map((item) => <Button key={item} type="button" variant={section === item ? "secondary" : "ghost"} aria-current={section === item ? "page" : undefined} onClick={() => setSection(item)}>{item}</Button>)}
      <Button type="button" variant="outline" className="sm:ml-auto" onClick={() => {
        setMonth(monthAtOffset(currentMonth(), 1));
        setSection("Overview");
      }}>Forecast next month</Button>
    </nav>
    {section === "Commitments" ? <Commitments initialSelection={params.get("commitment") ?? ""} clearInitialSelection={() => {
      if (!params.has("commitment")) return;
      const next = new URLSearchParams(params);
      next.delete("commitment");
      setParams(next, { replace: true });
    }} /> : section === "Export" ? <ExportReport key={month} month={month} /> : <>
      {plan.isLoading && <LoadingBlock label="Loading monthly report" />}
      {plan.isError && <ErrorNotice error={plan.error} />}
      {plan.data && (section === "Overview"
        ? <MonthOverview key={month} report={plan.data} onNavigate={setSection} initialCategory={params.get("category")} />
        : <PlanSettings key={month} month={month} report={plan.data} />)}
    </>}
  </div>;
}

function MonthOverview({ report, onNavigate, initialCategory }: { report: MonthlyFinancePlan; onNavigate: (section: Section) => void; initialCategory: string | null }) {
  const { actual, forecast } = report;
  const [openMetric, setOpenMetric] = useState<"income" | "spending" | "surplus" | null>(null);
  const future = report.month > currentMonth();
  const booked = [...(forecast.matched ?? [])].sort(byPaymentAmount);
  const bookedTotal = sumAmounts(booked.map((row) => row.amount));
  const metrics = [
    { key: "income", label: "Income", actual: actual.income, forecast: forecast.income, remaining: forecast.remaining_income },
    { key: "spending", label: "Net spending", actual: actual.net, forecast: forecast.expenses, remaining: forecast.remaining_expenses },
    { key: "surplus", label: "Monthly surplus", actual: actual.surplus, forecast: forecast.surplus, remaining: null },
  ] as const;
  return <>
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b bg-slate-50 px-5 py-3">
        <Badge tone={forecast.closed_month ? "neutral" : "info"}>{forecast.closed_month ? "Past month" : future ? "Future month" : "In progress"}</Badge>
        <span className="text-sm text-muted-foreground">Surplus is income minus net spending.</span>
      </div>
      <dl className="grid divide-y md:grid-cols-3 md:divide-x md:divide-y-0">
        {metrics.map((metric) => <div key={metric.key} className="relative min-w-0 p-5 hover:bg-slate-50 sm:p-6">
          <dt className="text-sm font-semibold text-slate-700">
            <button type="button" className="inline-flex items-center gap-1 text-primary after:absolute after:inset-0" aria-expanded={openMetric === metric.key} aria-controls={`monthly-${metric.key}-details`} onClick={() => setOpenMetric((open) => open === metric.key ? null : metric.key)}>
              {metric.label} <ChevronDown className={`size-4 ${openMetric === metric.key ? "rotate-180" : ""}`} aria-hidden="true" />
            </button>
          </dt>
          <dd className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">
            <Amount value={future ? metric.forecast : metric.actual} />
          </dd>
          {!forecast.closed_month && <dd className="mt-1 text-xs text-muted-foreground">{future ? "Forecast for the month" : "Recorded to date"}</dd>}
          {!forecast.closed_month && !future && <dd className="mt-4 flex flex-wrap justify-between gap-x-3 border-t pt-3 text-sm text-slate-700">
            <span>By month end</span><strong><Amount value={metric.forecast} /></strong>
          </dd>}
          {!forecast.closed_month && !future && metric.key !== "surplus" && <dd className="mt-2 flex flex-wrap justify-between gap-x-3 text-xs text-muted-foreground">
            <span>Still expected</span><Amount value={metric.remaining} />
          </dd>}
        </div>)}
      </dl>
    </Card>
    {report.account_balance && <AccountBalanceForecast balance={report.account_balance} closed={forecast.closed_month} />}
    {!forecast.closed_month && report.transactions?.length === 0 && <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-slate-50 px-5 py-3">
      <p className="text-sm text-slate-700">No transactions recorded for this month. You can set up the forecast using past months.</p>
      <Button type="button" size="sm" variant="outline" onClick={() => onNavigate("Plan settings")}>Choose living expense categories</Button>
    </div>}
    {openMetric === "spending" && <NetSpendingDetails report={report} onEdit={() => onNavigate("Plan settings")} />}
    {openMetric === "income" && <MonthlyIncomeDetails report={report} />}
    {openMetric === "surplus" && <Card id="monthly-surplus-details" className="p-5">
      <h2 className="section-title">{forecast.closed_month ? "How recorded surplus adds up" : "How monthly surplus is forecast"}</h2>
      <Amounts values={{ "Income": forecast.income, "Net spending": forecast.expenses }} />
      <SectionTotal label="Total monthly surplus" value={forecast.surplus} />
    </Card>}
    <div className={`grid items-start gap-4 ${future ? "" : "xl:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]"}`}>
      {!future && <SpendingExplorer report={report} initialCategory={initialCategory} />}
      <div className="grid gap-4">
        {(!forecast.closed_month || !!booked.length || !!forecast.cashbacks?.length) && <Card className="p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="section-title">{forecast.closed_month ? "Booked commitments" : "Scheduled this month"}</h2>
            <Button type="button" size="sm" variant="outline" onClick={() => onNavigate("Commitments")}>Manage</Button>
          </div>
          {!forecast.closed_month && <ScheduledPayments forecast={forecast} />}
          {!!booked.length && <section className={forecast.closed_month ? "mt-2" : "mt-4 border-t pt-4"}>
            {!forecast.closed_month && <h3 className="text-sm font-semibold">Booked commitments</h3>}
            <ul className="mt-2 divide-y">
            {booked.map((row) => <li key={row.transaction_id}>
              <Link to={`/transactions?transaction_id=${encodeURIComponent(row.transaction_id)}`} className="flex items-start justify-between gap-3 py-2.5 text-sm hover:text-primary">
                <span><span className="font-medium">{row.name}</span><span className="block text-xs text-muted-foreground">{row.booked_date ?? row.due} · {row.automatic ? "Matched automatically" : "Linked to a payment"}</span>
                  {row.scheduled_amount && Number(row.scheduled_amount) !== Number(row.amount) &&
                    <span className="block text-xs text-muted-foreground">Plan amount <Money value={row.scheduled_amount} /> · Actual used</span>}
                </span>
                <span className="flex shrink-0 items-center gap-1"><Money value={row.amount} /><ArrowUpRight className="size-3" aria-hidden="true" /></span>
              </Link>
            </li>)}
            </ul>
            <SectionTotal label="Total booked payments" value={bookedTotal} />
          </section>}
          <CashbackList rows={forecast.cashbacks}/>
          {forecast.cashbacks?.length ?
            <SectionTotal label="Net commitments this month" value={sumAmounts([actual.recurring,forecast.scheduled_expenses,-Number(forecast.remaining_cashback ?? 0)])}/> :
            !forecast.closed_month && !!booked.length && !!forecast.due.length &&
            <SectionTotal label="Total commitments this month" value={sumAmounts([bookedTotal, forecast.scheduled_expenses])} />}
        </Card>}
        {!future && <Card className="p-5">
          <h2 className="section-title">Recorded spending</h2>
          <Amounts values={{ "Gross spending": actual.gross, "Refunds and credits": actual.credits }} />
          <div className="mt-3">
            <RecordedSpendingGroups report={report} />
          </div>
          <SectionTotal label="Total recorded net spending" value={actual.net} />
        </Card>}
      </div>
    </div>
  </>;
}

function ScheduledPayments({ forecast }: { forecast: MonthlyFinancePlan["forecast"] }) {
  const due = [...forecast.due].sort(byPaymentAmount);
  return <>
    {due.length ? <ul className="mt-2 divide-y">
      {due.map((row, index) => <li key={index} className="flex items-start justify-between gap-3 py-2.5 text-sm">
        <div className="min-w-0">
          <p className="break-words font-medium">{row.name}</p>
          <p className="text-xs text-muted-foreground">{row.due}{row.overdue && " · Due date passed"}</p>
          {row.ambiguous && <p className="text-xs text-amber-700">Multiple possible matches. Still included until linked in Manage.</p>}
        </div>
        <Money value={row.amount} className="shrink-0" />
      </li>)}
    </ul> : <p className="mt-3 text-sm text-muted-foreground">No outstanding confirmed payments this month.</p>}
    <SectionTotal label="Total scheduled payments" value={forecast.scheduled_expenses} />
  </>;
}

function MonthlyIncomeDetails({ report }: { report: MonthlyFinancePlan }) {
  const { actual, assumptions, forecast } = report;
  const rows = (report.transactions ?? []).filter((tx) => tx.type === "income" && Number(tx.amount) > 0)
    .map((tx) => ({ tx, amount: tx.amount }));
  return <Card id="monthly-income-details" className="p-5">
    <h2 className="section-title">{forecast.closed_month ? "How recorded income adds up" : "How income is forecast"}</h2>
    <div className="mt-3">
      <h3 className="text-sm font-semibold">Recorded income</h3>
      <TransactionRows rows={rows} />
      <SectionTotal label="Total recorded income" value={actual.income} />
    </div>
    {!forecast.closed_month && <div className="mt-4 border-t pt-4">
      {assumptions.income_override != null
        ? <Amounts values={{ "Manual monthly estimate": assumptions.income_override }} />
        : <>
          <h3 className="text-sm font-semibold">Historical income</h3>
          <p className="mt-1 text-xs text-muted-foreground"><Baseline report={report} income /></p>
          <Amounts values={forecast.income_history ?? {}} />
          <SectionTotal label="Historical monthly average" value={assumptions.income_historical_average} />
        </>}
      <Amounts values={{ "Still expected": forecast.remaining_income }} />
      <SectionTotal label="Total forecast income" value={forecast.income} />
    </div>}
  </Card>;
}

function RecordedSpendingGroups({ report }: { report: MonthlyFinancePlan }) {
  const { actual } = report;
  const groups = [
    { key: "living", label: "Living expenses", total: actual.living },
    { key: "commitments", label: "Linked commitments", total: actual.recurring },
    { key: "other", label: "Other spending and credits", total: actual.other_expenses },
  ] as const;
  return groups.map(({ key, label, total }) => {
    const rows = (report.transactions ?? []).flatMap((tx) => {
      const parts = tx.allocations.filter((part) => part.bucket === key);
      return parts.length ? [{
        tx, amount: sumAmounts(parts.map((part) => part.net)),
        detail: [...new Set(parts.map((part) => part.path.join(" › ")))].join(" · "),
      }] : [];
    });
    return <details key={key} className="group border-t py-2.5">
      <summary className="flex cursor-pointer items-center justify-between gap-2 text-sm font-semibold">
        {label}
        <span className="flex shrink-0 items-center gap-2">
          <span className="group-open:hidden"><Amount value={total} /></span>
          <ChevronDown className="size-4 group-open:rotate-180" aria-hidden="true" />
        </span>
      </summary>
      <TransactionRows rows={rows} />
      <SectionTotal label={`Total ${label.toLowerCase()}`} value={total} />
    </details>;
  });
}

const methods: Record<string, string> = {
  Calendar: "Monthly average scaled to days left",
  "Recent months": "More weight on recent months",
  Smoothing: "Recent months weighted exponentially",
  "Typical month": "Median monthly spending, scaled to days left",
  "Weekday mix": "Typical spend for each remaining weekday",
  "Shopping pace": "Shopping days and typical basket size, with large purchases capped",
  "Month pattern": "Typical spending in this part of the month",
  Blend: "Median of five estimates including pace and weekdays",
};

function LivingOutlook({ report }: { report: MonthlyFinancePlan }) {
  const detail = report.forecast.living_detail;
  if (!detail?.rows.length) return null;
  return <section className="mt-4 rounded-xl border bg-slate-50 p-4 text-sm">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h3 className="font-semibold">Variable living costs</h3>
      <span>{detail.days} days estimated · <strong className="text-primary"><Amount value={report.forecast.remaining_living} /></strong></span>
    </div>
    <p className="mt-1 text-xs text-muted-foreground">{detail.through
      ? `Latest booking: ${detail.latest_booking}. Forecast covers the days after ${detail.through}.`
      : "Full month forecast. No bookings yet."}</p>
    {detail.stale &&
      <p className="mt-2 text-xs text-amber-800">A week or more has no bookings. The estimate includes these days. Import recent statements to narrow the gap.</p>}
    {detail.low && detail.high && detail.mae && <div className="mt-3 rounded-lg border bg-white p-3">
      Planning range for remaining costs <strong><Money value={detail.low} /> – <Money value={detail.high} /></strong>
      <p className="mt-1 text-xs text-muted-foreground">Average absolute error across {detail.samples} past months: <Money value={detail.mae} />. The range uses past errors at this point in the month. Actual costs can fall outside it.</p>
    </div>}
    <div className="mt-3 grid grid-cols-[1fr_auto_auto] gap-x-3 border-b pb-2 text-right text-xs text-muted-foreground">
      <span className="text-left">Category &amp; method</span><span>Booked</span><span>Expected</span>
      {detail.rows.map(row => <div key={JSON.stringify(row.path)} className="contents">
        <div className="pt-3 text-left"><strong className="text-slate-900">{row.path.join(" › ")}</strong>
          <div className="mt-1">{methods[row.method] ?? row.method}{row.pace_adjusted && " · Adjusted for this month’s pace"} · {row.tested_months} months tested</div>
        </div>
        <span className="pt-3"><Money value={row.spent} /></span>
        <strong className="pt-3 text-primary"><Money value={row.remaining} /></strong>
      </div>)}
    </div>
    <SectionTotal label="Living costs by month end" value={report.assumptions.living_estimate} />
  </section>;
}

function NetSpendingDetails({ report, onEdit }: { report: MonthlyFinancePlan; onEdit: () => void }) {
  const [sortByGroup, setSortByGroup] = useState<Partial<Record<"living" | "other", "ascending" | "descending">>>({});
  const { actual, assumptions, forecast } = report;
  const hasSelection = assumptions.living_category_ids != null;
  const selectedPaths = assumptions.living_category_paths ?? [];
  const rows = forecast.baseline_categories ?? [];
  return <Card id="monthly-spending-details" className="p-5 sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="section-title">{forecast.closed_month ? "How recorded spending adds up" : "How net spending is forecast"}</h2>
      <Button type="button" size="sm" variant="outline" onClick={onEdit}>Edit estimates & categories</Button>
    </div>
    {forecast.closed_month ? <>
      <Amounts values={{ "Gross spending": actual.gross, "Refunds and credits deducted": actual.credits }} />
      <SectionTotal label="Total recorded net spending" value={actual.net} />
    </> : <>
      <Amounts values={{
        "Already recorded": actual.net,
        "Remaining living expenses": forecast.remaining_living,
        "Scheduled commitments still due": forecast.scheduled_expenses,
        ...(Number(forecast.remaining_cashback)>0 ? {"Expected cashback": String(-Number(forecast.remaining_cashback))} : {}),
        "Planned one-offs": assumptions.planned_one_off,
      }} />
      <SectionTotal label="Total forecast net spending" value={forecast.expenses} />
      <LivingOutlook report={report} />
      <div className="mt-4 border-t pt-4">
        <h3 className="text-sm font-semibold">Living cost categories</h3>
        <p className="mt-1 text-sm text-muted-foreground">{hasSelection ? selectedPaths.map((path) => path.join(" › ")).join(" · ") || "No categories selected." : "All regular variable categories are selected."}</p>
        <p className="mt-1 text-sm text-muted-foreground">Categories qualify after two covered months, or three separate spending days across last month and this month with spending in both. Amazon purchases, one-offs and linked commitments are excluded.</p>
        {assumptions.living_override != null && <p className="mt-2 text-sm">Manual living expense estimate <Money value={assumptions.living_override} />. The historical amounts below are for comparison.</p>}
      </div>
      <div className="mt-4 border-t pt-4">
        <h3 className="text-sm font-semibold">Historical source by category</h3>
        <p className="mt-1 text-sm text-muted-foreground"><Baseline report={report} /></p>
        {!!rows.length && <p className="mt-1 text-xs text-muted-foreground">Monthly averages are compared with the median in each group. Typical means within 20% of that median.</p>}
        {([true, false] as const).map((living) => {
          const entries = rows.filter((row) => row.living === living);
          if (!entries.length) return null;
          const group = living ? "living" : "other";
          const groupLabel = living ? "Living expenses" : "Excluded from the forecast";
          const sort = sortByGroup[group];
          const SortIcon = sort === "ascending" ? ArrowUp : sort === "descending" ? ArrowDown : ArrowUpDown;
          const sortedAverages = entries.map((row) => Math.round(Number(row.average_net) * 100)).sort((a, b) => a - b);
          const middle = Math.floor(sortedAverages.length / 2);
          const median = (sortedAverages[middle] + sortedAverages[Math.floor((sortedAverages.length - 1) / 2)]) / 2;
          const monthlyTotals = assumptions.baseline_months.map((_, index) =>
            sumAmounts(entries.map((row) => row.monthly_net[index] ?? "0"))
          );
          if (sort) {
            entries.sort((a, b) => sort === "ascending"
              ? Number(a.average_net) - Number(b.average_net)
              : Number(b.average_net) - Number(a.average_net));
          }
          return <details key={String(living)} className="mt-3 rounded-lg border px-3 py-2">
            <summary className="cursor-pointer text-sm font-medium">{groupLabel} · {entries.length} {entries.length === 1 ? "category" : "categories"}</summary>
            <div className="mt-2 overflow-x-auto">
              <table aria-label={groupLabel} className="w-full text-sm">
                <thead><tr className="border-b text-left">
                  <th scope="col" className="py-2 pr-3">Category</th>
                  {assumptions.baseline_months.map((month) => <th key={month} scope="col" className="px-2 py-2 text-right">{month}</th>)}
                  <th scope="col" aria-sort={sort ?? "none"} className="pl-2 text-right">
                    <button type="button" className="inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-1 text-primary hover:bg-secondary"
                      onClick={() => setSortByGroup((current) => ({ ...current, [group]: current[group] === "descending" ? "ascending" : "descending" }))}>
                      Monthly average <SortIcon className="size-3.5" aria-hidden="true" />
                    </button>
                  </th>
                </tr></thead>
                <tbody className="divide-y">
                  {entries.map((row) => <tr key={pathKey(row.path)}>
                    <th scope="row" className="py-2 pr-3 text-left font-normal">{row.path.join(" › ")}</th>
                    {row.monthly_net.map((value, index) => <td key={assumptions.baseline_months[index]} className="whitespace-nowrap px-2 py-2 text-right"><Money value={value} /></td>)}
                    <td className="whitespace-nowrap py-1.5 pl-2 text-right"><RelativeAverage value={row.average_net} medianCents={median} /></td>
                  </tr>)}
                </tbody>
                <tfoot className="border-t bg-slate-50 text-right font-semibold">
                  <tr>
                    <th scope="row" className="px-2 py-2 text-left">Total {groupLabel.toLowerCase()}</th>
                    {monthlyTotals.map((total, index) => <td key={assumptions.baseline_months[index]} className="whitespace-nowrap px-2 py-2"><Money value={total} /></td>)}
                    <td className="whitespace-nowrap px-2 py-2"><Money value={sumAmounts(monthlyTotals) / Math.max(1, monthlyTotals.length)} /></td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </details>;
        })}
      </div>
      {!!forecast.due.length && <div className="mt-4 border-t pt-4">
        <h3 className="text-sm font-semibold">Payments still due</h3>
        <ScheduledPayments forecast={forecast} />
      </div>}
    </>}
  </Card>;
}

function RelativeAverage({ value, medianCents }: { value: string; medianCents: number }) {
  const difference = Math.round(Number(value) * 100) - medianCents;
  const tolerance = Math.abs(medianCents) / 5;
  const { label, Icon, tone } = difference > tolerance
    ? { label: "High", Icon: ArrowUp, tone: "warning" as const }
    : difference < -tolerance
      ? { label: "Low", Icon: ArrowDown, tone: "positive" as const }
      : { label: "Typical", Icon: Minus, tone: "neutral" as const };

  return <span className="inline-flex items-center gap-2.5" title={`Group median: ${formatMoney(medianCents / 100)}`}>
    <Money value={value} className="font-semibold" />
    <Badge tone={tone} className="min-w-[4.5rem] justify-center gap-1">
      <Icon className="size-3" aria-hidden="true" />{label}
    </Badge>
  </span>;
}

function Baseline({ report, income = false }: { report: MonthlyFinancePlan; income?: boolean }) {
  const assumptions = report.assumptions;
  const months = income ? assumptions.income_baseline_months ?? assumptions.baseline_months : assumptions.baseline_months;
  const source = income ? assumptions.income_baseline_source ?? assumptions.baseline_source : assumptions.baseline_source;
  if (!months.length) return <>No usable closed months in this window. Enter a manual estimate or confirm coverage on a past month.</>;
  return <>{source === "provisional" ? "Provisional average" : "Confirmed months"} · {months.join(", ")}{source === "provisional" && ". Bookings span these months. Confirm coverage in each past month’s settings."}</>;
}

function AccountBalanceForecast({ balance, closed }: {
  balance: NonNullable<MonthlyFinancePlan["account_balance"]>; closed: boolean;
}) {
  const partial = balance.current_known_accounts < balance.owned_accounts;
  const closingPartial = balance.month_end_known_accounts < balance.owned_accounts;
  return <Card className="p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="section-title">Account balances</h2>
      <Link to="/accounts" className="text-sm font-semibold text-primary hover:underline">View accounts</Link>
    </div>
    <dl className="mt-4 grid gap-3 sm:grid-cols-2">
      <div className="rounded-xl bg-slate-50 p-4">
        <dt className="text-sm font-medium">Current balance · {balance.currency}</dt>
        <dd className="mt-1 text-2xl font-semibold"><Amount value={balance.current} /></dd>
        <dd className="mt-1 text-xs text-muted-foreground">{balance.current_known_accounts} of {balance.owned_accounts} owned {balance.currency} accounts with balance data</dd>
      </div>
      <div className="rounded-xl bg-secondary/60 p-4">
        <dt className="text-sm font-medium">{closed ? "Month-end balance from records" : "Projected month-end balance"}</dt>
        <dd className="mt-1 text-2xl font-semibold"><Amount value={balance.month_end} /></dd>
        {balance.change_from_current != null && <dd className="mt-1 text-xs text-muted-foreground">
          Expected change from current balance <strong><Amount value={balance.change_from_current} /></strong>
        </dd>}
        {closed && closingPartial && <dd className="mt-1 text-xs text-muted-foreground">
          {balance.month_end_known_accounts} of {balance.owned_accounts} owned {balance.currency} accounts had balance data by month end
        </dd>}
        {!closed && balance.month_end == null && <dd className="mt-1 text-xs text-muted-foreground">
          {balance.forecast_horizon_exceeded ? "Balance forecasts are available up to 24 months ahead."
            : partial || balance.current == null ? "A balance is needed for each owned EUR account."
              : "An income and spending estimate is needed for each month in the forecast."}
        </dd>}
      </div>
    </dl>
    <p className="mt-3 text-xs text-muted-foreground">
      Balances use the latest imported statements and booked account movements. Forecasts add only the cash flow still expected through month end.
      {balance.other_currency_accounts > 0 && " Balances in other currencies are shown separately in Accounts."}
    </p>
  </Card>;
}

function Amount({ value }: { value: string | number | null | undefined }) {
  return value == null ? <span className="text-sm font-normal text-muted-foreground">Insufficient data</span>
    : <Money value={value} className={Number(value) < 0 ? "text-red-700" : undefined} />;
}

function sumAmounts(values: Array<string | number>) {
  return values.reduce<number>((total, value) => total + Math.round(Number(value) * 10_000), 0) / 10_000;
}

function SectionTotal({ label, value }: { label: string; value: string | number | null | undefined }) {
  return <dl className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5 text-sm font-semibold">
    <div className="flex items-baseline justify-between gap-3"><dt>{label}</dt><dd className="shrink-0"><Amount value={value} /></dd></div>
  </dl>;
}

function Amounts({ values }: { values: Record<string, string | null> }) {
  return <dl className="mt-3 space-y-2.5 text-sm">
    {Object.entries(values).map(([label, amount]) => <div key={label} className="flex justify-between gap-3"><dt>{label}</dt><dd className="text-right font-medium"><Amount value={amount} /></dd></div>)}
  </dl>;
}

const pathKey = (path: string[]) => JSON.stringify(path);

function SpendingExplorer({ report, initialCategory }: { report: MonthlyFinancePlan; initialCategory: string | null }) {
  const [selected, setSelected] = useState<string[] | null>(initialCategory ? [initialCategory] : null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const tree = report.category_tree ?? [];
  const childrenByParent = new Map<string, typeof tree>();
  for (const row of tree) {
    const key = pathKey(row.path.slice(0, -1));
    const siblings = childrenByParent.get(key) ?? [];
    siblings.push(row);
    childrenByParent.set(key, siblings);
  }
  const roots = tree.filter((row) => row.path.length === 1).sort((a, b) => Number(b.net) - Number(a.net));
  const rows = selected ? (report.transactions ?? []).flatMap((tx) => {
    const parts = (tx.allocations ?? []).filter((part) => selected.every((name, index) => part.path[index] === name));
    return parts.length ? [{ tx, amount: parts.reduce((total, part) => total + Math.round(Number(part.net) * 10_000), 0) / 10_000 }] : [];
  }) : [];

  function renderBranch(row: typeof tree[number]) {
    const key = pathKey(row.path);
    const children = childrenByParent.get(key) ?? [];
    const open = expanded.has(key);
    const name = row.path.at(-1);
    const isSelected = selected != null && pathKey(selected) === key;
    return <li key={key} className="min-w-0">
      <div className="flex items-center gap-1 border-t py-1">
        {children.length ? <Button type="button" size="icon" variant="ghost" className="size-8 shrink-0" aria-label={`${open ? "Collapse" : "Expand"} ${name}`} aria-expanded={open} onClick={() => setExpanded((previous) => {
          const next = new Set(previous);
          if (open) next.delete(key);
          else next.add(key);
          return next;
        })}>{open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}</Button> : <span className="w-8 shrink-0" />}
        <button type="button" aria-expanded={isSelected} className={`grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] items-center gap-3 rounded-lg px-2 py-2 text-left text-sm hover:bg-muted ${isSelected ? "bg-secondary" : ""}`} onClick={() => setSelected(isSelected ? null : row.path)}>
          <span className="min-w-0 break-words font-medium">{name}<span className="block text-xs font-normal text-muted-foreground">{row.transaction_count} transactions</span></span>
          <span className="text-right"><Money value={row.net} className="font-semibold" />{row.share_of_net_percent != null && <span className="block text-xs text-muted-foreground">{Number(row.share_of_net_percent).toLocaleString(undefined, { maximumFractionDigits: 1 })}%</span>}</span>
        </button>
      </div>
      {isSelected && <div className="mb-2 rounded-xl border bg-slate-50 p-3" aria-label="Transactions in selected category">
        {children.length > 0 && <p className="text-xs text-muted-foreground">Direct spending here <Money value={row.direct_net} /></p>}
        <TransactionRows rows={rows} />
        <SectionTotal label={`Total ${name}`} value={row.net} />
      </div>}
      {open && <ul className="ml-3 border-l pl-1 sm:ml-5 sm:pl-2">{children.map(renderBranch)}</ul>}
    </li>;
  }

  return <Card className="min-w-0 p-5">
    <h2 className="section-title">Where the money went</h2>
    <p className="mt-1 text-sm leading-6 text-muted-foreground">Expand subcategories or select a row to see its transactions. Percentages use net spending.</p>
    {report.categorized_gross_percent != null && <div className="mb-3 mt-2 flex flex-wrap items-center gap-2">
      <Badge tone={Number(report.uncategorized_gross) > 0 ? "warning" : "positive"}><Money value={report.uncategorized_gross} />&nbsp;uncategorized</Badge>
      <span className="text-xs text-muted-foreground">{Number(report.categorized_gross_percent).toFixed(1)}% of gross spending categorized</span>
    </div>}
    {roots.length ? <ul className="mt-3">{roots.map(renderBranch)}</ul> : <p className="mt-4 text-sm text-muted-foreground">No recorded spending this month.</p>}
  </Card>;
}

function TransactionRows({ rows }: { rows: Array<{ tx: ReportTransaction; amount: string | number; detail?: string }> }) {
  return rows.length ? <ul className="mt-2 max-h-80 divide-y overflow-y-auto">
    {[...rows].sort((a, b) => b.tx.date.localeCompare(a.tx.date)).map(({ tx, amount, detail }) => <li key={tx.id}>
      <Link to={`/transactions?transaction_id=${encodeURIComponent(tx.id)}`} className="flex items-start justify-between gap-3 rounded-lg px-2 py-2.5 text-sm hover:bg-white hover:text-primary">
        <span className="min-w-0 break-words">{tx.description}<span className="block text-xs text-muted-foreground">{tx.date}{detail && ` · ${detail}`}</span></span>
        <span className="flex shrink-0 items-center gap-1"><Money value={amount} /><ArrowUpRight className="size-3" aria-hidden="true" /></span>
      </Link>
    </li>)}
  </ul> : <p className="mt-2 text-sm text-muted-foreground">No matching recorded transactions.</p>;
}

export function ForecastSettingsPage() {
  const settings = useQuery({ queryKey: ["monthly-plan", "forecast-settings"], queryFn: () => api.forecastSettings() });
  return <div className="page-grid">
    <PageHeader title="Forecast settings" description="Set the defaults used in every month." />
    {settings.isPending && <LoadingBlock label="Loading forecast settings" />}
    {settings.isError && <ErrorNotice error={settings.error} />}
    {settings.data && <PlanSettings month={settings.data.month} report={settings.data} global />}
  </div>;
}

function planDraft({ assumptions }: MonthlyFinancePlan, global: boolean): MonthlyPlanInput {
  return {
    income_override: assumptions.income_override,
    living_override: assumptions.living_override,
    planned_one_off: assumptions.planned_one_off,
    coverage_confirmed: assumptions.coverage_confirmed,
    living_category_ids: assumptions.living_category_ids,
    income_lookback_months: global ? assumptions.income_lookback_months ?? 3 : assumptions.month_income_lookback_months,
    spending_lookback_months: global ? assumptions.spending_lookback_months ?? 3 : assumptions.month_spending_lookback_months,
    inherit_income_override: !global && (assumptions.inherit_income_override ?? assumptions.income_override == null),
    inherit_living_override: !global && (assumptions.inherit_living_override ?? assumptions.living_override == null),
    inherit_living_categories: !global && (assumptions.inherit_living_categories ?? assumptions.living_category_ids === undefined),
  };
}

function PlanSettings({ month, report, global = false }: { month: string; report: MonthlyFinancePlan; global?: boolean }) {
  const client = useQueryClient();
  const { assumptions } = report;
  const defaults = assumptions.forecast_defaults;
  const [draft, setDraft] = useState(() => planDraft(report, global));
  const scope = global ? "forecast-settings" : month;
  const spendingWindow = draft.spending_lookback_months ?? defaults?.spending_lookback_months ?? 3;
  const incomeWindow = draft.income_lookback_months ?? defaults?.income_lookback_months ?? 3;
  const previewLookback = (
    spendingWindow !== (assumptions.spending_lookback_months ?? 3) || incomeWindow !== (assumptions.income_lookback_months ?? 3)
  ) && [spendingWindow, incomeWindow].every((value) => Number.isInteger(value) && value >= 1 && value <= 12);
  const historyPreview = useQuery({
    queryKey: ["monthly-plan", scope, "history", spendingWindow, incomeWindow],
    queryFn: () => global ? api.forecastSettings(spendingWindow, incomeWindow) : api.monthPlan(month, spendingWindow, incomeWindow),
    enabled: previewLookback,
  });
  const historyReport = previewLookback ? historyPreview.data : report;
  const history = historyReport?.assumptions;
  const selectedIds = draft.inherit_living_categories ? defaults?.living_category_ids : draft.living_category_ids;
  const selected = selectedIds === null ? null : new Set(selectedIds ?? []);
  const baselineMonths = history?.baseline_months.length ?? 0;
  const allocations = history?.living_baseline_allocations;
  const categoryTotals = new Map<string, number>();
  const selectedTotal = allocations?.reduce((total, allocation) => {
    const net = Number(allocation.net);
    for (const id of allocation.category_ids) {
      categoryTotals.set(id, (categoryTotals.get(id) ?? 0) + net);
    }
    return selected === null || allocation.category_ids.some((id) => selected.has(id)) ? total + net : total;
  }, 0);
  const enoughHistory = (history?.living_support_months ?? 2) >= 2;
  const historicalEstimate = selected?.size === 0 ? "0"
    : baselineMonths && enoughHistory && selectedTotal != null ? (selectedTotal / baselineMonths).toFixed(4) : null;
  const manualLiving = draft.inherit_living_override ? defaults?.living_override : draft.living_override;
  const previewInput = {
    month, defaults: global, window: spendingWindow, override: manualLiving ?? null,
    category_ids: selectedIds === null ? null : [...(selectedIds ?? [])].sort(),
  };
  const validPreview = Number.isInteger(spendingWindow) && spendingWindow >= 1 && spendingWindow <= 12 &&
    manualLiving !== "" && (manualLiving == null || Number(manualLiving) >= 0);
  const livingQuery = useQuery({
    queryKey: ["monthly-plan", scope, "living-preview", previewInput],
    queryFn: ({signal}) => api.livingPreview(previewInput, signal),
    enabled: validPreview, retry: false,
  });
  const preview = livingQuery.data;
  const comparison = preview?.comparison;
  const suggested = comparison?.scores.find(x => x.window === comparison.recommended);
  const currentScore = comparison?.scores.find(x => x.window === spendingWindow);
  const usesDefaults = draft.inherit_income_override && draft.inherit_living_override &&
    draft.inherit_living_categories && draft.income_lookback_months == null && draft.spending_lookback_months == null;
  const save = useMutation({
    mutationFn: () => global
      ? api.saveForecastSettings({
        income_override: draft.income_override, living_override: draft.living_override,
        income_lookback_months: draft.income_lookback_months ?? 3,
        spending_lookback_months: draft.spending_lookback_months ?? 3,
        living_category_ids: draft.living_category_ids === null ? null : draft.living_category_ids ?? [],
      })
      : api.saveMonthPlan(month, {
        ...draft,
        income_lookback_months: draft.income_lookback_months ?? null,
        spending_lookback_months: draft.spending_lookback_months ?? null,
        living_category_ids: draft.inherit_living_categories ? undefined : draft.living_category_ids,
      }),
    onSuccess: (data) => {
      client.setQueryData(["monthly-plan", scope], data);
      setDraft(planDraft(data, global));
      void client.invalidateQueries({
        queryKey: ["monthly-plan"],
        predicate: (query) => query.queryKey[1] !== scope || query.queryKey.length > 2,
      });
    },
  });
  function update(patch: Partial<MonthlyPlanInput>) {
    if (save.isSuccess || save.isError) save.reset();
    setDraft((current) => ({ ...current, ...patch }));
  }
  return <Card className="p-5 sm:p-6">
    <form onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
      <fieldset disabled={save.isPending} className="grid gap-5">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="section-title">{global ? "Default monthly estimates" : "Settings for this month"}</h2>
          {!global && <Link className="text-sm font-semibold text-primary hover:underline" to="/forecast-settings">Edit forecast defaults</Link>}
        </div>
        <p className="mt-1 text-sm leading-6 text-muted-foreground">{global
          ? "Monthly overrides take precedence. Manual amounts cover the whole month."
          : "Use the forecast defaults or override any setting for this month only."}</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {([["income_override", "Income", "inherit_income_override"], ["living_override", "Living expenses", "inherit_living_override"]] as const).map(([key, label, inherit]) => {
          const mode = draft[inherit] ? "default" : draft[key] === null ? "history" : "manual";
          return <div key={key} className="grid content-start gap-1.5">
            <label className="text-sm font-medium">{label} estimate
              <Select value={mode} onChange={(event) => {
                const mode = event.target.value;
                update({ [inherit]: mode === "default", [key]: mode === "manual" ? draft[key] ?? "" : null });
              }}>
                {!global && <option value="default">Use default</option>}
                <option value="history">Historical average</option><option value="manual">Manual amount</option>
              </Select>
            </label>
            {mode === "manual" && <Input required aria-label={label + " (€)"} type="number" min="0" step="0.0001"
              value={draft[key] ?? ""} onChange={(event) => update({ [key]: event.target.value })} />}
            {mode === "default" && defaults?.[key] != null && <span className="text-xs text-muted-foreground">
              <Money value={defaults[key]} />
            </span>}
            {key === "income_override" && (mode === "history" || (mode === "default" && defaults?.[key] == null)) && <span className="text-xs text-muted-foreground">
              {previewLookback && historyPreview.isPending ? "Updating estimate…" : <Amount value={history?.income_historical_average} />}
            </span>}
          </div>;
        })}
      </div>
      <fieldset className="grid gap-3 border-t pt-4">
        <legend className="text-sm font-semibold">Historical averages</legend>
        <p className="text-sm text-muted-foreground">Choose how many recent closed months to look at. The report lists the months with usable data.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          {([["income_lookback_months", "Income lookback (months)", true], ["spending_lookback_months", "Living expense lookback (months)", false]] as const).map(([key, label, income]) =>
            <label key={key} className="grid gap-1.5 text-sm font-medium">
              {label}
              <Input required={global} type="number" min="1" max="12" step="1" placeholder={global ? undefined : `Default: ${defaults?.[key] ?? 3}`}
                value={draft[key] ?? ""} onChange={(event) => update({ [key]: event.target.value ? Number(event.target.value) : null })} />
              <span className="text-xs font-normal text-muted-foreground">
                {historyReport ? <Baseline report={historyReport} income={income} />
                  : historyPreview.isError ? "Couldn’t load the historical average." : "Updating historical average…"}
              </span>
            </label>
          )}
        </div>
        {!global && <p className="text-xs text-muted-foreground">Leave a lookback blank to use the default.</p>}
      </fieldset>
      <fieldset className="grid gap-3 border-t pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="living-scope" className="text-sm font-semibold">Categories that count as living expenses</label>
          <Select id="living-scope" className="w-auto" value={draft.inherit_living_categories ? "inherit" : draft.living_category_ids === null ? "all" : "custom"} onChange={(event) => {
            const mode = event.target.value;
            update({
              inherit_living_categories: mode === "inherit",
              living_category_ids: mode === "all" ? null : (draft.inherit_living_categories ? selectedIds : draft.living_category_ids) ?? [],
            });
          }}>
            {!global && <option value="inherit">Use default categories</option>}
            <option value="all">All regular variable categories</option><option value="custom">Choose categories</option>
          </Select>
        </div>
        <p className="text-sm text-muted-foreground">Regular categories qualify after two covered months. A new pattern can qualify sooner with spending on three different days across two consecutive months. Amazon purchases, one-offs and linked commitments are excluded.</p>
        <div className="sticky top-16 z-10 rounded-lg border bg-white px-3 py-2 shadow-sm lg:top-0">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <span className="text-sm font-medium">Estimated living expenses per month</span>
            <output aria-label="Estimated living expenses per month" className="font-semibold tabular-nums">
              {previewLookback && historyPreview.isPending ? "Updating…" : <Amount value={historicalEstimate} />}
            </output>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">Historical average for the selected categories · {baselineMonths} covered months</p>
          <div className="mt-2 border-t pt-2 text-sm" aria-live="polite">
            {!validPreview ? "Enter a valid amount and lookback." : livingQuery.isError ? "Could not load the month preview."
              : !preview ? "Updating month preview…" : <>
                <div className="flex flex-wrap justify-between gap-2 font-semibold text-primary">
                  <span>{preview.closed ? "Recorded" : "Projected"} · {month}</span>
                  <Amount value={preview.total} />
                </div>
                {!preview.closed && <div className="mt-1 flex flex-wrap justify-between gap-2 text-xs">
                  <span>Booked <Amount value={preview.booked} /></span>
                  <span>Still expected <Amount value={preview.remaining} /></span>
                </div>}
                {preview.following && <div className="mt-2 flex flex-wrap justify-between gap-2 rounded-lg bg-teal-50 px-2 py-1.5 font-semibold text-teal-900">
                  <span>Next month at these defaults · {preview.following.month}</span>
                  <Amount value={preview.following.total} />
                </div>}
                {preview.detail?.stale && <p className="mt-1 text-xs text-amber-800">Latest booking {preview.detail.latest_booking}. Unobserved days are estimated.</p>}
              </>}
          </div>
          {history && !enoughHistory && selected?.size !== 0 && <p className="mt-1 text-xs text-muted-foreground">
            At least two covered months are needed to estimate regular spending.
          </p>}
          {manualLiving && <p className="mt-1 text-xs text-muted-foreground">
            Your forecast uses the manual amount of <Money value={manualLiving} />.
          </p>}
        </div>
        {preview && !preview.closed && manualLiving == null && comparison && currentScore && (
          <div className="rounded-xl border bg-slate-50 p-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong>Monthly accuracy · {comparison.months.length} past months</strong>
              {suggested && <Button type="button" size="sm" variant="outline" onClick={() => update({spending_lookback_months: suggested.window})}>
                Try {suggested.window} {suggested.window === 1 ? "month" : "months"}
              </Button>}
            </div>
            <p className="mt-1">Average error with your lookback <strong><Money value={currentScore.mae} /></strong>
              {suggested && <> · With {suggested.window} {suggested.window === 1 ? "month" : "months"} <strong className="text-primary"><Money value={suggested.mae} /></strong></>}.
            </p>
            <details className="mt-2 text-xs text-muted-foreground">
              <summary className="cursor-pointer font-semibold text-primary">Compare lookback periods</summary>
              <p className="my-2">Start-of-month averages compared with actual spending in the selected categories. Each estimate uses only earlier covered months, up to its lookback. Smaller errors are better. Changes apply after saving.</p>
              {comparison.scores.map(s => <div key={s.window} className="flex justify-between border-t py-1">
                <span>{s.window} {s.window === 1 ? "month" : "months"}{s.window === spendingWindow && " · selected"}</span><Money value={s.mae} />
              </div>)}
              {!!comparison.impact?.length && <>
                <h4 className="mt-4 font-semibold text-foreground">Which categories help?</h4>
                <p className="my-2">Change in average monthly error if we skip one forecast but keep its actual costs. Small differences may be chance.</p>
                {comparison.impact.map(row => <div key={row.path.join("/")} className="flex justify-between gap-2 border-t py-1.5">
                  <span>{row.path.join(" › ")}</span>
                  <span className="shrink-0 font-medium">{Number(row.delta) === 0 ? "No change" : <>
                    <Money value={Math.abs(Number(row.delta))} /> {Number(row.delta) > 0 ? "more error" : "less error"}
                  </>}</span>
                </div>)}
              </>}
            </details>
          </div>
        )}
        {!draft.inherit_living_categories && draft.living_category_ids !== null && <LivingCategories
          selected={draft.living_category_ids ?? []}
          categoryTotals={categoryTotals}
          baselineMonths={baselineMonths}
          onChange={(ids) => update({ living_category_ids: ids })}
        />}
      </fieldset>
      {!global && <label className="grid gap-1.5 border-t pt-4 text-sm font-medium sm:max-w-xs">
        Unpaid one-offs (€)
        <Input type="number" min="0" step="0.0001" value={draft.planned_one_off} onChange={(event) => update({ planned_one_off: event.target.value || "0" })} />
      </label>}
      {!global && report.forecast.closed_month && <label className="flex items-start gap-2 text-sm">
        <input className="mt-1" type="checkbox" checked={draft.coverage_confirmed} onChange={(event) => update({ coverage_confirmed: event.target.checked })} />
        <span>My imported records cover this whole month<span className="block text-xs text-muted-foreground">Include this month when calculating future averages.</span></span>
      </label>}
      <div className="flex flex-wrap items-center gap-3">
        <Button>{global ? "Save forecast defaults" : "Save plan settings"}</Button>
        {!global && <Button type="button" variant="outline" disabled={usesDefaults} onClick={() => update({
          inherit_income_override: true,
          inherit_living_override: true,
          inherit_living_categories: true,
          income_override: null,
          living_override: null,
          living_category_ids: undefined,
          income_lookback_months: null,
          spending_lookback_months: null,
        })}>Reset to forecast defaults</Button>}
        {save.isSuccess && <span role="status" className="text-sm text-primary">Settings saved</span>}
      </div>
      {save.isError && <ErrorNotice error={save.error} title="Couldn’t save forecast settings" />}
      </fieldset>
    </form>
  </Card>;
}

function LivingCategories({ selected, categoryTotals, baselineMonths, onChange }: {
  selected: string[];
  categoryTotals: Map<string, number>;
  baselineMonths: number;
  onChange: (ids: string[]) => void;
}) {
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  if (categories.isLoading) return <LoadingBlock label="Loading categories" />;
  if (categories.isError) return <ErrorNotice error={categories.error} />;
  const all = categories.data ?? [];
  const expenseRoot = all.find((item) => !item.parent_id && item.name === "Expenses");
  const childrenByParent = new Map<string, Category[]>();
  for (const item of all) {
    if (!item.parent_id || item.is_income) continue;
    const siblings = childrenByParent.get(item.parent_id) ?? [];
    siblings.push(item);
    childrenByParent.set(item.parent_id, siblings);
  }
  const roots = expenseRoot ? childrenByParent.get(expenseRoot.id) ?? [] : [];
  if (!roots.length) return <p className="text-sm text-muted-foreground">No expense categories are available.</p>;
  function toggleBranch(id: string, checked: boolean) {
    const pending = [id];
    const branchIds = new Set<string>();
    while (pending.length) {
      const current = pending.pop()!;
      branchIds.add(current);
      for (const child of childrenByParent.get(current) ?? []) {
        if (!branchIds.has(child.id)) pending.push(child.id);
      }
    }
    const remaining = selected.filter((item) => !branchIds.has(item));
    onChange(checked ? [...remaining, id] : remaining);
  }

  function branch(item: Category, inherited = false) {
    const checked = selected.includes(item.id);
    const children = childrenByParent.get(item.id) ?? [];
    const net = categoryTotals.get(item.id);
    return <li key={item.id} className="rounded-lg border px-3 py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <label className="flex items-start gap-2 text-sm">
          <input className="mt-1" type="checkbox" checked={checked || inherited} disabled={inherited}
            onChange={(event) => toggleBranch(item.id, event.target.checked)} />
          {item.name}
        </label>
        {baselineMonths > 0 && <span className="text-xs text-muted-foreground">
          {net === undefined ? "No spending in lookback" : <Money value={net / baselineMonths} />}
        </span>}
      </div>
      {!!children.length && <details className="ml-5 mt-1">
        <summary className="cursor-pointer text-xs text-primary">Subcategories</summary>
        <ul className="mt-2 grid gap-1">{children.map((child) => branch(child, inherited || checked))}</ul>
      </details>}
    </li>;
  }
  return <>
    <p className="text-xs text-muted-foreground">Toggling a category selects or clears its whole branch. To include only certain subcategories, clear the parent and select those subcategories. Amounts show the historical monthly average for each branch.</p>
    <ul className="grid items-start gap-2 sm:grid-cols-2">{roots.map((root) => branch(root))}</ul>
  </>;
}

function ExportReport({ month }: { month: string }) {
  const [through, setThrough] = useState(month);
  const [includeDetails, setIncludeDetails] = useState(false);
  const download = useMutation({
    mutationFn: async () => saveReport(await api.reportData(month, through, includeDetails)),
  });
  const maxMonth = monthAtOffset(month, 23);
  const valid = through >= month && through <= maxMonth;
  return <Card className="p-5 sm:p-6">
    <h2 className="section-title">Download monthly report</h2>
    <p className="mt-1 max-w-prose text-sm leading-6 text-muted-foreground">The JSON includes recorded totals, forecasts, spending by category and confirmed schedules. Shared exports use generic names for subcategories and commitments.</p>
    <div className="mt-4 flex flex-wrap gap-3">
      <label className="text-sm font-medium">From<Input type="month" readOnly value={month} /></label>
      <label className="text-sm font-medium">Through<Input type="month" min={month} max={maxMonth} value={through} onChange={(event) => setThrough(event.target.value)} /></label>
    </div>
    <label className="my-4 flex items-start gap-2 text-sm">
      <input className="mt-1" type="checkbox" checked={includeDetails} onChange={(event) => setIncludeDetails(event.target.checked)} />
      <span>Include private details<span className="block text-xs text-muted-foreground">Adds transaction descriptions, IDs and original category and commitment names.</span></span>
    </label>
    {valid && window.__TAURI__ ? <>
      <Button disabled={download.isPending} onClick={() => download.mutate()}><ArrowDownToLine className="size-4" />Save JSON</Button>
      <span role="status">{download.isError ? "Unable to save report." : download.data}</span>
    </> : valid ? <a className="inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-primary-foreground hover:bg-primary/90" href={api.exportMonthPlan(month, through, includeDetails)}><ArrowDownToLine className="size-4" />Download JSON</a>
      : <p role="status" className="text-sm text-muted-foreground">Choose a range from one to 24 months.</p>}
  </Card>;
}
function Commitments({ initialSelection, clearInitialSelection }: { initialSelection: string; clearInitialSelection: () => void }) {
  const client = useQueryClient();
  const payments = useQuery({ queryKey: ["recurring-payments"], queryFn: api.subscriptions });
  const [selected, setSelected] = useState(initialSelection);
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState("");
  const [schedule, setSchedule] = useState("calendar_monthly");
  const [cadence, setCadence] = useState("28");
  const create = useMutation({
    mutationFn: () => api.createSubscription({
      display_name: name.trim(), expected_amount: amount, currency: "EUR",
      next_expected_date: date, cadence_days: schedule === "days" ? Number(cadence) : 30,
      active: true, confirmed: true, metadata: { schedule },
    }),
    onSuccess: (created) => {
      setSelected(created.id);
      setName(""); setAmount(""); setDate("");
      void client.invalidateQueries({ queryKey: ["recurring-payments"] });
      void client.invalidateQueries({ queryKey: ["monthly-plan"] });
    },
  });
  const confirmed = payments.data?.filter((item) => item.confirmed && !item.id.startsWith("candidate:")) ?? [];
  const payment = confirmed.find((item) => item.id === selected);
  function closeEditor() {
    setSelected("");
    clearInitialSelection();
  }
  return <>
  <Card className="min-w-0 p-5">
    <h2 className="section-title">Confirmed commitments</h2>
    <Link className="mt-2 inline-flex items-center gap-1 text-sm font-semibold text-primary" to="/subscriptions">Review detected payments <ArrowUpRight className="size-3" /></Link>
    {payments.isLoading && <LoadingBlock label="Loading commitments" />}
    {payments.isError && <ErrorNotice error={payments.error} />}
    {!payments.isLoading && !payments.isError && !confirmed.length && <p className="mt-3 text-sm text-muted-foreground">No confirmed payments yet.</p>}
    <ul className="mt-3 divide-y">
      {confirmed.map((item) => <li key={item.id} className="py-1">
        <button type="button" aria-haspopup="dialog" onClick={() => setSelected(item.id)} className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-start gap-2 rounded-lg px-2 py-2.5 text-left text-sm hover:bg-muted">
          <span className="min-w-0 break-words font-medium">{item.display_name}
            <CashbackLabel item={item}/>
            <span className="block text-xs font-normal text-muted-foreground">
              {item.active === false ? "Paused" : item.metadata?.schedule === "calendar_monthly" ? "Monthly" : `Every ${item.cadence_days ?? 30} days`}
              {item.next_expected_date && item.active !== false ? ` · Schedule starts ${item.next_expected_date}` : ""}
            </span>
          </span>
          <Money value={item.expected_amount ?? item.amount} currency={item.currency} className="font-semibold" />
        </button>
      </li>)}
    </ul>
    <details className="mt-4 border-t pt-3">
      <summary className="cursor-pointer text-sm font-semibold">Add a commitment manually</summary>
      <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={(event) => { event.preventDefault(); create.mutate(); }}>
        <label className="text-sm">Name<Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="text-sm">Amount (€)<Input required type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <label className="text-sm">Next due<Input required type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
        <label className="text-sm">Repeats<Select value={schedule} onChange={(e) => setSchedule(e.target.value)}>
          <option value="calendar_monthly">Every calendar month</option><option value="days">After a fixed number of days</option>
        </Select></label>
        {schedule === "days" && <label className="text-sm">Days between payments<Input required type="number" min="1" max="730" value={cadence} onChange={(e) => setCadence(e.target.value)} /></label>}
        {schedule === "days" && Number(cadence) === 30 && <p className="text-sm text-amber-800">A 30-day interval can charge twice in one month. Choose Every calendar month for one payment per month.</p>}
        <Button disabled={!name.trim() || create.isPending}>Add commitment</Button>
        {create.isError && <ErrorNotice error={create.error} />}
      </form>
    </details>
  </Card>
  {payment && <CommitmentDialog title="Edit commitment" onClose={closeEditor}>
    <Schedule key={payment.id} payment={payment} onSaved={closeEditor} />
  </CommitmentDialog>}
  </>;
}

function Schedule({ payment, onSaved }: { payment: RecurringPayment; onSaved: () => void }) {
  const client = useQueryClient();
  const metadata = payment.metadata ?? {};
  const [name, setName] = useState(payment.display_name ?? payment.merchant_name ?? "");
  const [schedule, setSchedule] = useState(String(metadata.schedule ?? "days"));
  const [endMode, setEndMode] = useState<string>(payment.end_mode === "date" || payment.end_mode === "installments" ? payment.end_mode : "open");
  const [endDate, setEndDate] = useState(payment.end_date ?? "");
  const [remaining, setRemaining] = useState(String(payment.remaining_installments ?? ""));
  const [anchor, setAnchor] = useState(String(metadata.anchor_day ?? ""));
  const [nextDue, setNextDue] = useState(payment.next_expected_date ?? "");
  const [amount, setAmount] = useState(String(payment.expected_amount ?? payment.amount ?? ""));
  const [interval, setInterval] = useState(String(payment.cadence_days ?? 30));
  const [enabled, setEnabled] = useState(payment.active !== false);
  const [automaticMatching, setAutomaticMatching] = useState(metadata.automatic_matching !== false);
  const rule = metadata.cashback as CashbackRule | undefined;
  const suggestion = payment.cashback_suggestion;
  const [cashback, setCashback] = useState(!!rule);
  const [percent, setPercent] = useState(String(rule?.percent ?? ""));
  const [delay, setDelay] = useState(String(rule?.delay_days ?? 0));
  const [bonusStart,setBonusStart] = useState(rule?.start_date ?? "");
  const [bonusEnd,setBonusEnd] = useState(rule?.end_date ?? "");
  const [kind, setKind] = useState(String(metadata.kind ?? "recurring"));
  const [categoryId, setCategoryId] = useState(String(metadata.category_id ?? ""));
  const [links, setLinks] = useState<Record<string, string>>((metadata.matched_transactions ?? {}) as Record<string, string>);
  const [matchDate, setMatchDate] = useState("");
  const [matchId, setMatchId] = useState("");
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const matches = useQuery({
    queryKey: ["commitment-match", matchDate],
    enabled: !!matchDate,
    queryFn: () => {
      const [year, month] = matchDate.split("-").map(Number);
      const boundary = (day: number) => new Date(Date.UTC(year, month - 1, day)).toISOString().slice(0, 10);
      const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
      return api.transactions({ date_from: boundary(-2), date_to: boundary(last + 3), page_size: 200 });
    },
  });
  const save = useMutation({
    mutationFn: () => api.saveCommitmentSchedule(payment.id, {
      display_name: name.trim(),
      schedule, end_mode: endMode, end_date: endMode === "date" ? endDate || null : null,
      remaining_installments: endMode === "installments" && remaining !== "" ? Number(remaining) : null,
      anchor_day: anchor ? Number(anchor) : null,
      kind, category_id: categoryId || null, matched_transactions: links,
      automatic_matching: automaticMatching,
      cashback: cashback ? { percent, delay_days:Number(delay), start_date:bonusStart||null, end_date:bonusEnd||null } : null,
      next_expected_date: nextDue || null, expected_amount: amount, cadence_days: Number(interval), active: enabled,
    }),
    onSuccess: (updated) => {
      void client.invalidateQueries({queryKey:["insights"]});
      void client.invalidateQueries({queryKey:["what-if"]});
      client.setQueryData<RecurringPayment[]>(["recurring-payments"], (rows) => rows?.map((row) => row.id === updated.id ? updated : row));
      void client.invalidateQueries({ queryKey: ["monthly-plan"] });
      void client.invalidateQueries({ queryKey: ["recurring-payments"] });
      onSaved();
    },
  });
  return <form className="grid gap-3 sm:grid-cols-2" onSubmit={(event) => { event.preventDefault(); if (name.trim()) save.mutate(); }}>
    <label className="text-sm sm:col-span-2">Name<Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} /></label>
    <label className="text-sm">Type<Select alphabetical value={kind} onChange={(e) => setKind(e.target.value)}>
      <option value="recurring">Other recurring cost</option><option value="fixed_cost">Rent / fixed cost</option><option value="subscription">Subscription</option><option value="installment">Installment</option>
    </Select></label>
    <label className="text-sm">Category<Select alphabetical value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
      <option value="">Unspecified</option>{categories.data?.filter((c) => !c.is_income).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </Select></label>
    <label className="text-sm">Amount per payment ({payment.currency})<Input required type="number" min="0.0001" step="0.0001" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
    <label className="text-sm">Next due<Input type="date" value={nextDue} onChange={(e) => setNextDue(e.target.value)} /></label>
    {payment.currency==="EUR" && <div className="rounded-xl border bg-slate-50 p-3 text-sm sm:col-span-2">
      {suggestion && !cashback && <div className="mb-3">
        <p>Possible cashback after {suggestion.count} payments of <Money value={suggestion.gross}/>. Check that the credits belong to this payment.</p>
        <Button type="button" className="mt-2" size="sm" variant="outline" onClick={()=>{
          setCashback(true); setPercent(suggestion.percent); setDelay(String(suggestion.delay_days));
          setAmount(suggestion.gross); setBonusStart(suggestion.start_date);
        }}>Use {Number(suggestion.percent)}% after {suggestion.delay_days} days</Button>
      </div>}
      <label className="flex items-center gap-2 font-semibold"><input type="checkbox" checked={cashback} onChange={e=>setCashback(e.target.checked)}/>Expect cashback</label>
      {cashback && <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <label>Cashback (%)<Input type="number" min="0.01" max="100" step="0.01" required value={percent} onChange={e=>setPercent(e.target.value)}/></label>
        <label>Days after payment<Input type="number" min="0" max="365" required value={delay} onChange={e=>setDelay(e.target.value)}/></label>
        <label>First eligible payment<Input type="date" value={bonusStart} onChange={e=>setBonusStart(e.target.value)}/></label>
        <label>Last payment (blank = unlimited)<Input type="date" min={bonusStart} value={bonusEnd} onChange={e=>setBonusEnd(e.target.value)}/></label>
        <p className="sm:col-span-2">Enter the full charge above. Net per eligible payment <strong><Money value={netAfterCashback(Number(amount),Number(percent))}/></strong></p>
      </div>}
    </div>}
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />Active</label>
    <label className="text-sm">Schedule<Select value={schedule} onChange={(e) => setSchedule(e.target.value)}>
      <option value="days">Fixed day interval</option><option value="calendar_monthly">Calendar monthly</option>
    </Select></label>
    {schedule === "days" && <label className="text-sm">Days between payments<Input type="number" min="1" max="730" required value={interval} onChange={(e) => setInterval(e.target.value)} /></label>}
    {schedule === "days" && Number(interval) === 30 && <p className="text-sm text-amber-800">A 30-day interval can charge twice in one month. Choose Calendar monthly for one payment per month.</p>}
    {schedule === "calendar_monthly" && <label className="text-sm">Day of month<Input type="number" min="1" max="31" value={anchor} onChange={(e) => setAnchor(e.target.value)} /></label>}
    <label className="text-sm">End<Select value={endMode} onChange={(e) => setEndMode(e.target.value)}>
      <option value="open">Unlimited</option><option value="date">On a date</option><option value="installments">After remaining installments</option>
    </Select></label>
    {endMode === "date" && <label className="text-sm">Last date<Input type="date" required value={endDate} onChange={(e) => setEndDate(e.target.value)} /></label>}
    {endMode === "installments" && <label className="text-sm">Remaining installments from next due date<Input type="number" min="0" required value={remaining} onChange={(e) => setRemaining(e.target.value)} /></label>}
    <details className="sm:col-span-2">
      <summary className="cursor-pointer text-sm font-semibold">Match booked payments</summary>
      <label className="mt-3 flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={automaticMatching} onChange={(event) => setAutomaticMatching(event.target.checked)} />
          <span>Automatically match unique payments within three days using the merchant, payment history, description or installment category. Turn off to use only saved links.</span>
      </label>
      <div className="mt-2 grid gap-2 sm:grid-cols-3">
        <Input type="date" aria-label="Scheduled due date" value={matchDate} onChange={(e) => { setMatchDate(e.target.value); setMatchId(""); }} />
        <Select aria-label="Booked expense" value={matchId} onChange={(e) => setMatchId(e.target.value)}>
          <option value="">Choose a booked expense</option>
          {matches.data?.items.filter((tx) => tx.is_finalized && tx.currency === payment.currency && ["expense", "fee"].includes(tx.transaction_type) && Number(tx.amount) < 0).map((tx) => <option key={tx.id} value={tx.id}>{tx.posting_date} · {tx.merchant_name || tx.description} · {tx.amount}</option>)}
        </Select>
        <Button type="button" variant="outline" disabled={!matchDate || !matchId} onClick={() => setLinks({ ...links, [matchDate]: matchId })}>Link payment</Button>
      </div>
      {Object.entries(links).map(([due, id]) => <div key={due} className="mt-2 flex items-center justify-between text-sm">
        <Link to={`/transactions?transaction_id=${encodeURIComponent(id)}`} className="text-primary">{due} · linked expense</Link>
        <Button type="button" variant="ghost" onClick={() => setLinks(Object.fromEntries(Object.entries(links).filter(([key]) => key !== due)))}>Remove link</Button>
      </div>)}
    </details>
    <Button className="sm:col-span-2 sm:justify-self-start" disabled={!name.trim() || save.isPending}>Save commitment</Button>
    {save.isError && <div className="sm:col-span-2"><ErrorNotice error={save.error} /></div>}
  </form>;
}
