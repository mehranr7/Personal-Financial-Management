import { useQuery } from "@tanstack/react-query";
import { ArrowRight, PiggyBank } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import { monthLabel } from "@/components/month-picker";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import type { SavingsPlanningData } from "@/types/finance";

type Opportunity = SavingsPlanningData["opportunities"][number];
type Choice = { mode: "off" | "category" | "purchases"; percent: string; replacement: string; purchaseIds: string[] };
const initialChoice: Choice = { mode: "off", percent: "25", replacement: "", purchaseIds: [] };

function potential(item: Opportunity, choice: Choice, months: number) {
  const baseline = Number(item.monthly_amount);
  if (choice.mode === "off" || !months) return 0;
  const percent = Math.max(0, Math.min(100, Number(choice.percent) || 0));
  const reduction = choice.mode === "category" ? baseline * percent / 100
    : Math.min(baseline, item.purchases.reduce((sum, purchase) =>
      choice.purchaseIds.includes(purchase.id) ? sum + Number(purchase.amount) / months : sum, 0));
  return Math.max(0, reduction - Math.max(0, Number(choice.replacement) || 0));
}

export function PlannerPage() {
  const [months, setMonths] = useState(6);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const query = useQuery({ queryKey: ["planning-opportunities", months], queryFn: () => api.planningOpportunities(months) });
  const result = query.data;
  const opportunities = result?.opportunities ?? [];
  const count = result?.period?.months.length ?? 0;
  const reductions = opportunities.map((item) => ({
    name: item.name, amount: potential(item, choices[item.name] ?? initialChoice, count),
  })).filter((row) => row.amount > 0);
  const monthly = reductions.reduce((sum, row) => sum + row.amount, 0);
  return <div className="page-grid">
    <PageHeader title="Savings planner" description="Test a reduction in flexible spending or replace it with a cheaper option."
      actions={<label className="text-sm">Lookback <Select className="ml-1 inline-block w-auto" value={months} onChange={(event) => {
        setMonths(Number(event.target.value)); setChoices({});
      }}><option value={3}>Last 3 months</option><option value={6}>Last 6 months</option><option value={12}>Last 12 months</option></Select></label>} />
    {query.isError && <ErrorNotice error={query.error} />}
    {query.isPending && <LoadingBlock label="Finding flexible spending" />}
    {result && !count && <EmptyState title="No usable closed months" description="The planner uses imported history from completed months. You can confirm a month’s coverage in Monthly cash flow." icon={<PiggyBank className="size-5" />} />}
    {result?.period && <>
      <Card className="p-4 text-sm">
        <p className="font-semibold">{count} {result.period.coverage === "confirmed" ? "confirmed" : "estimated complete"} {count === 1 ? "month" : "months"} used</p>
        <p className="mt-1 text-xs text-muted-foreground">{result.period.months.map(monthLabel).join(" · ")}</p>
      </Card>
      {!opportunities.length && <EmptyState title="No flexible expenses found" description="The planner uses dining, entertainment and clothing, plus other categories you mark as reducible." icon={<PiggyBank className="size-5" />} />}
      {!!opportunities.length && <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(270px,.7fr)]">
        <div className="grid gap-3">
          <h2 className="section-title">Choose what to change</h2>
          {opportunities.map((item) => <OpportunityCard key={item.name} item={item} months={count}
            choice={choices[item.name] ?? initialChoice}
            onChange={(patch) => setChoices((current) => ({ ...current, [item.name]: { ...(current[item.name] ?? initialChoice), ...patch } }))} />)}
        </div>
        <Card className="p-5 xl:sticky xl:top-5">
          <div className="flex items-center justify-between gap-3"><h2 className="section-title">Your scenario</h2><PiggyBank className="size-5 text-primary" /></div>
          <dl className="mt-4 grid grid-cols-2 gap-3">
            <div className="rounded-xl bg-secondary p-3"><dt className="text-xs text-muted-foreground">Save per month</dt><dd className="mt-1 text-lg font-bold"><Money value={monthly} /></dd></div>
            <div className="rounded-xl bg-slate-50 p-3"><dt className="text-xs text-muted-foreground">Over 12 months</dt><dd className="mt-1 text-lg font-bold"><Money value={monthly * 12} /></dd></div>
          </dl>
          {reductions.length ? <ul className="mt-3 divide-y">
            {reductions.map((row) => <li key={row.name} className="flex justify-between gap-2 py-2 text-sm"><span>{row.name}</span><Money value={row.amount} /></li>)}
          </ul> : <p className="mt-3 text-sm text-muted-foreground">Choose a category reduction or specific purchases to see their impact.</p>}
          <p className="mt-3 border-t pt-3 text-xs text-muted-foreground">Based on what you spent in the listed months. Rent, confirmed commitments and detected installments are left out.</p>
          <Link to="/goals" className="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">Open savings goals <ArrowRight className="size-4" /></Link>
        </Card>
      </div>}
    </>}
  </div>;
}

