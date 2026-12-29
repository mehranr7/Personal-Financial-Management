import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Wallet } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { currentMonth, MonthPicker, monthLabel } from "@/components/month-picker";
import { Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Progress, Select } from "@/components/ui";
import { api } from "@/lib/api";
import type { Budget, BudgetLimit, Category, MoneyValue } from "@/types/finance";

type Editor = { kind: "total"; source?: BudgetLimit } | { kind: "category"; source?: Budget };

export function BudgetsPage() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const requested = params.get("month");
  const month = requested && /^\d{4}-(0[1-9]|1[0-2])$/.test(requested) ? requested : currentMonth();
  const [editor, setEditor] = useState<Editor | null>(null);
  const budgets = useQuery({ queryKey: ["budgets", month], queryFn: () => api.budgets(month) });
  const limit = useQuery({ queryKey: ["budget-limit", month], queryFn: () => api.budgetLimit(month) });
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories, enabled: editor?.kind === "category" });
  function saved() {
    setEditor(null);
    for (const key of ["budgets", "budget-limit", "overview"]) void client.invalidateQueries({ queryKey: [key] });
  }
  return <div className="page-grid">
    <PageHeader title="Monthly budgets" description="Set a total spending ceiling and track the categories you want to limit."
      actions={<MonthPicker month={month} onChange={(value) => { setParams({ month: value }); setEditor(null); }} />} />
    {limit.isError && <ErrorNotice error={limit.error} />}
    {limit.isPending && <LoadingBlock label="Loading the spending limit" />}
    {limit.data && <Card className="p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="section-title">Overall spending limit</h2>
          <p className="mt-1 text-sm text-muted-foreground">{limit.data.repeat_monthly && limit.data.source_month
            ? "Repeats from " + monthLabel(limit.data.source_month) : monthLabel(month)}</p>
        </div>
        <Button type="button" variant="outline" onClick={() => setEditor({ kind: "total", source: limit.data?.amount == null ? undefined : limit.data })}>
          {limit.data.amount == null ? <Plus className="size-4" /> : <Pencil className="size-4" />}
          {limit.data.amount == null ? "Set overall limit" : "Edit overall limit"}
        </Button>
      </div>
      <BudgetUsage spent={limit.data.spent} limit={limit.data.amount} />
      <p className="mt-3 text-xs text-muted-foreground">Includes recorded spending across all EUR accounts, net of refunds. Category limits track the same spending by category.</p>
    </Card>}
    <section className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="section-title">Category limits</h2>
        <Button type="button" size="sm" onClick={() => setEditor({ kind: "category" })}><Plus className="size-4" />Add category limit</Button>
      </div>
      {budgets.isError && <ErrorNotice error={budgets.error} />}
      {budgets.isPending && <LoadingBlock label="Loading category limits" />}
      {budgets.data?.length ? <div className="grid gap-3 lg:grid-cols-2">
        {budgets.data.map((budget) => <Card key={budget.id} className="p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 className="font-semibold">{budget.category_name}</h3>
              <p className="text-xs text-muted-foreground">{budget.repeat_monthly && budget.source_month
                ? "Repeats from " + monthLabel(budget.source_month) : "This month only"}</p>
            </div>
            <Button type="button" variant="ghost" size="icon" aria-label={"Edit " + budget.category_name + " limit"}
              onClick={() => setEditor({ kind: "category", source: budget })}><Pencil className="size-4" /></Button>
          </div>
          <BudgetUsage spent={budget.spent} limit={budget.amount} currency={budget.currency} />
        </Card>)}
      </div> : budgets.isSuccess && <EmptyState title="No category limits this month" description="Add a limit once and choose whether it applies every month." icon={<Wallet className="size-5" />} />}
    </section>
    {editor && <BudgetEditor editor={editor} month={month} categories={categories.data ?? []} onClose={() => setEditor(null)} onSaved={saved} />}
  </div>;
}

function BudgetUsage({ spent, limit, currency = "EUR" }: { spent: MoneyValue; limit: MoneyValue | null; currency?: string }) {
  const remaining = limit == null ? null : Number(limit) - Number(spent);
  const used = limit == null ? 0 : Number(spent) / Number(limit) * 100;
  return <div className="mt-4">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <p className="text-sm"><Money value={spent} currency={currency} className="text-xl font-bold" /> spent
        {limit != null && <> of <Money value={limit} currency={currency} /></>}</p>
      {remaining != null && <span className={remaining < 0 ? "text-sm font-semibold text-red-700" : "text-sm text-slate-600"}>
        <Money value={Math.abs(remaining)} currency={currency} /> {remaining < 0 ? "over limit" : "left"}
      </span>}
    </div>
    {limit != null && <Progress value={used} className="mt-3" indicatorClassName={used > 100 ? "bg-red-500" : used > 80 ? "bg-amber-500" : "bg-primary"} />}
  </div>;
}

