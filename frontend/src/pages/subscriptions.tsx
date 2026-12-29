import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Check, ChevronRight, CreditCard, Pause, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { ForecastCard } from "@/companion/ForecastCard";
import { monthLabel } from "@/components/month-picker";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { CashbackLabel, CashbackList } from "@/components/cashback";
import { Badge, Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import { byPaymentAmount, formatDate, titleCase } from "@/lib/utils";
import type { CommitmentEndMode, RecurringPayment } from "@/types/finance";

type Confirmation = {
  name: string;
  amount: string;
  endMode: CommitmentEndMode;
  endDate: string | null;
  remainingInstallments: number | null;
};

function recurringName(item: RecurringPayment) {
  return item.display_name || item.merchant_name || "Recurring payment";
}

function recurringAmount(item: RecurringPayment) {
  return item.expected_amount ?? item.amount ?? 0;
}

function recurringCadence(item: RecurringPayment) {
  return item.cadence || `${item.cadence_days ?? 30} days`;
}

function isActive(item: RecurringPayment) {
  if (item.confirmed !== undefined) return item.confirmed && item.active !== false;
  return ["confirmed", "active"].includes(item.status?.toLowerCase() ?? "");
}

export function SubscriptionsPage() {
  const client = useQueryClient();
  const [removing, setRemoving] = useState<RecurringPayment | null>(null);
  function refreshCommitments() {
    void client.invalidateQueries({ queryKey: ["recurring-payments"] });
    void client.invalidateQueries({ queryKey: ["monthly-plan"] });
  }
  const subscriptions = useQuery({ queryKey: ["recurring-payments", "management"], queryFn: api.subscriptionsForManagement });
  const remove = useMutation({ mutationFn: api.deleteSubscription, onSuccess: () => {
    setRemoving(null);
    refreshCommitments();
  } });
  function askToRemove(item: RecurringPayment) {
    remove.reset();
    setRemoving(item);
  }
  const update = useMutation({
    mutationFn: ({ id, values }: { id: string; values: Partial<RecurringPayment> }) =>
      api.updateSubscription(id, values),
    onSuccess: refreshCommitments,
  });
  const confirm = useMutation({
    mutationFn: ({ item, values }: { item: RecurringPayment; values: Confirmation }) => api.createSubscription({
      display_name: values.name,
      expected_amount: values.amount,
      currency: item.currency,
      cadence_days: item.cadence_days ?? 30,
      next_expected_date: item.next_expected_date,
      active: true,
      confirmed: true,
      merchant_id: item.merchant_id,
      metadata: {
        candidate_id: item.id,
        kind: item.kind,
        schedule: item.schedule,
        anchor_day: item.anchor_day,
        end_mode: values.endMode,
        end_date: values.endDate,
        remaining_installments: values.remainingInstallments,
        occurrences_paid: item.occurrences,
        matched_transactions: Object.fromEntries((item.source_transactions ?? []).map((tx) => [tx.posting_date, tx.id])),
      },
    }),
    onSuccess: refreshCommitments,
  });
  const dismiss = useMutation({
    mutationFn: (item: RecurringPayment) => api.createSubscription({
      display_name: recurringName(item), expected_amount: recurringAmount(item), currency: item.currency,
      active: false, confirmed: false, metadata: { candidate_id: item.id },
    }),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["recurring-payments"] }),
  });
  const active = subscriptions.data?.filter(isActive) ?? [];
  const paused = subscriptions.data?.filter((item) => item.confirmed && item.active === false && item.status !== "archived") ?? [];
  const archived = subscriptions.data?.filter((item) => item.status === "archived") ?? [];
  const candidates = subscriptions.data?.filter((item) => !isActive(item) && item.active !== false) ?? [];

  return (
    <div className="page-grid animate-fade-up">
      <PageHeader eyebrow="Planning baseline" title="Recurring & fixed costs" description="Subscriptions, rent, recurring charges, and installment patterns are detected separately so you can see your true monthly commitments." />
      {subscriptions.isError ? <ErrorNotice error={subscriptions.error} /> : null}
      <section className="grid gap-4 sm:grid-cols-3">
        <Card className="flex items-center p-5"><Link to="/monthly-plan" className="font-semibold text-primary hover:underline">See this month’s scheduled costs</Link></Card>
        <Card className="p-5"><p className="text-xs font-semibold text-muted-foreground">Confirmed recurring costs</p><p className="mt-2 font-display text-2xl font-extrabold text-slate-950">{active.length}</p></Card>
        <Card className="p-5"><p className="text-xs font-semibold text-muted-foreground">Needs confirmation</p><p className="mt-2 font-display text-2xl font-extrabold text-slate-950">{candidates.length}</p></Card>
      </section>

      <RecurringCostForecast />
      {subscriptions.isLoading ? <Card><LoadingBlock label="Detecting recurring payments" /></Card> : null}
      {candidates.length ? (
        <section>
          <div className="mb-3"><p className="eyebrow">Review queue</p><h2 className="section-title mt-1">Potential subscriptions, installments & fixed costs</h2></div>
          <div className="grid gap-3 lg:grid-cols-2">
            {candidates.map((item) => <SubscriptionCard key={item.id} item={item} onConfirm={(values) => confirm.mutate({ item, values })} onDismiss={() => dismiss.mutate(item)} busy={confirm.isPending || dismiss.isPending} />)}
            {dismiss.isError && <ErrorNotice error={dismiss.error} />}
          </div>
        </section>
      ) : null}
      {active.length ? (
        <section>
          <div className="mb-3"><p className="eyebrow">Confirmed</p><h2 className="section-title mt-1">Active recurring costs</h2></div>
          <Card className="divide-y overflow-hidden">
            {active.map((item) => <SubscriptionRow key={item.id} item={item}
              onPause={() => update.mutate({ id: item.id, values: { active: false, sync_version: item.sync_version } })}
              onRemove={() => askToRemove(item)} />)}
          </Card>
        </section>
      ) : !subscriptions.isLoading && !candidates.length ? <EmptyState title="No recurring payments detected" description="The detector clusters each merchant by amount, recognizes rent descriptions, and looks for monthly, quarterly, and yearly patterns." icon={<RefreshCw className="size-5" />} /> : null}
      {!!paused.length && <Card className="p-5">
        <h2 className="section-title">Paused payments</h2>
        <ul className="mt-2 divide-y">
          {paused.map((item) => <li key={item.id} className="flex items-center justify-between gap-3 py-2 text-sm">
            <span>{recurringName(item)}</span>
            <div className="flex items-center gap-2">
              <Button type="button" size="sm" variant="outline" disabled={update.isPending}
                onClick={() => update.mutate({ id: item.id, values: { active: true, sync_version: item.sync_version } })}>Resume</Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => askToRemove(item)}>Delete</Button>
            </div>
          </li>)}
        </ul>
      </Card>}
      {!!archived.length && <Card className="p-5">
        <details>
          <summary className="cursor-pointer font-semibold">Removed payments</summary>
          <ul className="mt-2 divide-y">
            {archived.map((item) => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
              <span>{recurringName(item)} · <Money value={recurringAmount(item)} currency={item.currency} /></span>
              <Button type="button" size="sm" variant="outline" disabled={update.isPending}
                onClick={() => update.mutate({ id: item.id, values: { active: true, sync_version: item.sync_version } })}>Restore</Button>
            </li>)}
          </ul>
        </details>
      </Card>}
      {removing && <CommitmentDialog title="Delete recurring payment" onClose={() => { if (!remove.isPending) setRemoving(null); }}>
        <p className="text-sm"><strong>{recurringName(removing)}</strong> · <Money value={recurringAmount(removing)} currency={removing.currency} /></p>
        <p className="mt-2 text-xs text-muted-foreground">This removes the payment from future forecasts. Bank transactions and manually linked history are kept. You can restore the schedule under Removed payments.</p>
        {remove.isError && <ErrorNotice error={remove.error} />}
        <div className="mt-4 flex justify-end gap-2">
          <Button type="button" variant="ghost" disabled={remove.isPending} onClick={() => setRemoving(null)}>Cancel</Button>
          <Button type="button" variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(removing.id)}>Delete payment</Button>
        </div>
      </CommitmentDialog>}
      {update.isError ? <ErrorNotice error={update.error} title="Couldn’t update recurring payment" /> : null}
      {confirm.isError ? <ErrorNotice error={confirm.error} title="Couldn’t confirm recurring payment" /> : null}
    </div>
  );
}

