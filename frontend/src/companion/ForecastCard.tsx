import { ChevronLeft, ChevronRight } from "lucide-react";
import { monthLabel } from "@/components/month-picker";
import { formatMoney } from "@/lib/utils";
import type { ForecastSummary } from "./forecast";

export function ForecastCard({months, selected, onSelect, currency}: {
  months: readonly ForecastSummary[];
  selected: string;
  onSelect: (month: string) => void;
  currency: string;
}) {
  const index = Math.max(0, months.findIndex(m => m.month === selected));
  const row = months[index];
  if (!row) return null;
  const money = (value: string | null) => value === null ? "Unavailable" : formatMoney(value, currency);
  const button = "grid size-12 place-items-center rounded-full bg-secondary text-primary disabled:opacity-30";
  return <section aria-label="Monthly forecast summary" className="space-y-4 tabular">
    <div className="flex items-center justify-between">
      <button type="button" className={button} aria-label="Previous forecast month" disabled={!index}
        onClick={() => onSelect(months[index - 1].month)}><ChevronLeft /></button>
      <h3 className="text-lg font-bold">{monthLabel(row.month)}</h3>
      <button type="button" className={button} aria-label="Next forecast month" disabled={index === months.length - 1}
        onClick={() => onSelect(months[index + 1].month)}><ChevronRight /></button>
    </div>
    <div className="rounded-2xl bg-[#0d3436] p-4 text-white" aria-live="polite" aria-atomic="true">
      <p className="text-sm text-teal-100">{monthLabel(row.month)} · Projected net cash flow</p>
      <strong className="block break-words py-2 text-2xl">{money(row.surplus)}</strong>
      <div className="flex flex-wrap justify-between gap-2 border-t border-white/20 pt-3 text-sm">
        <div>Income<strong className="block">{money(row.income)}</strong></div>
        <div>Spending<strong className="block">{money(row.expenses)}</strong></div>
      </div>
    </div>
    <dl className="divide-y text-sm">
      {([["Fixed costs", row.fixed], ["Variable costs", row.variable], ["Still due on schedule", row.amount]] as const)
        .map(([label, amount]) => <div key={label} className="flex flex-wrap justify-between gap-1 py-3">
          <dt>{label}</dt><dd className="font-semibold">{money(amount)}</dd>
        </div>)}
    </dl>
    <p className="text-xs text-muted-foreground">Scheduled payments are already included in fixed costs.</p>
  </section>;
}
