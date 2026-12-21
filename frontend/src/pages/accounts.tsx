import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, CreditCard, Landmark, WalletCards } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { Data } from "plotly.js";
import { FinancialChart } from "@/components/financial-chart";
import { currentMonth, MonthPicker, monthLabel } from "@/components/month-picker";
import { Badge, Card, EmptyState, ErrorNotice, LoadingBlock, Money, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { cn, formatDate, formatMoney, titleCase } from "@/lib/utils";
import type { Account } from "@/types/finance";

export function AccountsPage() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: api.accounts });
  const [selectedId, setSelectedId] = useState("");
  const [requestedMonth, setMonth] = useState<string>();
  const items = accounts.data ?? [];
  const selected = items.find((account) => account.id === selectedId) ?? items[0];
  const month = requestedMonth ?? selected?.last_booked_date?.slice(0, 7) ?? currentMonth();
  const details = useQuery({
    queryKey: ["accounts", selected?.id, month],
    queryFn: () => api.account(selected!.id, month),
    enabled: Boolean(selected),
  });
  const activity = details.data?.monthly_activity;
  const history = selected?.balance_history ?? [];
  const totals = new Map<string, number>();
  const owned = items.filter((account) => account.is_owned !== false);
  const missing = owned.filter((account) => account.balance == null).length;
  for (const account of owned) {
    if (account.balance != null) totals.set(account.currency, (totals.get(account.currency) ?? 0) + Number(account.balance));
  }
  return <div className="page-grid">
    <PageHeader title="Accounts" description="Check the latest reported balances, money movement and imported transactions for each account." />
    {accounts.isError && <ErrorNotice error={accounts.error} />}
    {accounts.isPending && <LoadingBlock label="Loading accounts" />}
    {accounts.isSuccess && !items.length && <EmptyState title="No accounts yet" description="Import a bank or wallet statement to see account activity." />}
    {!!items.length && <section className="grid gap-3">
      {!!owned.length && <Card className="flex flex-wrap items-baseline justify-between gap-3 p-4">
        <div>
          <h2 className="text-sm font-semibold">Total account balance</h2>
          <p className="mt-1 text-xs text-muted-foreground">
            {owned.length - missing} of {owned.length} owned accounts with a balance{totals.size > 1 ? " · totals by currency" : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-4">
          {[...totals].map(([currency, value]) => <Money key={currency} value={value} currency={currency} className="text-lg font-bold" />)}
          {!totals.size && <span className="text-sm text-muted-foreground">Unavailable</span>}
        </div>
      </Card>}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((account) => {
          const Icon = account.institution === "paypal" ? WalletCards : account.institution === "revolut" ? CreditCard : Landmark;
          return <button key={account.id} type="button" aria-pressed={account.id === selected?.id} onClick={() => setSelectedId(account.id)}
            className={cn("rounded-2xl border bg-white p-4 text-left shadow-card hover:border-primary", account.id === selected?.id && "border-primary ring-2 ring-primary/15")}>
            <span className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-2 font-semibold"><Icon className="size-4 text-primary" aria-hidden="true" />{account.name}</span>
              <Badge>{account.currency}</Badge>
            </span>
            <span className="mt-4 block text-2xl font-bold">{account.balance != null ? <Money value={account.balance} currency={account.currency} /> : "Unavailable"}</span>
            <span className="mt-1 block text-xs text-muted-foreground">{account.balance_as_of
              ? (account.balance_is_reconstructed ? "Includes bookings through " : "Balance as of ") + formatDate(account.balance_as_of)
              : "No balance date provided"}</span>
          </button>;
        })}
      </div>
    </section>}
    {selected && <>
      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><h2 className="section-title">{selected.name} activity</h2><p className="mt-1 text-xs text-muted-foreground">Booked movement including transfers · {monthLabel(month)}</p></div>
          <MonthPicker month={month} onChange={setMonth} max={currentMonth()} />
        </div>
        {details.isError && <ErrorNotice error={details.error} />}
        {details.isPending && <LoadingBlock label="Loading account activity" />}
        {activity && <>
          <dl className="mt-4 grid gap-3 sm:grid-cols-4">
            {([["Money in", activity.money_in], ["Money out", activity.money_out], ["Net movement", Number(activity.money_in) - Number(activity.money_out)]] as const).map(([label, amount]) =>
              <div key={label} className="rounded-xl bg-slate-50 p-3"><dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="mt-1 font-bold"><Money value={amount} currency={selected.currency} /></dd></div>)}
            <div className="rounded-xl bg-slate-50 p-3"><dt className="text-xs text-muted-foreground">Booked transactions</dt>
              <dd className="mt-1 font-bold">{activity.count}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-muted-foreground">{activity.last_recorded ? "Last booking this month: " + formatDate(activity.last_recorded) : "No bookings imported for this month."}</p>
        </>}
      </Card>
      <section className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Card className="min-w-0 p-5">
          <h2 className="section-title">Statement balance history</h2>
          <p className="mt-1 text-sm text-muted-foreground">Latest booked balance per reported day.</p>
          {history.length ? <FinancialChart className="mt-3" data={[{
            type: "scatter", mode: "lines+markers", x: history.map((entry) => entry.date),
            y: history.map((entry) => Number(entry.balance)), text: history.map((entry) => formatMoney(entry.balance, selected.currency)),
            line: { color: "#147d76", width: 2, shape: "hv" }, marker: { size: 5 }, hovertemplate: "%{x|%d %b %Y}<br>%{text}<extra></extra>",
          } as Data]} layout={{ showlegend: false, hovermode: "closest", xaxis: { type: "date" }, yaxis: { ticksuffix: " " + selected.currency, gridcolor: "#e6eeeb", automargin: true } }} />
          : <p className="mt-4 text-sm text-muted-foreground">No statement balance points are available for this account.</p>}
        </Card>
        <Card className="min-w-0 p-5">
          <h2 className="section-title">Latest imported activity</h2>
          <Link className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
            to={"/transactions?account_id=" + encodeURIComponent(selected.id)}>Open account transactions <ArrowUpRight className="size-3" /></Link>
          <ul className="mt-3 max-h-80 divide-y overflow-y-auto">
            {details.data?.recent_transactions.map((tx) => <li key={tx.id}>
              <Link to={"/transactions?transaction_id=" + encodeURIComponent(tx.id)} className="flex items-start justify-between gap-3 py-2.5 text-sm hover:text-primary">
                <span className="min-w-0 break-words">{tx.merchant_name || tx.description}
                  <span className="block text-xs text-muted-foreground">{formatDate(tx.posting_date)} · {titleCase(tx.status)}</span></span>
                <Money value={tx.amount} currency={tx.currency} className="shrink-0 font-semibold" />
              </Link>
            </li>)}
          </ul>
          {details.isSuccess && !details.data.recent_transactions.length && <p className="mt-2 text-sm text-muted-foreground">No transactions imported for this account.</p>}
        </Card>
      </section>
    </>}
  </div>;
}