function BudgetEditor({ editor, month, categories, onClose, onSaved }: {
  editor: Editor; month: string; categories: Category[]; onClose: () => void; onSaved: () => void;
}) {
  const sourceMonth = editor.source?.source_month?.slice(0, 7) ?? month;
  const inherited = sourceMonth < month;
  const [editSource, setEditSource] = useState(!inherited);
  const [confirmRemoval, setConfirmRemoval] = useState(false);
  const [categoryId, setCategoryId] = useState(editor.kind === "category" ? editor.source?.category_id ?? "" : "");
  const [amount, setAmount] = useState(String(editor.source?.amount ?? ""));
  const [repeat, setRepeat] = useState(!inherited && Boolean(editor.source?.repeat_monthly));
  const save = useMutation({ mutationFn: async () => {
    const targetMonth = editSource ? sourceMonth : month;
    if (editor.kind === "total") await api.saveBudgetLimit(targetMonth, { amount, repeat_monthly: repeat });
    else await api.saveBudget({
      sync_version: editor.source?.sync_version,
      id: editSource ? editor.source?.id : undefined, month: targetMonth, category_id: categoryId, amount,
      currency: editor.source?.currency ?? "EUR", repeat_monthly: repeat, rollover: editor.source?.rollover,
    });
  }, onSuccess: onSaved });
  const remove = useMutation({ mutationFn: async () => {
    if (editor.kind === "total") await api.deleteBudgetLimit(sourceMonth);
    else if (editor.source) await api.deleteBudget(editor.source.id);
  }, onSuccess: onSaved });
  const busy = save.isPending || remove.isPending;
  const root = categories.find((category) => category.name === "Expenses" && !category.parent_id);
  const byId = new Map(categories.map((category) => [category.id, category]));
  const labels = categories.filter((category) => !category.is_income && category.id !== root?.id).flatMap((category) => {
    const names = [category.name];
    let parent = category.parent_id ? byId.get(category.parent_id) : undefined;
    while (parent && parent.id !== root?.id) {
      names.unshift(parent.name);
      parent = parent.parent_id ? byId.get(parent.parent_id) : undefined;
    }
    return parent || category.id === categoryId ? [{ id: category.id, label: names.join(" › ") }] : [];
  });
  return <CommitmentDialog title={editor.kind === "total" ? "Overall spending limit" : "Category spending limit"} onClose={() => { if (!busy) onClose(); }}>
    <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
      {inherited && <label className="text-sm">Apply change to
        <Select className="mt-1" value={editSource ? "source" : "month"} onChange={(event) => {
          const source = event.target.value === "source";
          setEditSource(source);
          setRepeat(source);
          setConfirmRemoval(false);
        }}><option value="month">Only {monthLabel(month)}</option><option value="source">Recurring limit from {monthLabel(sourceMonth)}</option></Select>
      </label>}
      {editor.kind === "category" && <label className="text-sm">Category
        <Select alphabetical className="mt-1" required disabled={!!editor.source} value={categoryId} onChange={(event) => setCategoryId(event.target.value)}>
          <option value="">Choose category</option>{labels.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          {!!editor.source && !labels.some((row) => row.id === categoryId) && <option value={categoryId}>{editor.source.category_name}</option>}
        </Select>
      </label>}
      <label className="text-sm">Limit ({editor.kind === "category" ? editor.source?.currency ?? "EUR" : "EUR"})
        <Input required type="number" min="0.01" step="0.01" className="mt-1" value={amount} onChange={(event) => setAmount(event.target.value)} />
      </label>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={repeat} disabled={inherited && !editSource}
        onChange={(event) => setRepeat(event.target.checked)} /> Repeat monthly starting {monthLabel(editSource ? sourceMonth : month)}</label>
      {(save.isError || remove.isError) && <ErrorNotice error={save.error ?? remove.error} />}
      {confirmRemoval && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-800">
        Remove this {editor.source?.repeat_monthly ? "recurring limit from all months it covers" : "monthly limit"}?
      </p>}
      <div className="flex flex-wrap justify-between gap-2">
        {editor.source && editSource && <Button type="button" variant={confirmRemoval ? "danger" : "ghost"} disabled={busy}
          onClick={() => confirmRemoval ? remove.mutate() : setConfirmRemoval(true)}>{confirmRemoval ? "Confirm deletion" : "Delete limit"}</Button>}
        <Button type="submit" className="ml-auto" disabled={busy || (editor.kind === "category" && !categoryId)}>Save limit</Button>
      </div>
    </form>
  </CommitmentDialog>;
}
