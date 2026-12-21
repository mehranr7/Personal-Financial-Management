import { AlertCircle, ArrowDownLeft, ArrowLeftRight, ArrowUpRight, RotateCcw } from "lucide-react";
import type { Transaction } from "@/types/finance";
import { Badge, Money } from "@/components/ui";
import { cn, formatDate, titleCase } from "@/lib/utils";

function TransactionIcon({ kind }: { kind: string }) {
  const normalized = kind.toLowerCase();
  const Icon = normalized.includes("transfer")
    ? ArrowLeftRight
    : normalized.includes("refund") || normalized.includes("cashback")
      ? RotateCcw
      : normalized.includes("income")
        ? ArrowDownLeft
        : ArrowUpRight;
  return (
    <div className={cn("flex size-9 shrink-0 items-center justify-center rounded-xl", normalized.includes("income") || normalized.includes("refund") || normalized.includes("cashback") ? "bg-emerald-50 text-emerald-700" : normalized.includes("transfer") ? "bg-sky-50 text-sky-700" : "bg-slate-100 text-slate-600")}>
      <Icon className="size-4" />
    </div>
  );
}

export function TransactionList({ transactions, onSelect, compact = false }: { transactions: Transaction[]; onSelect?: (transaction: Transaction) => void; compact?: boolean }) {
  return (
    <div className="divide-y">
      {transactions.map((transaction) => {
        const amount = Number(transaction.amount);
        const pending = !transaction.is_finalized;
        return (
          <button
            type="button"
            key={transaction.id}
            onClick={() => onSelect?.(transaction)}
            className={cn("grid w-full grid-cols-[auto_1fr_auto] items-center gap-3 px-4 text-left transition hover:bg-slate-50 sm:px-5", compact ? "py-3" : "py-3.5")}
          >
            <TransactionIcon kind={transaction.transaction_type} />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <p className="truncate text-sm font-semibold text-slate-800">{transaction.merchant_name || transaction.description}</p>
                {transaction.needs_review ? <AlertCircle className="size-3.5 shrink-0 text-amber-600" aria-label="Needs review" /> : null}
              </div>
              <div className="mt-0.5 flex items-center gap-1.5 truncate text-[11px] text-muted-foreground">
                <span>{formatDate(transaction.posting_date, false)}</span>
                <span aria-hidden>·</span>
                <span className="truncate">{transaction.account_name || transaction.institution || "Account"}</span>
                {!compact && transaction.category_name ? <><span aria-hidden>·</span><span className="truncate">{transaction.category_name}</span></> : null}
              </div>
            </div>
            <div className="min-w-[92px] text-right">
              <Money value={amount} currency={transaction.currency} className={cn("text-sm font-bold", amount > 0 && !transaction.transaction_type.toLowerCase().includes("transfer") ? "text-emerald-700" : "text-slate-800", pending && "text-slate-400 line-through")} />
              <div className="mt-0.5 flex justify-end">
                {pending ? <Badge tone="warning" className="px-1.5 py-0 text-[9px]">{titleCase(transaction.status)}</Badge> : <span className="text-[10px] text-muted-foreground">{titleCase(transaction.transaction_type)}</span>}
              </div>
            </div>
          </button>
        );
      })}
    </div>
  );
}
