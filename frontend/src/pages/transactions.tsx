import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowDown, ArrowUp, ArrowUpDown, Check, ChevronLeft, ChevronRight, Filter, Search, Split, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/lib/api";
import { Badge, Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import type { Category, SpendingReviewReason, Transaction } from "@/types/finance";
import { cn, formatDate, spendingReviewLabels, titleCase } from "@/lib/utils";

const transactionTypes = [
  "expense",
  "income",
  "transfer",
  "refund",
  "cashback",
  "fee",
  "adjustment",
  "unknown",
];
const statuses = ["booked", "pending", "processing", "reverted", "failed", "unknown"];
const sortColumns = [
  { key: "date", label: "Date" },
  { key: "merchant", label: "Merchant / description" },
  { key: "account", label: "Account" },
  { key: "category", label: "Category" },
  { key: "status", label: "Status" },
  { key: "amount", label: "Amount" },
] as const;
type SortColumn = typeof sortColumns[number]["key"];
type SortDirection = "asc" | "desc";

function categoryPaths(categories: Category[]) {
  const byId = new Map(categories.map((category) => [category.id, category]));
  return new Map(categories.map((category) => {
    const path = [category.name];
    const visited = new Set([category.id]);
    let parent = category.parent_id ? byId.get(category.parent_id) : undefined;
    while (parent && !visited.has(parent.id)) {
      visited.add(parent.id);
      if (parent.parent_id || parent.name !== "Expenses") path.unshift(parent.name);
      parent = parent.parent_id ? byId.get(parent.parent_id) : undefined;
    }
    return [category.id, path];
  }));
}

export function TransactionsPage() {
  const client = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const gap = searchParams.get("classification_gap");
  const classificationGap = gap && Object.hasOwn(spendingReviewLabels, gap)
    ? gap as SpendingReviewReason
    : undefined;
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<{ column: SortColumn; direction: SortDirection }>({ column: "date", direction: "desc" });
  const initialSearch = searchParams.get("search") ?? "";
  const [search, setSearch] = useState(initialSearch);
  const [debouncedSearch, setDebouncedSearch] = useState(initialSearch);
  const [accountId, setAccountId] = useState(searchParams.get("account_id") ?? "");
  const [categoryId, setCategoryId] = useState(searchParams.get("category_id") ?? "");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [needsReview, setNeedsReview] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [detail, setDetail] = useState<Transaction | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search), 250);
    return () => window.clearTimeout(timer);
  }, [search]);
  useEffect(() => setPage(1), [debouncedSearch, accountId, categoryId, type, status, dateFrom, dateTo, needsReview, classificationGap]);

  const filters = { page, page_size: 25, search: debouncedSearch, account_id: accountId, category_id: categoryId, transaction_type: type, status, date_from: dateFrom, date_to: dateTo, needs_review: needsReview || undefined, spending_tree: searchParams.get("spending_tree") === "true" && categoryId === searchParams.get("category_id"), transaction_id: searchParams.get("transaction_id"), classification_gap: classificationGap, sort_by: sort.column, sort_direction: sort.direction };
  const transactions = useQuery({ queryKey: ["transactions", filters], queryFn: () => api.transactions(filters), placeholderData: (previous) => previous });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: api.accounts });
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const paths = useMemo(() => categoryPaths(categories.data ?? []), [categories.data]);
  const categoryOptions = [...paths].map(([id, path]) => <option key={id} value={id}>{path.join(" › ")}</option>);
  const reviewingUnknown = filters.spending_tree &&
    categories.data?.some((category) => category.id === categoryId && category.name === "Uncategorized");
  const displayedCategory = (transaction: Transaction) =>
    (!reviewingUnknown && transaction.category_id ? paths.get(transaction.category_id) : undefined)
    ?? [(!reviewingUnknown && transaction.category_name) || "Uncategorized"];
  const items = transactions.data?.items ?? [];
  const pages = Math.max(1, Math.ceil((transactions.data?.total ?? 0) / (transactions.data?.page_size || 25)));
  const allSelected = items.length > 0 && items.every((item) => selected.includes(item.id));

  const refreshCategories = () => {
    for (const key of ["transactions", "overview", "merchant-classification-queue", "spending-tree"]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  };
  const bulkMutation = useMutation({
    mutationFn: ({ category_id }: { category_id: string }) => api.bulkUpdateTransactions(selected, { category_id }),
    onSuccess: () => { setSelected([]); refreshCategories(); },
  });

  const clearFilters = () => {
    setSearch(""); setAccountId(""); setCategoryId(""); setType(""); setStatus(""); setDateFrom(""); setDateTo(""); setNeedsReview(false);
    if (classificationGap) {
      const next = new URLSearchParams(searchParams);
      next.delete("classification_gap");
      setSearchParams(next, { replace: true });
    }
  };
  const hasFilters = Boolean(search || accountId || categoryId || type || status || dateFrom || dateTo || needsReview || classificationGap);
  const title = classificationGap ? spendingReviewLabels[classificationGap] : reviewingUnknown ? "Uncategorized spending" : "Transactions";

  function changeSort(column: SortColumn) {
    setPage(1);
    setSort((current) => ({
      column,
      direction: current.column === column
        ? current.direction === "asc" ? "desc" : "asc"
        : column === "date" || column === "amount" ? "desc" : "asc",
    }));
  }

  return (
    <div className="page-grid animate-fade-up">
      <PageHeader eyebrow="Ledger" title={title} description={reviewingUnknown || classificationGap ? "Open a transaction to check the statement details and update its category." : "Search, review, categorize, and split activity without changing the original imported record."} actions={<Button variant="outline" onClick={() => setNeedsReview((value) => !value)} className={cn(needsReview && "border-amber-300 bg-amber-50 text-amber-800")}><AlertCircle className="size-4" />Review queue</Button>} />

      <Card className="p-4">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[minmax(220px,1.5fr)_repeat(4,minmax(130px,1fr))]">
          <label className="relative"><span className="sr-only">Search transactions</span><Search className="absolute left-3 top-3 size-4 text-slate-400" /><Input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search merchant or description" className="pl-9" /></label>
          <Select alphabetical aria-label="Filter account" value={accountId} onChange={(event) => setAccountId(event.target.value)}><option value="">All accounts</option>{accounts.data?.map((account) => <option key={account.id} value={account.id}>{account.name}</option>)}</Select>
          <Select alphabetical aria-label="Filter category" value={categoryId} onChange={(event) => setCategoryId(event.target.value)}><option value="">All categories</option>{categoryOptions}</Select>
          <Select alphabetical aria-label="Filter transaction type" value={type} onChange={(event) => setType(event.target.value)}><option value="">All types</option>{transactionTypes.map((item) => <option key={item} value={item}>{titleCase(item)}</option>)}</Select>
          <Select alphabetical aria-label="Filter status" value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option>{statuses.map((item) => <option key={item} value={item}>{titleCase(item)}</option>)}</Select>
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:max-w-xl">
          <label className="text-[11px] font-semibold text-muted-foreground">From<Input className="mt-1" type="date" value={dateFrom} max={dateTo || undefined} onChange={(event) => setDateFrom(event.target.value)} /></label>
          <label className="text-[11px] font-semibold text-muted-foreground">To<Input className="mt-1" type="date" value={dateTo} min={dateFrom || undefined} onChange={(event) => setDateTo(event.target.value)} /></label>
        </div>
        {hasFilters ? <button type="button" onClick={clearFilters} className="mt-3 inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"><X className="size-3" />Clear filters</button> : null}
      </Card>

      {selected.length ? (
        <Card className="flex flex-col gap-3 border-primary/20 bg-secondary/50 p-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm font-semibold text-primary">{selected.length} transaction{selected.length === 1 ? "" : "s"} selected</p>
          <div className="flex flex-wrap items-center gap-2">
            <Select alphabetical aria-label="Set category for selected transactions" className="w-48" defaultValue="" onChange={(event) => event.target.value && bulkMutation.mutate({ category_id: event.target.value })} disabled={bulkMutation.isPending}><option value="" disabled>Set category…</option>{categoryOptions}</Select>
            <Button variant="ghost" size="sm" onClick={() => setSelected([])}>Cancel</Button>
          </div>
        </Card>
      ) : null}

      {transactions.isError ? <ErrorNotice error={transactions.error} /> : null}
      <Card className="overflow-hidden" aria-busy={transactions.isFetching}>
        {transactions.isLoading ? <LoadingBlock label="Loading transactions" /> : items.length ? (
          <>
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[920px] text-left text-sm">
                <thead className="border-b bg-slate-50/80 text-[10px] uppercase tracking-wider text-muted-foreground">
                  <tr>
                    <th scope="col" className="w-12 px-4 py-3"><input type="checkbox" aria-label="Select all on page" checked={allSelected} onChange={() => setSelected(allSelected ? selected.filter((id) => !items.some((item) => item.id === id)) : Array.from(new Set([...selected, ...items.map((item) => item.id)])))} /></th>
                    {sortColumns.map(({ key, label }) => {
                      const active = sort.column === key;
                      const direction = sort.direction === "asc" ? "ascending" : "descending";
                      const Icon = active ? sort.direction === "asc" ? ArrowUp : ArrowDown : ArrowUpDown;
                      return <th key={key} scope="col" aria-sort={active ? direction : undefined} className={key === "amount" ? "px-4 text-right" : "px-3"}>
                        <button type="button" onClick={() => changeSort(key)} className={cn("inline-flex items-center gap-1.5 rounded py-3 text-left font-semibold uppercase tracking-wider hover:text-primary focus-visible:outline focus-visible:outline-primary", active && "text-primary")}>
                          {label}<Icon aria-hidden="true" className={cn("size-3 shrink-0", !active && "opacity-60")} />
                        </button>
                      </th>;
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {items.map((transaction) => {
                    const amount = Number(transaction.amount);
                    const category = displayedCategory(transaction);
                    return (
                      <tr key={transaction.id} className="group cursor-pointer transition hover:bg-slate-50" onClick={() => setDetail(transaction)}>
                        <td className="px-4 py-3" onClick={(event) => event.stopPropagation()}><input type="checkbox" aria-label={`Select ${transaction.description}`} checked={selected.includes(transaction.id)} onChange={() => setSelected((ids) => ids.includes(transaction.id) ? ids.filter((id) => id !== transaction.id) : [...ids, transaction.id])} /></td>
                        <td className="whitespace-nowrap px-3 py-3 text-xs text-muted-foreground">{formatDate(transaction.posting_date)}</td>
                        <td className="max-w-[300px] px-3 py-3"><div className="flex items-center gap-2"><button type="button" className="min-w-0 truncate rounded text-left font-semibold text-slate-800 hover:text-primary focus-visible:outline focus-visible:outline-primary" onClick={(event) => { event.stopPropagation(); setDetail(transaction); }}>{transaction.merchant_name || transaction.description}</button>{transaction.tags?.includes("fully_refunded") ? <Badge tone="info">Refunded</Badge> : transaction.needs_review ? <AlertCircle className="size-3.5 shrink-0 text-amber-600" /> : null}</div><p className="mt-0.5 truncate text-[11px] text-muted-foreground">{transaction.merchant_name ? transaction.description : titleCase(transaction.transaction_type)}</p></td>
                        <td className="px-3 py-3 text-xs text-slate-600">{transaction.account_name}</td>
                        <td className="max-w-56 px-3 py-3">
                          {category.length > 1 && <div className="mb-1 break-words text-[11px] text-muted-foreground">{category.slice(0, -1).join(" › ")}</div>}
                          <Badge>{category.at(-1)}</Badge>
                        </td>
                        <td className="px-3 py-3"><Badge tone={transaction.is_finalized ? "positive" : transaction.status.toLowerCase() === "reverted" ? "negative" : "warning"}>{titleCase(transaction.status)}</Badge></td>
                        <td className={cn("px-4 py-3 text-right font-bold tabular", amount > 0 && transaction.transaction_type !== "transfer" ? "text-emerald-700" : "text-slate-800", !transaction.is_finalized && "text-slate-400 line-through")}><Money value={amount} currency={transaction.currency} /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="flex items-center gap-2 border-b bg-slate-50/80 px-4 py-2 md:hidden">
              <Select alphabetical aria-label="Sort transactions by" className="min-w-0 flex-1" value={sort.column} onChange={(event) => changeSort(event.target.value as SortColumn)}>
                {sortColumns.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
              </Select>
              <Button type="button" variant="outline" aria-label={sort.direction === "asc" ? "Sort descending" : "Sort ascending"} onClick={() => changeSort(sort.column)}>
                {sort.direction === "asc" ? <ArrowUp aria-hidden="true" className="size-4" /> : <ArrowDown aria-hidden="true" className="size-4" />}
              </Button>
            </div>
            <div className="divide-y md:hidden">
              {items.map((transaction) => <button key={transaction.id} type="button" onClick={() => setDetail(transaction)} className="flex w-full items-center justify-between gap-3 p-4 text-left"><div className="min-w-0"><p className="truncate text-sm font-semibold text-slate-800">{transaction.merchant_name || transaction.description}</p><p className="mt-1 break-words text-[11px] text-muted-foreground">{formatDate(transaction.posting_date)} · {displayedCategory(transaction).join(" › ")}</p></div><Money value={transaction.amount} currency={transaction.currency} className="shrink-0 text-sm font-bold" /></button>)}
            </div>
            <div className="flex items-center justify-between border-t bg-slate-50/60 px-4 py-3 text-xs text-muted-foreground"><span>{transactions.data?.total ?? 0} records</span><div className="flex items-center gap-2"><Button variant="outline" size="icon" className="size-8" disabled={page <= 1} onClick={() => setPage((value) => value - 1)} aria-label="Previous page"><ChevronLeft className="size-4" /></Button><span className="tabular">{page} / {pages}</span><Button variant="outline" size="icon" className="size-8" disabled={page >= pages} onClick={() => setPage((value) => value + 1)} aria-label="Next page"><ChevronRight className="size-4" /></Button></div></div>
          </>
        ) : <div className="p-4"><EmptyState title="No matching transactions" description={hasFilters ? "Try removing one or more filters." : "Import a statement to populate your ledger."} icon={<Filter className="size-5" />} /></div>}
      </Card>

      {detail ? <TransactionDrawer key={detail.id} transaction={detail} categoryOptions={categoryOptions} onClose={() => setDetail(null)} onSaved={(updated) => { setDetail(updated); refreshCategories(); }} /> : null}
    </div>
  );
}

function TransactionDrawer({ transaction, categoryOptions, onClose, onSaved }: { transaction: Transaction; categoryOptions: ReactNode; onClose: () => void; onSaved: (transaction: Transaction) => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const splitId = useId();
  const [categoryId, setCategoryId] = useState(transaction.category_id ?? "");
  const [transactionType, setTransactionType] = useState(transaction.transaction_type);
  const [rememberCategory, setRememberCategory] = useState(false);
  const [userNote, setUserNote] = useState(transaction.user_note ?? "");
  const [splitOpen, setSplitOpen] = useState(false);
  const [splitRows, setSplitRows] = useState([{ category_id: "", amount: "" }, { category_id: "", amount: "" }]);
  const marketplace = transaction.merchant_profile?.multi_category;
  const refunded = transaction.tags?.includes("fully_refunded");

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const previousFocus = document.activeElement;
    const root = document.documentElement;
    const overflow = root.style.overflow;
    dialog.showModal();
    root.style.overflow = "hidden";
    dialog.querySelector<HTMLButtonElement>("[data-dialog-close]")?.focus({ preventScroll: true });
    return () => {
      dialog.close();
      root.style.overflow = overflow;
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) {
        previousFocus.focus({ preventScroll: true });
      }
    };
  }, []);

  const update = useMutation({
    mutationFn: () => api.updateTransaction(transaction.id, {
      sync_version: transaction.sync_version,
      category_id: categoryId || null,
      transaction_type: transactionType,
      needs_review: false,
      remember_category: !marketplace && rememberCategory && Boolean(categoryId),
      user_note: userNote || null,
    }),
    onSuccess: (updated) => onSaved({...transaction, ...updated}),
  });
  const split = useMutation({
    mutationFn: () => api.splitTransaction(transaction.id, splitRows),
    onSuccess: (value) => { onSaved(value); setSplitOpen(false); },
  });
  const busy = update.isPending || split.isPending;
  const error = splitOpen ? split.error : update.error;
  const sourceDetails = [
    ["Source description", transaction.description],
    ["Counterparty", transaction.counterparty],
    ["Ultimate creditor", transaction.ultimate_creditor],
    ["Transaction date", transaction.transaction_date ? formatDate(transaction.transaction_date) : null],
    ["Reference", transaction.id],
  ];

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
      onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}
      className="fixed inset-0 m-auto max-h-none w-[calc(100%_-_1rem)] max-w-2xl overflow-hidden rounded-2xl border bg-white p-0 text-slate-900 shadow-2xl backdrop:bg-slate-950/50 sm:w-[calc(100%_-_2rem)] sm:rounded-3xl"
    >
      <div className="flex max-h-[calc(100dvh_-_1rem)] min-w-0 flex-col sm:max-h-[min(90dvh,52rem)]">
        <header className="shrink-0 border-b bg-secondary/60 px-4 py-3 sm:px-6 sm:py-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <time dateTime={transaction.posting_date}>{formatDate(transaction.posting_date)}</time>
                {transaction.account_name && <span className="min-w-0 break-words">{transaction.account_name}</span>}
                <Badge tone={refunded ? "info" : transaction.is_finalized ? "positive" : "warning"}>
                  {refunded ? "Refunded" : titleCase(transaction.status)}
                </Badge>
              </div>
              <h2 id={titleId} className="mt-1.5 line-clamp-2 break-words font-display text-lg font-bold leading-tight sm:text-xl">
                {transaction.merchant_name || transaction.description}
              </h2>
            </div>
            <Button data-dialog-close variant="ghost" size="icon" className="size-8 shrink-0" disabled={busy}
              aria-label="Close transaction details" onClick={onClose}><X className="size-4" /></Button>
          </div>
          <Money value={transaction.amount} currency={transaction.currency} className="mt-2 block text-xl font-extrabold tabular-nums sm:text-2xl" />
        </header>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6">
          {refunded && <p className="rounded-xl bg-sky-50 px-3 py-2 text-xs text-sky-800">This purchase contributes zero net spending.</p>}
          {splitOpen ? (
            <section id={splitId} className="space-y-3">
              <h3 className="text-sm font-bold">Split across categories</h3>
              <p className="text-xs text-muted-foreground">Allocate the full amount across at least two categories.</p>
              {splitRows.map((row, index) => (
                <div key={index} className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_8rem]">
                  <Select alphabetical aria-label={`Split ${index + 1} category`} value={row.category_id}
                    onChange={(event) => setSplitRows((rows) => rows.map((item, rowIndex) => rowIndex === index ? { ...item, category_id: event.target.value } : item))}>
                    <option value="">Choose category</option>{categoryOptions}
                  </Select>
                  <Input aria-label={`Split ${index + 1} amount`} type="number" min="0.01" step="0.01" placeholder="Amount"
                    value={row.amount} onChange={(event) => setSplitRows((rows) => rows.map((item, rowIndex) => rowIndex === index ? { ...item, amount: event.target.value } : item))} />
                </div>
              ))}
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <button type="button" className="font-semibold text-primary" onClick={() => setSplitRows((rows) => [...rows, { category_id: "", amount: "" }])}>Add another category</button>
                <span className="text-muted-foreground">Allocated <Money value={splitRows.reduce((sum, row) => sum + Number(row.amount || 0), 0)} currency={transaction.currency} /></span>
              </div>
            </section>
          ) : (
            <section className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-bold">Classification</h3>
                {transaction.classification_confidence != null && <Badge>
                  {Math.round(Number(transaction.classification_confidence) * 100)}% confidence
                </Badge>}
              </div>
              {transaction.classification_explanation && <p className="rounded-xl border bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-700">
                {transaction.classification_explanation}
                {transaction.classification_source && <span className="mt-1 block text-muted-foreground">
                  {titleCase(transaction.classification_source)}
                </span>}
              </p>}
              <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                <label className="min-w-0 text-xs font-semibold text-slate-600">Category
                  <Select alphabetical className="mt-1.5" value={categoryId} onChange={(event) => setCategoryId(event.target.value)}>
                    <option value="">Uncategorized</option>{categoryOptions}
                  </Select>
                </label>
                <label className="min-w-0 text-xs font-semibold text-slate-600">Type
                  <Select alphabetical className="mt-1.5" value={transactionType} onChange={(event) => setTransactionType(event.target.value)}>
                    {transactionTypes.map((item) => <option key={item} value={item}>{titleCase(item)}</option>)}
                  </Select>
                </label>
              </div>
              <label className="block text-xs font-semibold text-slate-600">Purchase note
                <textarea className="mt-1.5 block min-h-16 w-full resize-y rounded-xl border bg-white px-3 py-2 text-sm font-normal text-slate-800 outline-none focus:border-primary focus:ring-2 focus:ring-primary/10"
                  value={userNote} maxLength={2000} onChange={(event) => setUserNote(event.target.value)} />
              </label>
              {marketplace ? <p className="text-xs text-amber-800">Marketplace categories apply per transaction.</p>
                : <label className="flex items-start gap-2 text-xs leading-5 text-slate-600">
                  <input className="mt-1" type="checkbox" checked={rememberCategory} disabled={!categoryId}
                    onChange={(event) => setRememberCategory(event.target.checked)} />
                  Remember this category for future purchases from this merchant
                </label>}
            </section>
          )}

          <details className="rounded-xl border">
            <summary className="cursor-pointer rounded-xl px-3 py-2.5 text-sm font-semibold">Statement details</summary>
            <dl className="grid gap-2 border-t px-3 py-2.5 text-xs sm:grid-cols-[8rem_minmax(0,1fr)]">
              {sourceDetails.map(([label, value]) => value && (
                <div key={label} className="contents">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="mb-1 break-words text-slate-800 sm:mb-0">{value}</dd>
                </div>
              ))}
              {transaction.merchant_profile?.description && <>
                <dt className="text-muted-foreground">About this merchant</dt>
                <dd className="break-words">{transaction.merchant_profile.description}
                  {transaction.merchant_profile.website && <a className="ml-2 font-semibold text-primary hover:underline"
                    href={transaction.merchant_profile.website} target="_blank" rel="noreferrer">Website</a>}
                </dd>
              </>}
            </dl>
          </details>
        </div>

        <footer className="shrink-0 space-y-2 border-t bg-white px-4 py-2.5 sm:px-6">
          {error && <p role="alert" className="break-words text-xs text-red-700">{error.message}</p>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button variant="ghost" size="sm" disabled={busy} aria-expanded={splitOpen} aria-controls={splitOpen ? splitId : undefined}
              onClick={() => setSplitOpen((value) => !value)}>
              <Split className="size-4" />{splitOpen ? "Back to classification" : "Split transaction"}
            </Button>
            {splitOpen ? (
              <Button size="sm" disabled={busy || splitRows.some((row) => !row.category_id || Number(row.amount) <= 0)}
                onClick={() => split.mutate()}>{split.isPending ? "Saving…" : "Save split"}</Button>
            ) : (
              <Button size="sm" disabled={busy} onClick={() => update.mutate()}><Check className="size-4" />{update.isPending ? "Saving…" : "Save classification"}</Button>
            )}
          </div>
        </footer>
      </div>
    </dialog>
  );
}

