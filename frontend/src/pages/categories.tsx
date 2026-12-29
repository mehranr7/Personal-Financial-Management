import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightLeft, BarChart3, ChevronRight, LoaderCircle, Pencil, Plus, ReceiptText, Tags, Trash2, WandSparkles, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { Badge, Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, spendingReviewLabels, titleCase } from "@/lib/utils";
import type { Category, CategoryRule, LocalMLStatus, MerchantClassificationQueue } from "@/types/finance";

type CategoryDraft = Partial<Category>;

export function CategoriesPage() {
  const queryClient = useQueryClient();
  const categories = useQuery({ queryKey: ["categories"], queryFn: api.categories });
  const spendingTree = useQuery({ queryKey: ["spending-tree"], queryFn: api.spendingTree });
  const rules = useQuery({ queryKey: ["category-rules"], queryFn: api.categoryRules });
  const merchantQueue = useQuery({ queryKey: ["merchant-classification-queue"], queryFn: api.merchantClassificationQueue });
  const localML = useQuery({ queryKey: ["local-ml-status"], queryFn: api.localMLStatus });
  const [editing, setEditing] = useState<CategoryDraft | null>(null);
  const [mergeSource, setMergeSource] = useState<Category | null>(null);
  const [ruleOpen, setRuleOpen] = useState(false);
  const [classificationResult, setClassificationResult] = useState<string | null>(null);
  const [selectedMerchant, setSelectedMerchant] = useState<MerchantClassificationQueue["items"][number] | null>(null);
  const [selectedSuggestion, setSelectedSuggestion] = useState<LocalMLStatus["suggestion_groups"][number] | null>(null);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["categories"] });
    void queryClient.invalidateQueries({ queryKey: ["spending-tree"] });
    void queryClient.invalidateQueries({ queryKey: ["category-rules"] });
    void queryClient.invalidateQueries({ queryKey: ["transactions"] });
    void queryClient.invalidateQueries({ queryKey: ["merchant-classification-queue"] });
  };
  const saveCategory = useMutation({
    mutationFn: (value: CategoryDraft) =>
      value.id ? api.updateCategory(value.id, value) : api.createCategory(value),
    onSuccess: () => {
      setEditing(null);
      refresh();
    },
  });
  const merge = useMutation({
    mutationFn: ({ source, target }: { source: string; target: string }) =>
      api.mergeCategory(source, target),
    onSuccess: () => {
      setMergeSource(null);
      refresh();
    },
  });
  const saveRule = useMutation({
    mutationFn: api.createCategoryRule,
    onSuccess: () => {
      setRuleOpen(false);
      refresh();
    },
  });
  const updateRule = useMutation({
    mutationFn: ({ id, values }: { id: string; values: Partial<CategoryRule> }) =>
      api.updateCategoryRule(id, values),
    onSuccess: refresh,
  });
  const removeRule = useMutation({ mutationFn: api.deleteCategoryRule, onSuccess: refresh });
  const reclassify = useMutation({
    mutationFn: () => api.reclassifyTransactions(),
    onSuccess: (result) => {
      setClassificationResult(
        `${result.updated} reviewed · ${result.resolved} resolved · ${result.still_review} still need input`,
      );
      refresh();
    },
  });
  const classifyLocally = useMutation({
    mutationFn: api.classifyWithLocalModel,
    onMutate: () => setClassificationResult(null),
    onSuccess: (result) => {
      setClassificationResult([
        `${result.reviewed} reviewed`,
        `${result.changed} categories updated`,
        result.learned && `${result.learned} matched your past corrections`,
        result.model_predictions === 0 ? "Used bank evidence and saved preferences without model predictions" : `${result.student_refined} refined by the model`,
        `${result.new_subcategories} new subcategories`,
        `${result.unclassified} without a category`,
        result.legacy_categories > 0 && `${result.legacy_categories} with legacy labels to review`,
      ].filter(Boolean).join(" · "));
      refresh();
      for (const key of ["local-ml-status", "monthly-plan", "overview", "analytics", "category-insights"]) {
        void queryClient.invalidateQueries({ queryKey: [key] });
      }
    },
  });
  const assignMerchant = useMutation({
    mutationFn: ({ merchantId, categoryId }: { merchantId: string; categoryId: string }) =>
      api.assignMerchantCategory(merchantId, categoryId),
    onSuccess: refresh,
  });

  const categoryList = categories.data ?? [];
  const [showEmpty, setShowEmpty] = useState(false);
  const spendingCategories = spendingTree.data?.categories;
  const children = useMemo(() => {
    const result = new Map<string | null, Category[]>();
    for (const category of spendingCategories ?? []) {
      if (!showEmpty && category.transaction_count === 0) continue;
      const key = category.parent_id ?? null;
      result.set(key, [...(result.get(key) ?? []), category]);
    }
    return result;
  }, [spendingCategories, showEmpty]);
  const divisions = children.get(null) ?? [];
  const decisions = merchantQueue.data?.category_reviews ?? [];
  const decide = useMutation({
    mutationFn: api.decideCategory,
    onSuccess: () => queryClient.invalidateQueries(),
    onError: refresh,
  });

  return (
    <div className="page-grid animate-fade-up">
      <PageHeader
        eyebrow="Classification"
        title="Categories & rules"
        description="Shape the category tree and keep automatic classification transparent and editable."
        actions={
          <div className="flex flex-wrap gap-2">
            {localML.data?.mode !== "legacy" && <Button onClick={() => classifyLocally.mutate()} disabled={classifyLocally.isPending}>
              {classifyLocally.isPending ? <LoaderCircle className="size-4 animate-spin" /> : <WandSparkles className="size-4" />}
              {classifyLocally.isPending ? "Classifying locally…" : "Run local classification"}
            </Button>}
            {localML.data?.mode === "legacy" ? <Button variant="outline" onClick={() => reclassify.mutate()} disabled={reclassify.isPending}>
              <WandSparkles className="size-4" />{reclassify.isPending ? "Classifying…" : "Classify review queue"}
            </Button> : null}
            <Button variant="outline" onClick={() => setRuleOpen(true)}>
              <WandSparkles className="size-4" />New rule
            </Button>
            <Button variant="outline" onClick={() => setEditing({ color: "#64748b", is_income: false })}>
              <Plus className="size-4" />New category
            </Button>
          </div>
        }
      />
      {categories.isError ? <ErrorNotice error={categories.error} /> : null}
      {rules.isError ? <ErrorNotice error={rules.error} /> : null}
      {merchantQueue.isError ? <ErrorNotice error={merchantQueue.error} /> : null}
      {reclassify.isError ? <ErrorNotice error={reclassify.error} /> : null}
      {classifyLocally.isPending && <p role="status" className="text-sm text-muted-foreground">Checking existing expenses and applying supported subcategories. The first run may take a moment.</p>}
      {classifyLocally.isError && <ErrorNotice error={classifyLocally.error} title="Couldn’t run local classification" />}
      {classificationResult ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800">{classificationResult}</div> : null}
      {decisions.length > 0 && <Card className="overflow-hidden">
        <details>
          <summary className="cursor-pointer bg-slate-50 p-4 font-semibold text-primary">Category checks · {decisions.length}</summary>
          <p className="p-3 text-sm text-muted-foreground">Apply changes the category for one payment. Keep dismisses the suggestion.</p>
          {decide.isError && <ErrorNotice error={decide.error} />}
          <div className="max-h-96 divide-y overflow-y-auto">{decisions.map(item =>
            <div className="grid gap-3 px-5 py-4 md:grid-cols-[minmax(0,1fr)_auto] md:items-center" key={item.id}>
              <div className="min-w-0 text-sm">
                <div className="flex items-center gap-2">
                  <Link className="truncate font-semibold text-primary hover:underline" to={`/transactions?transaction_id=${item.id}`}>{item.merchant}</Link>
                  <span className="shrink-0 text-xs text-muted-foreground">{formatDate(item.date)}</span>
                </div>
                <p className="my-1">{item.current.join(" › ") || "Uncategorized"}{item.manual && " (manual)"} → <strong>{item.suggested.join(" › ")}</strong></p>
                <p className="text-xs text-muted-foreground">{item.reason}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className="mr-auto pr-2 font-semibold"><Money value={item.amount} currency={item.currency} /></span>
                <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => decide.mutate({ ...item, apply: false })}>Keep</Button>
                <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ ...item, apply: true })}>Apply</Button>
              </div>
            </div>)}</div>
        </details>
      </Card>}

      <Card className="overflow-hidden">
        <div className="border-b px-5 py-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="section-title">Category breakdown</h2>
            <Link to="/monthly-plan" className="text-sm font-semibold text-primary hover:underline">View a specific month</Link>
          </div>
          {spendingTree.data && <p className="mt-2 text-lg font-semibold">Total net spending <Money value={spendingTree.data.total} currency="EUR" /></p>}
          <p className="mt-1 text-sm text-muted-foreground">All recorded months in EUR. Counts include subcategories.</p>
          {Number(spendingTree.data?.unallocated_credits) > 0 && <p className="mt-2 text-sm text-muted-foreground">Unallocated credits deducted from the total <Money value={spendingTree.data?.unallocated_credits} /></p>}
          <label className="mt-3 inline-flex items-center gap-2 text-sm">
            <input type="checkbox" checked={showEmpty} onChange={(event) => setShowEmpty(event.target.checked)} />
            Show empty categories
          </label>
        </div>
        {spendingTree.isLoading ? <div className="p-5"><LoadingBlock /></div> : null}
        {spendingTree.isError && <ErrorNotice error={spendingTree.error} />}
        {divisions.length > 0 && (
          <div className="divide-y">
            {divisions.map((category) => (
              <CategoryTree key={category.id} category={category} childrenMap={children} onEdit={setEditing} onMerge={setMergeSource} />
            ))}
          </div>
        )}
      </Card>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div><p className="eyebrow">Private local intelligence</p><h2 className="section-title mt-1">Automatic ML classification</h2><p className="mt-1 text-xs text-muted-foreground">All transaction text stays on this computer. Click any suggestion to inspect its transactions.</p></div>
          {localML.data?.metrics.decisions ? <div className="flex flex-wrap gap-2"><Badge tone="positive">{localML.data.metrics.coverage?.categorized_transactions ?? 0} categorized</Badge><Badge tone="warning">{localML.data.metrics.coverage?.uncategorized_transactions ?? 0} uncategorized</Badge></div> : null}
        </div>
        {localML.isLoading ? <div className="p-5"><LoadingBlock /></div> : null}
        {localML.isError ? <div className="p-5"><ErrorNotice error={localML.error} /></div> : null}
        {localML.data?.suggestion_groups.length ? <div className="divide-y">{localML.data.suggestion_groups.map((group) => <button type="button" key={group.id} onClick={() => setSelectedSuggestion(group)} className="grid w-full gap-2 px-5 py-4 text-left transition hover:bg-slate-50 sm:grid-cols-[minmax(0,1fr)_auto_auto] sm:items-center"><div className="min-w-0"><p className="truncate text-sm font-semibold text-slate-800">{group.path.join(" › ") || group.category}</p><p className="mt-1 truncate text-[11px] text-muted-foreground">{group.explanation || "Local model suggestion"}</p></div><span className="text-xs text-muted-foreground">{group.transactions.length} transaction{group.transactions.length === 1 ? "" : "s"}</span><Badge tone={group.confidence >= .9 ? "positive" : "warning"}>{Math.round(group.confidence * 100)}%</Badge></button>)}</div> : localML.data ? <div className="p-5"><EmptyState title="No pending ML suggestions" description="High-confidence results were applied automatically; ambiguous transactions remain unknown." icon={<WandSparkles className="size-5" />} /></div> : null}
      </Card>

      <section>
        <Card className="overflow-hidden">
          <div className="border-b px-5 py-4">
            <p className="eyebrow">Automatic classification</p>
            <h2 className="section-title mt-1">Category rules</h2>
          </div>
          {rules.data?.length ? (
            <div className="divide-y">
              {rules.data.map((rule) => (
                <div key={rule.id} className="flex items-start gap-3 px-5 py-4">
                  <button
                    type="button"
                    className={`mt-0.5 h-5 w-9 rounded-full p-0.5 transition ${rule.enabled ? "bg-primary" : "bg-slate-300"}`}
                    aria-label={`${rule.enabled ? "Disable" : "Enable"} ${rule.name}`}
                    onClick={() => updateRule.mutate({ id: rule.id, values: { enabled: !rule.enabled } })}
                  >
                    <span className={`block size-4 rounded-full bg-white transition ${rule.enabled ? "translate-x-4" : "translate-x-0"}`} />
                  </button>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-slate-800">{rule.name}</p>
                    <p className="mt-1 text-[11px] leading-5 text-muted-foreground">
                      {rule.match_field} {rule.is_regex ? "matches regex" : "contains"} “{rule.pattern}” → {rule.category_name}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="text-slate-400 hover:text-red-600"
                    aria-label={`Delete ${rule.name}`}
                    onClick={() => removeRule.mutate(rule.id)}
                  >
                    <Trash2 className="size-4" />
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No category rules" description="Add a rule or remember a manual correction from a transaction." icon={<WandSparkles className="size-5" />} />
          )}
        </Card>
      </section>

      {localML.data?.mode !== "legacy" && Boolean(merchantQueue.data?.review_groups?.length) && (
        <Card className="overflow-hidden">
          <h2 className="section-title border-b px-5 py-4">Spending to review</h2>
          <div className="divide-y">
            {merchantQueue.data?.review_groups.map(({ reason, transaction_count }) => (
              <Link key={reason} to={`/transactions?classification_gap=${reason}`}
                className="flex items-center justify-between gap-4 px-5 py-3 text-sm transition hover:bg-slate-50">
                <span className="font-medium">{spendingReviewLabels[reason]}</span>
                <span className="inline-flex items-center gap-2 text-muted-foreground">
                  <span className="tabular-nums">{transaction_count}</span>
                  <ChevronRight className="size-4" aria-hidden="true" />
                </span>
              </Link>
            ))}
          </div>
        </Card>
      )}

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-4 border-b px-5 py-4 sm:flex-row sm:items-end sm:justify-between">
          <div><p className="eyebrow">Active learning</p><h2 className="section-title mt-1">Teach the highest-impact merchants</h2><p className="mt-1 max-w-2xl text-xs leading-5 text-muted-foreground">One choice updates matching history and becomes the default for future imports. Manual exceptions and split transactions are preserved.</p></div>
          {merchantQueue.data ? <div className="min-w-56"><div className="flex justify-between text-[10px] font-bold uppercase tracking-wider text-muted-foreground"><span>Category coverage</span><span>{merchantQueue.data.summary.coverage_percent.toFixed(1)}%</span></div><div className="mt-2 h-2 rounded-full bg-slate-100"><div className="h-full rounded-full bg-primary" style={{ width: `${Math.min(100, merchantQueue.data.summary.coverage_percent)}%` }} /></div><p className="mt-1 text-[10px] text-muted-foreground">{merchantQueue.data.summary.high_confidence} high confidence · {merchantQueue.data.summary.needs_review} need review</p></div> : null}
        </div>
        {merchantQueue.data?.items.length ? <div className="divide-y">{merchantQueue.data.items.map((item) => <MerchantLearningRow key={item.merchant_id} item={item} categories={categoryList.filter((category) => category.name !== "Uncategorized")} saving={assignMerchant.isPending && assignMerchant.variables?.merchantId === item.merchant_id} onOpen={() => setSelectedMerchant(item)} onAssign={(categoryId) => assignMerchant.mutate({ merchantId: item.merchant_id, categoryId })} />)}</div> : <div className="p-4"><EmptyState title="Merchant queue is clear" description="New ambiguous merchants will appear here after future imports." icon={<WandSparkles className="size-5" />} /></div>}
      </Card>

      {selectedMerchant ? <MerchantTransactionsDialog item={selectedMerchant} onClose={() => setSelectedMerchant(null)} /> : null}
      {selectedSuggestion ? <MLSuggestionDialog group={selectedSuggestion} onClose={() => setSelectedSuggestion(null)} /> : null}

      {editing ? (
        <CategoryDialog
          category={editing}
          categories={categoryList}
          error={saveCategory.error}
          saving={saveCategory.isPending}
          onClose={() => setEditing(null)}
          onSave={(value) => saveCategory.mutate(value)}
        />
      ) : null}
      {mergeSource ? (
        <MergeDialog
          source={mergeSource}
          categories={categoryList}
          error={merge.error}
          saving={merge.isPending}
          onClose={() => setMergeSource(null)}
          onMerge={(target) => merge.mutate({ source: mergeSource.id, target })}
        />
      ) : null}
      {ruleOpen ? (
        <RuleDialog
          categories={categoryList}
          error={saveRule.error}
          saving={saveRule.isPending}
          onClose={() => setRuleOpen(false)}
          onSave={(value) => saveRule.mutate(value)}
        />
      ) : null}
    </div>
  );
}

function CategoryTree({ category, childrenMap, onEdit, onMerge }: { category: Category; childrenMap: Map<string | null, Category[]>; onEdit: (category: Category) => void; onMerge: (category: Category) => void }) {
  const [expanded, setExpanded] = useState(category.name === "Expenses" && !category.parent_id);
  const children = childrenMap.get(category.id) ?? [];
  const branchId = `category-children-${category.id}`;

  return (
    <div>
      <CategoryRow category={category} onEdit={() => onEdit(category)} onMerge={() => onMerge(category)}
        disclosure={children.length > 0 ? (
          <button type="button" className="grid size-7 shrink-0 place-items-center rounded hover:bg-slate-100"
            aria-expanded={expanded} aria-controls={branchId}
            aria-label={`${expanded ? "Collapse" : "Expand"} ${category.name}`}
            onClick={() => setExpanded((value) => !value)}>
            <ChevronRight className={`size-4 transition-transform ${expanded ? "rotate-90" : ""}`} />
          </button>
        ) : <span className="size-7 shrink-0" />} />
      {children.length > 0 && (
        <div id={branchId} hidden={!expanded}>
          {children.map((child) => (
            <div key={child.id} className="border-t bg-slate-50/50 pl-2 sm:pl-5">
              <CategoryTree category={child} childrenMap={childrenMap} onEdit={onEdit} onMerge={onMerge} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function MLSuggestionDialog({ group, onClose }: { group: LocalMLStatus["suggestion_groups"][number]; onClose: () => void }) {
  return <DialogShell title={group.path.join(" › ") || group.category} onClose={onClose}><div className="mb-4 flex items-center justify-between gap-3"><p className="text-xs leading-5 text-muted-foreground">{group.explanation}</p><Badge tone={group.confidence >= .9 ? "positive" : "warning"}>{Math.round(group.confidence * 100)}%</Badge></div><div className="max-h-[55vh] divide-y overflow-y-auto rounded-xl border">{group.transactions.map((transaction) => <Link key={transaction.id} to={`/transactions?search=${encodeURIComponent(transaction.description)}`} onClick={onClose} className="grid gap-1 px-4 py-3 transition hover:bg-slate-50 sm:grid-cols-[90px_minmax(0,1fr)_auto] sm:items-center"><span className="text-[11px] text-muted-foreground">{formatDate(transaction.date)}</span><span className="min-w-0"><span className="block truncate text-xs font-semibold text-slate-800">{transaction.counterparty || transaction.description}</span><span className="block truncate text-[10px] text-muted-foreground">{transaction.description}</span></span><Money value={transaction.amount} currency={transaction.currency} className="text-xs font-bold" /></Link>)}</div></DialogShell>;
}

function MerchantLearningRow({ item, categories, saving, onOpen, onAssign }: { item: MerchantClassificationQueue["items"][number]; categories: Category[]; saving: boolean; onOpen: () => void; onAssign: (categoryId: string) => void }) {
  const [categoryId, setCategoryId] = useState("");
  return <div role="button" tabIndex={0} onClick={onOpen} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") onOpen(); }} className="group grid cursor-pointer gap-3 px-5 py-4 transition hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary lg:grid-cols-[minmax(0,1fr)_auto_240px_auto] lg:items-center"><div className="min-w-0"><div className="flex items-center gap-2"><p className="truncate text-sm font-semibold text-slate-800">{item.merchant}</p>{item.multi_category ? <span className="rounded-md bg-amber-50 px-1.5 py-0.5 text-[9px] font-bold uppercase text-amber-700">Item-level review</span> : null}<ChevronRight className="size-3.5 shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-primary" /></div><p className="mt-0.5 truncate text-[10px] text-muted-foreground">{item.example}</p></div><div className="text-left lg:text-right"><Money value={item.total_amount} currency={item.currency} className="text-sm font-bold" /><p className="text-[10px] text-muted-foreground">{item.transaction_count} transaction{item.transaction_count === 1 ? "" : "s"} · click to view</p></div>{item.multi_category ? <><div className="text-xs leading-5 text-muted-foreground">This merchant covers different purchase types.</div><Link onClick={(event) => event.stopPropagation()} to={`/transactions?search=${encodeURIComponent(item.merchant)}`} className="inline-flex h-9 items-center justify-center rounded-xl bg-primary px-3 text-xs font-semibold text-white">Review individually</Link></> : <><Select alphabetical onClick={(event) => event.stopPropagation()} aria-label={`Category for ${item.merchant}`} value={categoryId} onChange={(event) => setCategoryId(event.target.value)}><option value="">Choose category</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</Select><Button size="sm" disabled={!categoryId || saving} onClick={(event) => { event.stopPropagation(); onAssign(categoryId); }}>{saving ? "Applying…" : "Apply to all"}</Button></>}</div>;
}

function MerchantTransactionsDialog({ item, onClose }: { item: MerchantClassificationQueue["items"][number]; onClose: () => void }) {
  const transactions = useQuery({ queryKey: ["merchant-transactions", item.merchant_id], queryFn: () => api.transactions({ merchant_id: item.merchant_id, page_size: 200 }) });
  return <div className="fixed inset-0 z-50 flex items-center justify-center p-4"><button className="absolute inset-0 bg-slate-950/45 backdrop-blur-sm" onClick={onClose} aria-label="Close transaction list" /><Card className="relative flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden" role="dialog" aria-modal="true" aria-labelledby="merchant-transactions-title"><div className="flex items-start justify-between gap-4 border-b px-5 py-4"><div className="min-w-0"><p className="eyebrow">Grouped transactions</p><h2 id="merchant-transactions-title" className="section-title mt-1 truncate">{item.merchant}</h2><p className="mt-1 text-xs text-muted-foreground">{transactions.data?.total ?? item.transaction_count} matching transaction{(transactions.data?.total ?? item.transaction_count) === 1 ? "" : "s"}</p></div><Button variant="ghost" size="icon" onClick={onClose}><X className="size-5" /></Button></div><div className="overflow-y-auto">{transactions.isLoading ? <div className="p-5"><LoadingBlock label="Loading transactions" /></div> : transactions.isError ? <div className="p-5"><ErrorNotice error={transactions.error} /></div> : transactions.data?.items.length ? <div className="divide-y">{transactions.data.items.map((transaction) => <Link key={transaction.id} to={`/transactions?search=${encodeURIComponent(transaction.description)}`} className="grid gap-2 px-5 py-4 transition hover:bg-slate-50 sm:grid-cols-[110px_minmax(0,1fr)_auto] sm:items-center" onClick={onClose}><div className="text-xs text-muted-foreground">{formatDate(transaction.posting_date, false)}</div><div className="min-w-0"><div className="flex items-center gap-2"><p className="truncate text-sm font-semibold text-slate-800">{transaction.description}</p>{transaction.needs_review ? <Badge tone="warning">Review</Badge> : null}</div><p className="mt-1 truncate text-[10px] text-muted-foreground">{transaction.account_name || "Account"} · {transaction.category_name || "Uncategorized"} · {titleCase(transaction.status)}</p></div><Money value={transaction.amount} currency={transaction.currency} className="text-sm font-bold text-slate-800 sm:text-right" /></Link>)}</div> : <div className="p-5"><EmptyState title="No transactions found" description="This group no longer has matching transactions." icon={<ReceiptText className="size-5" />} /></div>}</div>{transactions.data && transactions.data.total > transactions.data.items.length ? <div className="border-t bg-slate-50 px-5 py-3 text-xs text-muted-foreground">Showing the newest {transactions.data.items.length} of {transactions.data.total} transactions.</div> : null}</Card></div>;
}

function CategoryRow({ category, onEdit, onMerge, disclosure }: { category: Category; onEdit: () => void; onMerge: () => void; disclosure: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2 px-2 py-2.5 hover:bg-slate-50 sm:gap-3 sm:px-5">
      {disclosure}
      <span className="size-3 rounded-full" style={{ backgroundColor: category.color ?? "#64748b" }} />
      <Link className="grid min-w-0 flex-1 items-center gap-x-4 gap-y-1 rounded-sm py-1 hover:text-primary focus-visible:outline-primary sm:grid-cols-[minmax(0,1fr)_8rem_8rem]" to={`/transactions?category_id=${encodeURIComponent(category.id)}&spending_tree=true`}>
        <span className="break-words text-sm font-semibold">{category.name}</span>
        <span className="text-xs tabular-nums text-muted-foreground sm:text-right">
          {category.transaction_count == null ? "—" : `${category.transaction_count} ${category.transaction_count === 1 ? "transaction" : "transactions"}`}
        </span>
        <span className="text-sm font-semibold tabular-nums sm:text-right">
          {category.net_spending_eur == null ? "—" : Number(category.net_spending_eur) < 0 ? (
            <><Money value={Math.abs(Number(category.net_spending_eur))} currency="EUR" /> <span className="text-xs text-muted-foreground">net credit</span></>
          ) : <Money value={category.net_spending_eur} currency="EUR" />}
        </span>
      </Link>
      <Link className="text-slate-400 hover:text-primary" to={`/categories/${category.id}`} aria-label={`Explore ${category.name}`}><BarChart3 className="size-3.5" /></Link>
      <button className="text-slate-400 hover:text-slate-700" onClick={onEdit} aria-label={`Edit ${category.name}`}><Pencil className="size-3.5" /></button>
      <button className="text-slate-400 hover:text-slate-700" onClick={onMerge} aria-label={`Merge ${category.name}`}><ArrowRightLeft className="size-3.5" /></button>
    </div>
  );
}

function CategoryDialog({ category, categories, error, saving, onClose, onSave }: { category: CategoryDraft; categories: Category[]; error: Error | null; saving: boolean; onClose: () => void; onSave: (value: CategoryDraft) => void }) {
  const [name, setName] = useState(category.name ?? "");
  const [parentId, setParentId] = useState(category.parent_id ?? "");
  const [color, setColor] = useState(category.color ?? "#64748b");
  const [income, setIncome] = useState(Boolean(category.is_income));
  const [essential, setEssential] = useState(category.is_essential === true);
  return <DialogShell title={category.id ? "Edit category" : "New category"} onClose={onClose}><div className="grid gap-4"><label className="text-xs font-semibold text-slate-600">Name<Input className="mt-1.5" value={name} onChange={(event) => setName(event.target.value)} /></label><label className="text-xs font-semibold text-slate-600">Parent<Select alphabetical className="mt-1.5" value={parentId ?? ""} onChange={(event) => setParentId(event.target.value)}><option value="">Top level</option>{categories.filter((item) => item.id !== category.id).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</Select></label><label className="text-xs font-semibold text-slate-600">Color<div className="mt-1.5 flex gap-2"><input type="color" value={color} onChange={(event) => setColor(event.target.value)} className="h-10 w-12 rounded-lg border bg-white p-1" /><Input value={color} onChange={(event) => setColor(event.target.value)} /></div></label><label className="flex items-center gap-2 text-xs font-semibold text-slate-600"><input type="checkbox" checked={income} onChange={(event) => setIncome(event.target.checked)} />Income category</label><label className="flex items-center gap-2 text-xs font-semibold text-slate-600"><input type="checkbox" checked={essential} onChange={(event) => setEssential(event.target.checked)} />Essential spending</label></div>{error ? <p className="mt-3 text-xs text-red-700">{error.message}</p> : null}<div className="mt-6 flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button disabled={!name.trim() || saving} onClick={() => onSave({ ...category, name: name.trim(), parent_id: parentId || null, color, is_income: income, is_essential: income ? null : essential })}>{saving ? "Saving…" : "Save category"}</Button></div></DialogShell>;
}

function MergeDialog({ source, categories, error, saving, onClose, onMerge }: { source: Category; categories: Category[]; error: Error | null; saving: boolean; onClose: () => void; onMerge: (target: string) => void }) {
  const [target, setTarget] = useState("");
  return <DialogShell title={`Merge ${source.name}`} onClose={onClose}><p className="text-sm leading-6 text-muted-foreground">Transactions, splits, budgets, rules, and child categories will move to the selected category. This cannot be undone from the app.</p><label className="mt-4 block text-xs font-semibold text-slate-600">Destination<Select alphabetical className="mt-1.5" value={target} onChange={(event) => setTarget(event.target.value)}><option value="">Choose a category</option>{categories.filter((item) => item.id !== source.id).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</Select></label>{error ? <p className="mt-3 text-xs text-red-700">{error.message}</p> : null}<div className="mt-6 flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="danger" disabled={!target || saving} onClick={() => onMerge(target)}>{saving ? "Merging…" : "Merge category"}</Button></div></DialogShell>;
}

function RuleDialog({ categories, error, saving, onClose, onSave }: { categories: Category[]; error: Error | null; saving: boolean; onClose: () => void; onSave: (value: Partial<CategoryRule>) => void }) {
  const [name, setName] = useState("");
  const [field, setField] = useState<CategoryRule["match_field"]>("description");
  const [pattern, setPattern] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [regex, setRegex] = useState(false);
  return <DialogShell title="New category rule" onClose={onClose}><div className="grid gap-4"><label className="text-xs font-semibold text-slate-600">Rule name<Input className="mt-1.5" value={name} onChange={(event) => setName(event.target.value)} placeholder="Spotify subscriptions" /></label><label className="text-xs font-semibold text-slate-600">Match field<Select alphabetical className="mt-1.5" value={field} onChange={(event) => setField(event.target.value as CategoryRule["match_field"])}><option value="description">Description</option><option value="merchant">Merchant</option><option value="counterparty">Counterparty</option></Select></label><label className="text-xs font-semibold text-slate-600">Pattern<Input className="mt-1.5" value={pattern} onChange={(event) => setPattern(event.target.value)} placeholder="Spotify" /></label><label className="text-xs font-semibold text-slate-600">Category<Select alphabetical className="mt-1.5" value={categoryId} onChange={(event) => setCategoryId(event.target.value)}><option value="">Choose a category</option>{categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</Select></label><label className="flex items-center gap-2 text-xs font-semibold text-slate-600"><input type="checkbox" checked={regex} onChange={(event) => setRegex(event.target.checked)} />Use regular expression</label></div>{error ? <p className="mt-3 text-xs text-red-700">{error.message}</p> : null}<div className="mt-6 flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button disabled={!name.trim() || !pattern || !categoryId || saving} onClick={() => onSave({ name: name.trim(), match_field: field, pattern, category_id: categoryId, is_regex: regex, case_sensitive: false, priority: 100, enabled: true })}>{saving ? "Saving…" : "Create rule"}</Button></div></DialogShell>;
}

function DialogShell({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  return <div className="fixed inset-0 z-50 flex items-center justify-center p-4"><button className="absolute inset-0 bg-slate-950/45 backdrop-blur-sm" onClick={onClose} aria-label="Close dialog" /><Card className="relative max-h-[90vh] w-full max-w-md overflow-y-auto p-6" role="dialog" aria-modal="true"><p className="eyebrow">Classification</p><h2 className="section-title mb-5 mt-1">{title}</h2>{children}</Card></div>;
}
