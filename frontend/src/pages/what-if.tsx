import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { currentMonth, monthLabel, MonthPicker, offsetMonth } from "@/components/month-picker";
import { Badge, Button, Card, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import type { WhatIfExpense, WhatIfExpenseInput, WhatIfMonth } from "@/types/finance";

function paymentLabel(item: WhatIfExpense) {
  if (item.schedule === "once") return "One-time";
  const interval = item.interval_months === 1 ? "Monthly" : `Every ${item.interval_months} months`;
  return item.payment_count === null ? interval : `${interval} · ${item.payment_count} payments`;
}

function Outcome({ remaining }: { remaining: string | null }) {
  if (remaining === null) return <Badge>Forecast unavailable</Badge>;
  if (Number(remaining) < 0) return <Badge tone="negative">Shortfall</Badge>;
  if (Number(remaining) === 0) return <Badge tone="warning">No buffer</Badge>;
  return <Badge tone="positive">Within cash flow</Badge>;
}

function MonthImpact({ row, open }: { row: WhatIfMonth; open: boolean }) {
  return <details className="group border-t first:border-t-0" open={open || undefined}>
    <summary className="grid cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-center gap-2 rounded-lg px-4 py-3 hover:bg-slate-50 sm:grid-cols-[minmax(0,1fr)_8rem_9rem]">
      <span className="min-w-0">
        <span className="block font-semibold text-slate-900">{monthLabel(row.month)}</span>
        <span className="text-xs text-muted-foreground">{row.closed_month ? "Recorded baseline" : "Forecast baseline"}</span>
      </span>
      <span className="hidden text-right text-sm text-muted-foreground sm:block"><Money value={row.scenario_cost} /></span>
      <span className="text-right">
        <Money value={row.remaining} className={cn("block font-semibold", Number(row.remaining) < 0 && "text-red-700")} />
        <Outcome remaining={row.remaining} />
      </span>
    </summary>
    <div className="space-y-2 bg-slate-50/80 px-4 py-3 text-sm">
      <div className="flex items-center justify-between gap-3">
        <span>Remaining before these expenses</span><Money value={row.baseline_remaining} />
      </div>
      {row.payments.map((payment) => <div key={payment.id} className="flex items-center justify-between gap-3">
        <span className="min-w-0 break-words">
          {payment.name}
          {payment.payment_count !== 1 && <span className="ml-2 text-xs text-muted-foreground">
            Payment {payment.payment_number}{payment.payment_count !== null && ` of ${payment.payment_count}`}
          </span>}
        </span>
        <Money value={payment.amount} className="shrink-0" />
      </div>)}
      {!row.payments.length && <p className="text-muted-foreground">No selected expense in this month.</p>}
      {row.payments.length > 0 && <div className="flex items-center justify-between gap-3 border-t pt-2 font-semibold">
        <span>Total added expenses</span><Money value={row.scenario_cost} />
      </div>}
    </div>
  </details>;
}

function ExpenseForm({ item, month, onClose, onSave }: {
  item?: WhatIfExpense;
  month: string;
  onClose: () => void;
  onSave: (item: WhatIfExpense) => void;
}) {
  const [name, setName] = useState(item?.name ?? "");
  const [amount, setAmount] = useState(item?.amount ?? "");
  const [first, setFirst] = useState(item?.first_payment ?? `${month}-01`);
  const [kind, setKind] = useState(item?.schedule === "monthly"
    ? item.payment_count !== null ? "installments" : "ongoing" : "once");
  const [count, setCount] = useState(item?.payment_count?.toString() ?? "");
  const [interval, setInterval] = useState(item?.interval_months.toString() ?? "1");
  const save = useMutation({
    mutationFn: (values: WhatIfExpenseInput) => api.saveWhatIf(values, item?.id),
    onSuccess: onSave,
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate({
      name: name.trim(), amount, first_payment: first, schedule: kind === "once" ? "once" : "monthly",
      interval_months: kind === "once" ? 1 : Number(interval),
      payment_count: kind === "installments" ? Number(count) : null,
      enabled: item?.enabled ?? true,
    });
  }

  return <CommitmentDialog title={item ? "Edit expense" : "Add an expense"} onClose={() => { if (!save.isPending) onClose(); }}>
    <form onSubmit={submit}>
      <fieldset disabled={save.isPending} className="grid gap-3">
        <label className="grid gap-1 text-sm font-medium">Name
          <Input required maxLength={160} value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <label className="grid gap-1 text-sm font-medium">Payment schedule
          <Select value={kind} onChange={(event) => setKind(event.target.value)}>
            <option value="once">One-time</option>
            <option value="installments">Set number of payments</option>
            <option value="ongoing">Repeat indefinitely</option>
          </Select>
        </label>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="grid gap-1 text-sm font-medium">{kind === "once" ? "Amount (€)" : "Amount per payment (€)"}
            <Input required type="number" step="0.01" min="0.01" value={amount} onChange={(event) => setAmount(event.target.value)} />
          </label>
          <label className="grid gap-1 text-sm font-medium">{kind === "once" ? "Payment date" : "First payment date"}
            <Input required type="date" min="0002-01-01" max="9998-12-31" value={first} onChange={(event) => setFirst(event.target.value)} />
          </label>
          {kind !== "once" && <label className="grid gap-1 text-sm font-medium">Repeat every (months)
            <Input required type="number" step="1" min="1" max="120" value={interval} onChange={(event) => setInterval(event.target.value)} />
          </label>}
          {kind === "installments" && <label className="grid gap-1 text-sm font-medium">Number of payments
            <Input required type="number" step="1" min="1" max="1200" value={count} onChange={(event) => setCount(event.target.value)} />
          </label>}
        </div>
        {save.isError && <ErrorNotice error={save.error} title="Couldn’t save the expense" />}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={!name.trim()}>{save.isPending ? "Saving…" : "Save expense"}</Button>
        </div>
      </fieldset>
    </form>
  </CommitmentDialog>;
}

export function WhatIfPage() {
  const client = useQueryClient();
  const [month, setMonth] = useState(currentMonth);
  const [editing, setEditing] = useState<WhatIfExpense | "new" | null>(null);
  const [removing, setRemoving] = useState<WhatIfExpense | null>(null);
  const projection = useQuery({ queryKey: ["what-if", month], queryFn: () => api.whatIf(month) });
  const refresh = () => client.invalidateQueries({ queryKey: ["what-if"] });
  const toggle = useMutation({
    mutationFn: (item: WhatIfExpense) => api.toggleWhatIf(item.id, !item.enabled),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: api.deleteWhatIf,
    onSuccess: async () => { await refresh(); setRemoving(null); },
  });
  function saved(item: WhatIfExpense) {
    const first = item.first_payment.slice(0, 7);
    if (first < month || first > offsetMonth(month, 5)) setMonth(first);
    setEditing(null);
    void refresh();
  }

  const firstMonth = projection.data?.months[0];
  return <div className="page-grid animate-fade-up">
    <PageHeader title="If I want to" description="Try a purchase, trip or installment plan against your monthly cash flow. These expenses stay in this scenario."
      actions={<Button type="button" onClick={() => setEditing("new")}><Plus className="size-4" />Add expense</Button>} />
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,.8fr)_minmax(0,1.2fr)]">
      <Card className="p-4 sm:p-5">
        <h2 className="section-title">Expenses to try</h2>
        {projection.isPending ? <LoadingBlock /> : projection.isError ? <ErrorNotice error={projection.error} />
          : projection.data.expenses.length === 0
            ? <p className="mt-2 text-sm text-muted-foreground">Add an expense to see how it affects the month you pay for it.</p>
            : <ul className="mt-2 divide-y">
              {projection.data.expenses.map((item) => <li key={item.id} className="flex flex-wrap items-center gap-2 py-3">
                <label className="flex min-w-0 flex-1 items-start gap-3">
                  <input type="checkbox" className="mt-1 size-4 shrink-0 accent-primary" aria-label={`Include ${item.name}`}
                    checked={item.enabled} disabled={toggle.isPending || remove.isPending} onChange={() => toggle.mutate(item)} />
                  <span className="min-w-0">
                    <span className="block break-words font-semibold">{item.name}</span>
                    <span className="block text-xs text-muted-foreground">{formatDate(item.first_payment)} · {paymentLabel(item)}</span>
                  </span>
                </label>
                <Money value={item.amount} className="shrink-0 font-semibold" />
                <Button type="button" size="icon" variant="ghost" className="size-8" aria-label={`Edit ${item.name}`}
                  disabled={toggle.isPending || remove.isPending} onClick={() => setEditing(item)}><Pencil className="size-4" /></Button>
                <Button type="button" size="icon" variant="ghost" className="size-8" aria-label={`Delete ${item.name}`}
                  disabled={toggle.isPending || remove.isPending} onClick={() => { remove.reset(); setRemoving(item); }}><Trash2 className="size-4" /></Button>
              </li>)}
            </ul>}
        {toggle.isError && <ErrorNotice error={toggle.error} title="Couldn’t update the scenario" />}
      </Card>
      <Card className="overflow-hidden">
        <div className="space-y-3 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="section-title">Monthly impact</h2>
            <MonthPicker month={month} onChange={setMonth} />
          </div>
          <p className="text-sm text-muted-foreground">
            Based on <Link to={`/monthly-plan?month=${month}`} className="font-semibold text-primary hover:underline">monthly cash flow</Link>.
            The comparison uses income and expenses for each month. Account balances and savings are separate.
          </p>
          {firstMonth && <dl className="grid grid-cols-3 gap-3 rounded-xl bg-secondary/60 p-3">
            {([
              ["Before", firstMonth.baseline_remaining],
              ["Added expenses", firstMonth.scenario_cost],
              ["Remaining", firstMonth.remaining],
            ] as const).map(([label, amount]) => <div key={label}>
              <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
              <dd><Money value={amount} className={cn("text-sm font-bold sm:text-lg", Number(amount) < 0 && "text-red-700")} /></dd>
            </div>)}
          </dl>}
          {firstMonth?.remaining === null && <p className="text-sm text-muted-foreground">
            Add an income and living expense estimate in Monthly cash flow to see what would remain.
          </p>}
        </div>
        {projection.isPending && <div className="px-4 pb-4"><LoadingBlock label="Calculating monthly impact" /></div>}
        {projection.data && <div className="border-t">
          <div className="hidden grid-cols-[minmax(0,1fr)_8rem_9rem] gap-2 bg-slate-50 px-4 py-2 text-xs font-medium text-muted-foreground sm:grid">
            <span>Month</span><span className="text-right">Added expenses</span><span className="text-right">Remaining</span>
          </div>
          {projection.data.months.map((row, index) => <MonthImpact key={row.month} row={row} open={index === 0} />)}
        </div>}
      </Card>
    </div>
    {editing && <ExpenseForm item={editing === "new" ? undefined : editing} month={month} onClose={() => setEditing(null)} onSave={saved} />}
    {removing && <CommitmentDialog title="Delete expense" onClose={() => { if (!remove.isPending) setRemoving(null); }}>
      <p className="mb-3 text-sm">Remove <strong>{removing.name}</strong> from this scenario?</p>
      {remove.isError && <ErrorNotice error={remove.error} title="Couldn’t delete the expense" />}
      <div className="mt-3 flex justify-end gap-2">
        <Button type="button" variant="outline" disabled={remove.isPending} onClick={() => setRemoving(null)}>Cancel</Button>
        <Button type="button" variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(removing.id)}>
          {remove.isPending ? "Deleting…" : "Delete expense"}
        </Button>
      </div>
    </CommitmentDialog>}
  </div>;
}