function RecurringCostForecast() {
  const [months, setMonths] = useState(6);
  const [selectedMonth, setSelectedMonth] = useState<string>();
  const forecast = useQuery({ queryKey: ["monthly-plan", "recurring-forecast", months], queryFn: () => api.recurringForecast(months) });
  const rows = forecast.data?.months ?? [];
  const currency = forecast.data?.currency ?? "EUR";
  const selected = rows.find((row) => row.month === selectedMonth) ?? rows[0];
  const due = [...(selected?.due ?? [])].sort(byPaymentAmount);
  const maximum = Math.max(1, ...rows.map((row) => Number(row.expenses ?? row.fixed)));
  return <Card className="p-5">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="section-title">Fixed and variable costs by month</h2>
        <p className="mt-1 text-sm text-muted-foreground">Full-month totals include booked spending and the forecast for the rest of the month.</p>
      </div>
      <Select className="w-auto max-w-full" aria-label="Forecast range" value={months} onChange={(event) => setMonths(Number(event.target.value))}>
        <option value={6}>6 months including this month</option>
        <option value={12}>12 months including this month</option>
      </Select>
    </div>
    {forecast.isLoading && <LoadingBlock label="Loading recurring payments" />}
    {forecast.isError && <ErrorNotice error={forecast.error} title="Couldn’t load the recurring forecast" />}
    {selected && <>
      <div className="mt-4 grid items-start gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <div className="min-w-0 sm:hidden">
          <ForecastCard months={rows} selected={selected.month} onSelect={setSelectedMonth} currency={currency} />
        </div>
        <div className="hidden min-w-0 overflow-x-auto sm:block">
          <table className="w-full min-w-[17rem] text-xs sm:text-sm" aria-label="Monthly spending forecast">
            <thead className="border-b text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="py-2 text-left">Month</th>
                <th scope="col" className="px-2 py-2 text-right"><span className="mr-1 inline-block size-2 rounded-sm bg-primary" aria-hidden="true" />Fixed</th>
                <th scope="col" className="px-2 py-2 text-right"><span className="mr-1 inline-block size-2 rounded-sm bg-sky-400" aria-hidden="true" />Variable</th>
                <th scope="col" className="px-2 py-2 text-right">Total</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((row) => (
                <tr key={row.month} className={selected.month === row.month ? "bg-secondary/60" : undefined}>
                  <th scope="row" className="p-1 text-left font-medium">
                    <button type="button" aria-pressed={selected.month === row.month} onClick={() => setSelectedMonth(row.month)}
                      className="block w-full min-w-20 rounded-lg px-2 py-1.5 text-left text-primary hover:bg-secondary focus-visible:outline focus-visible:outline-primary">
                      <span className="whitespace-nowrap">{monthLabel(row.month)}</span>
                      {Number(row.fixed) >= 0 && Number(row.variable ?? 0) >= 0 && <span className="mt-1 flex h-1.5 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
                        <span className="h-full bg-primary" style={{ width: Number(row.fixed) / maximum * 100 + "%" }} />
                        {row.variable != null && <span className="h-full bg-sky-400" style={{ width: Number(row.variable) / maximum * 100 + "%" }} />}
                      </span>}
                    </button>
                  </th>
                  {[row.fixed, row.variable, row.expenses].map((value, index) => <td key={index} className="whitespace-nowrap px-2 py-2 text-right">
                    {value == null ? <span className="text-xs text-muted-foreground">Unavailable</span> : <Money value={value} currency={currency} className={index === 2 ? "font-bold" : undefined} />}
                  </td>)}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-muted-foreground">Fixed covers confirmed recurring payments. Variable includes living expenses, other spending and planned one-offs. Select a month to see what is still due.</p>
        </div>
        <section className="rounded-xl border bg-slate-50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">{monthLabel(selected.month)} payment schedule</h3>
            <Link to={"/monthly-plan?month=" + selected.month} className="text-xs font-semibold text-primary hover:underline">Open monthly report</Link>
          </div>
          {due.length ? <ul className="mt-2 max-h-80 divide-y overflow-y-auto">
            {due.map((payment, index) => <li key={index} className="flex items-start justify-between gap-2 py-2 text-sm">
              <span className="min-w-0 break-words">{payment.name}<span className="block text-xs text-muted-foreground">{formatDate(payment.due)}{payment.overdue && " · Due date passed"}</span></span>
              <Money value={payment.amount} currency={currency} className="shrink-0 font-semibold" />
            </li>)}
          </ul> : <p className="mt-2 text-sm text-muted-foreground">No confirmed payments left on this month’s schedule.</p>}
          <div className="mt-3 flex justify-between gap-2 border-t pt-3 text-sm font-semibold"><span>Total still due</span><Money value={selected.amount} currency={currency} /></div>
          <CashbackList rows={selected.cashbacks}/>
        </section>
      </div>
      <details className="mt-5 border-t pt-4">
        <summary className="cursor-pointer text-sm font-semibold">Full cash flow forecast by month</summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[35rem] text-sm">
            <thead className="border-b text-xs text-muted-foreground">
              <tr><th scope="col" className="py-2 text-left">Month</th>
                {["Income", "Living expenses", "Net spending", "Surplus"].map((label) => <th key={label} scope="col" className="px-2 py-2 text-right">{label}</th>)}</tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((row) => <tr key={row.month}>
                <th scope="row" className="py-2 text-left font-medium">{monthLabel(row.month)}</th>
                {[row.income, row.living, row.expenses, row.surplus].map((value, index) => <td key={index} className="whitespace-nowrap px-2 py-2 text-right">
                  {value == null ? "Unavailable" : <Money value={value} currency={currency} className={index === 3 && Number(value) < 0 ? "text-red-700" : undefined} />}
                </td>)}
              </tr>)}
            </tbody>
          </table>
        </div>
      </details>
    </>}
  </Card>;
}

function SubscriptionCard({ item, onConfirm, onDismiss, busy }: { item: RecurringPayment; onConfirm: (values: Confirmation) => void; onDismiss: () => void; busy: boolean }) {
  const [name, setName] = useState(recurringName(item));
  const [amount, setAmount] = useState(String(recurringAmount(item)));
  const [endMode, setEndMode] = useState<CommitmentEndMode>("open");
  const [endDate, setEndDate] = useState("");
  const [remainingInstallments, setRemainingInstallments] = useState("");
  const [detailsOpen, setDetailsOpen] = useState(false);
  return (
    <Card className="p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-secondary text-primary"><CreditCard className="size-5" /></div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="break-words font-display text-base font-bold text-slate-900">
                <button type="button" className="text-left hover:underline" aria-haspopup="dialog" onClick={() => setDetailsOpen(true)}>{recurringName(item)}</button>
              </h3>
              {item.kind && <Badge tone="info">{titleCase(item.kind)}</Badge>}
            </div>
            <p className="mt-0.5 text-xs text-muted-foreground">{item.category_name || "Uncategorized"} · {titleCase(recurringCadence(item))}</p>
            <button type="button" className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline" aria-haspopup="dialog" onClick={() => setDetailsOpen(true)}>
              View {item.source_transactions?.length ?? 0} transactions <ChevronRight className="size-3" />
            </button>
          </div>
        </div>
        <Money value={Math.abs(Number(recurringAmount(item)))} currency={item.currency} className="shrink-0 text-sm font-bold" />
      </div>
      <div className="mt-4 flex items-center justify-between text-[11px] text-muted-foreground"><span className="flex items-center gap-1"><CalendarClock className="size-3" />{item.next_expected_date ? `Expected ${formatDate(item.next_expected_date)}` : `Last ${formatDate(item.last_payment_date)}`}</span>{item.confidence != null ? <Badge tone="info">{Math.round(item.confidence * (item.confidence <= 1 ? 100 : 1))}% match</Badge> : null}</div>
      <form className="mt-4 grid gap-3 sm:grid-cols-2" onSubmit={(event) => {
        event.preventDefault();
        onConfirm({
          name: name.trim() || recurringName(item), amount, endMode,
          endDate: endMode === "date" ? endDate : null,
          remainingInstallments: endMode === "installments" ? Number(remainingInstallments) : null,
        });
      }}>
        <label className="text-sm font-medium">Name<Input className="mt-1" value={name} onChange={(event) => setName(event.target.value)} maxLength={200} /></label>
        <label className="text-sm font-medium">Amount per payment ({item.currency})
          <Input className="mt-1" type="number" required min="0.0001" step="0.0001" value={amount} onChange={(event) => setAmount(event.target.value)} />
          {item.amount_basis === "latest_payment" && <span className="mt-1 block text-xs font-normal text-muted-foreground">Suggested from the latest payment</span>}
          {item.amount_basis === "monthly_billing_line" && <span className="mt-1 block text-xs font-normal text-muted-foreground">Monthly rate from the statement, excluding separately listed fees</span>}
        </label>
        <label className="text-sm font-medium">When does it end?
          <Select className="mt-1" value={endMode} onChange={(event) => setEndMode(event.target.value as CommitmentEndMode)}>
            <option value="open">Unlimited</option>
            <option value="date">On a date</option>
            <option value="installments">After a set number of payments</option>
          </Select>
        </label>
        {endMode === "date" && <label className="text-sm font-medium">Last date<Input className="mt-1" type="date" required value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>}
        {endMode === "installments" && <label className="text-sm font-medium">Installments remaining<Input className="mt-1" type="number" required min="0" max="1000" step="1" value={remainingInstallments} onChange={(event) => setRemainingInstallments(event.target.value)} /></label>}
        <div className="sm:col-span-2"><Button size="sm" disabled={busy}><Check className="size-3.5" />Confirm recurring cost</Button></div>
      </form>
      {detailsOpen ? <CandidateTransactionsDialog item={item} onClose={() => setDetailsOpen(false)} /> : null}
      <Button className="mt-2" variant="ghost" size="sm" disabled={busy} onClick={onDismiss}>Dismiss suggestion</Button>
    </Card>
  );
}

function CandidateTransactionsDialog({ item, onClose }: { item: RecurringPayment; onClose: () => void }) {
  const transactions = item.source_transactions ?? [];
  return <CommitmentDialog title={recurringName(item)} description={`${transactions.length} supporting transaction${transactions.length === 1 ? "" : "s"}`} onClose={onClose}>
    {transactions.length ? <ul className="divide-y">
      {transactions.map((transaction) => <li key={transaction.id} className="flex items-start justify-between gap-3 py-2.5">
        <div className="min-w-0">
          <p className="break-words text-sm font-medium">{transaction.description}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">{formatDate(transaction.posting_date)} · {transaction.account_name || "Account"}</p>
        </div>
        <Money value={transaction.amount} currency={transaction.currency} className="shrink-0 text-sm font-semibold" />
      </li>)}
    </ul> : <p className="py-2 text-sm text-muted-foreground">No supporting transactions available.</p>}
  </CommitmentDialog>;
}

function SubscriptionRow({ item, onPause, onRemove }: { item: RecurringPayment; onPause: () => void; onRemove: () => void }) {
  const endLabel = item.end_mode === "installments" && item.remaining_installments != null
    ? `${item.remaining_installments} installments remaining`
    : item.end_mode === "date" && item.end_date ? `Ends ${formatDate(item.end_date)}`
    : "Unlimited";
  return (
    <div className="grid grid-cols-[auto_1fr_auto] items-center gap-3 px-4 py-3.5 sm:px-5">
      <div className="flex size-9 items-center justify-center rounded-xl bg-secondary text-primary"><CreditCard className="size-4" /></div>
      <div className="min-w-0">
        <Link className="inline-flex items-center gap-2 text-sm font-semibold text-primary hover:underline" aria-label={`Edit ${recurringName(item)}`} to={`/monthly-plan?commitment=${encodeURIComponent(item.id)}`}>
          <span className="break-words">{recurringName(item)}</span><Pencil className="size-3 shrink-0" />
        </Link>
        <p className="mt-0.5 text-xs text-muted-foreground">{titleCase(recurringCadence(item))} · {endLabel}</p>
        <CashbackLabel item={item}/>
      </div>
      <div className="flex items-center gap-2">
        <Money value={Math.abs(Number(recurringAmount(item)))} currency={item.currency} className="text-sm font-bold" />
        <Button type="button" variant="ghost" size="icon" className="size-8" onClick={onPause} aria-label={`Pause ${recurringName(item)}`}><Pause className="size-3.5" /></Button>
        <Button type="button" variant="ghost" size="icon" className="size-8 hover:text-red-700" onClick={onRemove} aria-label={`Delete ${recurringName(item)}`}><Trash2 className="size-3.5" /></Button>
      </div>
    </div>
  );
}
