import type { LucideIcon } from "lucide-react";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { Card } from "@/components/ui";
import { cn, formatMoney, percent } from "@/lib/utils";

export function StatCard({ label, value, currency = "EUR", icon: Icon, change, detail, tone = "default" }: {
  label: string;
  value: string | number;
  currency?: string;
  icon: LucideIcon;
  change?: number | null;
  detail?: string;
  tone?: "default" | "positive" | "negative";
}) {
  const TrendIcon = change == null || change === 0 ? Minus : change > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <Card className="group relative overflow-hidden p-4 sm:p-5">
      <div className={cn("absolute inset-x-0 top-0 h-0.5", tone === "positive" ? "bg-emerald-500" : tone === "negative" ? "bg-orange-500" : "bg-primary/70")} />
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-xs font-semibold text-muted-foreground">{label}</p>
          <p className="mt-2 font-display text-xl font-extrabold tracking-tight text-slate-950 sm:text-2xl">
            {formatMoney(value, currency)}
          </p>
        </div>
        <div className={cn("flex size-9 shrink-0 items-center justify-center rounded-xl", tone === "positive" ? "bg-emerald-50 text-emerald-700" : tone === "negative" ? "bg-orange-50 text-orange-700" : "bg-secondary text-primary")}>
          <Icon className="size-4" />
        </div>
      </div>
      <div className="mt-3 flex min-h-5 items-center gap-1.5 text-[11px]">
        {change != null ? (
          <span className={cn("inline-flex items-center font-semibold", change > 0 ? "text-emerald-700" : change < 0 ? "text-red-700" : "text-slate-500")}>
            <TrendIcon className="mr-0.5 size-3" />{percent(Math.abs(change), 1)}
          </span>
        ) : null}
        <span className="text-muted-foreground">{detail ?? (change != null ? "from last month" : "Current period")}</span>
      </div>
    </Card>
  );
}
