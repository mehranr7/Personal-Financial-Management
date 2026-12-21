import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, BarChart3, CircleAlert, ReceiptText, Store } from "lucide-react";
import { useState } from "react";
import type { Data } from "plotly.js";
import { Link, useParams } from "react-router-dom";

import { FinancialChart } from "@/components/financial-chart";
import { TransactionList } from "@/components/transaction-list";
import { Card, EmptyState, ErrorNotice, Money, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { formatMoney } from "@/lib/utils";

function monthsAgo(months: number) {
  const value = new Date();
  value.setMonth(value.getMonth() - months);
  return value.toISOString().slice(0, 10);
}

export function CategoryDetailPage() {
  const { categoryId = "" } = useParams();
  const [from, setFrom] = useState(monthsAgo(11));
  const [to, setTo] = useState(new Date().toISOString().slice(0, 10));
  const insights = useQuery({
    queryKey: ["category-insights", categoryId, from, to],
    queryFn: () => api.categoryInsights(categoryId, from, to),
    enabled: Boolean(categoryId),
  });
  const data = insights.data;
  const amountLabel = data?.category.is_income ? "Income" : "Net spending";

  return (
    <div className="page-grid animate-fade-up">
      <PageHeader
        eyebrow="Category analysis"
        title={data?.category.name ?? "Category details"}
        description="See the trend, merchants, classification quality, and every transaction behind this category."
        actions={<div className="flex flex-wrap items-center gap-2"><Link to="/categories" className="inline-flex h-10 items-center gap-2 rounded-xl border bg-white px-3 text-xs font-semibold text-slate-700 shadow-sm"><ArrowLeft className="size-4" />Categories</Link><div className="flex items-center gap-2 rounded-xl border bg-white px-3 py-2 text-xs shadow-sm"><label>From <input type="date" value={from} onChange={(event) => setFrom(event.target.value)} className="ml-1 bg-transparent font-semibold text-slate-800" /></label><span className="text-slate-300">—</span><label>To <input type="date" value={to} onChange={(event) => setTo(event.target.value)} className="ml-1 bg-transparent font-semibold text-slate-800" /></label></div></div>}
      />
      {insights.isError ? <ErrorNotice error={insights.error} /> : null}
      {data ? <>
        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label={amountLabel} value={formatMoney(data.total_spent)} detail={`${Number(data.share_of_spending).toFixed(1)}% of ${data.category.is_income ? "income" : "spending"}`} icon={<BarChart3 className="size-4" />} />
          <Metric label="Transactions" value={String(data.transaction_count)} detail={`Average ${formatMoney(data.average_transaction)}`} icon={<ReceiptText className="size-4" />} />
          <Metric label="Classification confidence" value={data.average_confidence == null ? "—" : `${Math.round(Number(data.average_confidence) * 100)}%`} detail="Average evidence score" icon={<Store className="size-4" />} />
          <Metric label="Needs review" value={String(data.review_count)} detail={data.review_count ? "Open these from the ledger" : "Everything is classified"} icon={<CircleAlert className="size-4" />} />
        </section>

        <section className="grid gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(320px,.75fr)]">
          <Card className="p-4 sm:p-5"><p className="eyebrow">Trend</p><h2 className="section-title mt-1">Monthly {data.category.is_income ? "income" : "spending"}</h2>{data.monthly.length ? <FinancialChart data={[{ type: "bar", x: data.monthly.map((item) => item.month), y: data.monthly.map((item) => Number(item.amount)), marker: { color: data.category.color || "#147d76" }, hovertemplate: "%{x}<br>€%{y:.2f}<extra></extra>" } as Data]} layout={{ showlegend: false, yaxis: { tickprefix: "€", gridcolor: "#e6eeeb" } }} /> : <EmptyState title="No activity in this period" description="Change the date range or import more transactions." />}</Card>
          <Card className="overflow-hidden"><div className="border-b px-5 py-4"><p className="eyebrow">Merchants</p><h2 className="section-title mt-1">Where it went</h2></div>{data.merchants.length ? <div className="divide-y">{data.merchants.slice(0, 10).map((merchant) => <div key={merchant.merchant} className="flex items-center justify-between gap-3 px-5 py-3"><div className="min-w-0"><p className="truncate text-sm font-semibold text-slate-800">{merchant.merchant}</p><p className="text-[10px] text-muted-foreground">{merchant.count} transaction{merchant.count === 1 ? "" : "s"}</p></div><Money value={merchant.amount} className="text-sm font-bold" /></div>)}</div> : <div className="p-4"><EmptyState title="No merchant breakdown" description="Merchant identities appear after imports are classified." /></div>}</Card>
        </section>

        {data.subcategories.length > 1 ? <Card className="p-5"><p className="eyebrow">Breakdown</p><h2 className="section-title mt-1">Included subcategories</h2><div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{data.subcategories.map((item) => <Link key={item.category_id} to={`/categories/${item.category_id}`} className="flex items-center justify-between rounded-xl border bg-white p-3 transition hover:border-primary/30"><span className="flex min-w-0 items-center gap-2 text-xs font-semibold text-slate-700"><span className="size-2.5 rounded-full" style={{ backgroundColor: item.color || "#64748b" }} />{item.category}</span><Money value={item.amount} className="text-xs font-bold" /></Link>)}</div></Card> : null}

        <Card className="overflow-hidden"><div className="border-b px-5 py-4"><p className="eyebrow">Evidence</p><h2 className="section-title mt-1">Transactions in this category</h2></div>{data.transactions.length ? <TransactionList transactions={data.transactions} /> : <div className="p-4"><EmptyState title="No transactions" description="There are no finalized transactions in this category and period." /></div>}</Card>
      </> : null}
    </div>
  );
}

function Metric({ label, value, detail, icon }: { label: string; value: string; detail: string; icon: React.ReactNode }) {
  return <Card className="p-5"><div className="flex items-center justify-between"><p className="eyebrow">{label}</p><span className="text-primary">{icon}</span></div><p className="mt-3 font-display text-2xl font-extrabold text-slate-950">{value}</p><p className="mt-1 text-[11px] text-muted-foreground">{detail}</p></Card>;
}
