import { Link } from "react-router-dom";
import { Money } from "@/components/ui";
import { formatDate } from "@/lib/utils";
import type { CashbackEvent, RecurringPayment } from "@/types/finance";

export type CashbackRule = {percent: string; delay_days: number; start_date?: string | null; end_date?: string | null};

export function netAfterCashback(amount: number, percent: number) {
  return amount - Math.round(amount * percent + 1e-8) / 100;
}

export function CashbackLabel({item}: {item: RecurringPayment}) {
  const rule = item.metadata?.cashback as CashbackRule | undefined;
  if (!rule) return item.cashback_suggestion ?
    <span className="block text-xs font-medium text-primary">Possible {Number(item.cashback_suggestion.percent)}% cashback · Edit to review</span> : null;
  const amount = Number(item.expected_amount ?? item.amount);
  return <span className="block text-xs text-primary">{Number(rule.percent)}% cashback · <Money value={netAfterCashback(amount,Number(rule.percent))} currency={item.currency}/> net per eligible payment{rule.end_date && " through "+formatDate(rule.end_date)}</span>;
}

const labels = {
  expected: "Expected", received: "Received", missing: "Not received · check imports",
  ambiguous: "Multiple possible matches · check records", unconfirmed: "Payment not yet confirmed",
};

export function CashbackList({rows}: {rows?:CashbackEvent[]}) {
  if (!rows?.length) return null;
  return <section className="mt-4 border-t pt-3">
    <h3 className="text-sm font-semibold">Cashback</h3>
    {rows.map((row,i)=>{
      const included = row.status==="received" || row.status==="expected";
      const label = <>{row.name} · {formatDate(row.date)}</>;
      return <div key={i} className="flex items-start justify-between gap-2 py-2 text-sm">
        <div>{row.transaction_id ? <Link className="hover:underline" to={"/transactions?transaction_id="+encodeURIComponent(row.transaction_id)}>{label} ↗</Link>:label}
          <p className={included?"text-xs text-primary":"text-xs text-amber-700"}>{labels[row.status]}{!included && " · excluded from forecast"}</p>
        </div>
        <span className="shrink-0">{included?"+":""}<Money value={row.amount}/></span>
      </div>;
    })}
  </section>;
}