function OpportunityCard({ item, choice, months, onChange }: { item: Opportunity; choice: Choice; months: number; onChange: (choice: Partial<Choice>) => void }) {
  const saving = potential(item, choice, months);
  return <Card className="p-4 sm:p-5">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h3 className="font-semibold">{item.name}</h3>
        <p className="mt-1 text-xs text-muted-foreground"><Money value={item.monthly_amount} /> per month · <Money value={item.period_amount} /> net in the lookback</p>
      </div>
      {saving > 0 && <Badge tone="positive"><Money value={saving} />&nbsp;saved / month</Badge>}
    </div>
    <div className="mt-3 grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Change
        <Select className="mt-1" value={choice.mode} onChange={(event) => onChange({ mode: event.target.value as Choice["mode"] })}>
          <option value="off">Keep as is</option><option value="category">Reduce the whole category</option><option value="purchases" disabled={!item.purchases.length}>Choose individual purchases</option>
        </Select>
      </label>
      {choice.mode !== "off" && <label className="text-sm">Replacement spending per month (€)
        <Input className="mt-1" type="number" min="0" step="0.01" value={choice.replacement} placeholder="0"
          onChange={(event) => onChange({ replacement: event.target.value })} />
      </label>}
      {choice.mode === "category" && <label className="text-sm">Reduce by (%)
        <Input className="mt-1" type="number" min="0" max="100" step="1" value={choice.percent}
          onChange={(event) => onChange({ percent: event.target.value })} />
      </label>}
    </div>
    {choice.mode === "purchases" && <>
      <p className="mt-3 text-xs text-muted-foreground">Selected purchases are averaged across the {months} months used.</p>
      <ul className="mt-2 max-h-80 divide-y overflow-y-auto rounded-lg border px-3">
        {item.purchases.map((purchase) => <li key={purchase.id} className="flex items-start justify-between gap-3 py-2 text-sm">
          <label className="flex min-w-0 items-start gap-2">
            <input type="checkbox" className="mt-1 shrink-0" checked={choice.purchaseIds.includes(purchase.id)}
              onChange={(event) => onChange({ purchaseIds: event.target.checked
                ? [...choice.purchaseIds, purchase.id] : choice.purchaseIds.filter((id) => id !== purchase.id) })} />
            <span className="min-w-0 break-words">{purchase.name}
              <span className="block text-xs text-muted-foreground">{formatDate(purchase.date)}{purchase.category && " · " + purchase.category}</span>
            </span>
          </label>
          <Link to={"/transactions?transaction_id=" + encodeURIComponent(purchase.id)} aria-label={"Open " + purchase.name + " transaction"}
            className="shrink-0 font-semibold text-primary hover:underline"><Money value={purchase.amount} /></Link>
        </li>)}
      </ul>
    </>}
    {choice.mode === "off" && item.purchases.length > 0 && <p className="mt-2 text-xs text-muted-foreground">{item.purchases.length} purchases available for a more specific scenario.</p>}
    {choice.mode !== "off" && <Button className="mt-3" type="button" size="sm" variant="ghost" onClick={() => onChange(initialChoice)}>Clear this change</Button>}
  </Card>;
}
