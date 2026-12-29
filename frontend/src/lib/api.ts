import type {
  CashFlowForecastMonth,
  Account,
  AccountDetail,
  AnalyticsData,
  Budget,
  BudgetLimit,
  Category,
  CategoryInsights,
  CategoryRule,
  DashboardOverview,
  ImportCommitResult,
  ImportPreview,
  MerchantClassificationQueue,
  LocalMLStatus,
  Paginated,
  RecurringPayment,
  SavingsGoal,
  SavingsPlanningData,
  Transaction,
  EntityId,
  WhatIfExpense,
  WhatIfExpenseInput,
  WhatIfProjection,
} from "@/types/finance";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "/api").replace(/\/$/, "");

type PairedTransport = (path: string, options: RequestInit) => Promise<Response>;
let paired: PairedTransport | undefined;
export function connectDesktop(transport: PairedTransport) {
  paired = transport;
  return () => { if (paired === transport) paired = undefined; };
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly details?: unknown,
  ) {
    super(message);
  }
}

type TransactionUpdateInput = Partial<Transaction> & { remember_category?: boolean };

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  headers.set("Accept", "application/json");

  let response: Response;
  try {
    if (window.__TAURI__) {
      if (!paired) throw Error("Unlock and connect to your desktop.");
      response = await paired(path, options);
    } else {
      response = await fetch(`${API_BASE}${path}`, { ...options, headers });
    }
  } catch (error) {
    throw new ApiError(error instanceof Error ? error.message : "Unable to reach the local API", 0);
  }

  if (!response.ok) {
    const details = await response.json().catch(() => undefined);
    const message =
      details && typeof details === "object" && "detail" in details
        ? String((details as { detail: unknown }).detail)
        : `Request failed (${response.status})`;
    throw new ApiError(message, response.status, details);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function params(values: Record<string, string | number | boolean | null | undefined>) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  }
  const encoded = query.toString();
  return encoded ? `?${encoded}` : "";
}

export const api = {
  insights: (month: string) => request<import("@/types/finance").InsightReport>(`/insights?month=${month}`),
  askInsights: (month: string, question: string, use_model: boolean) =>
    request<{ comment: string; facts: string[]; ids: string[]; model: boolean }>("/insights/ask", {
      method: "POST", body: JSON.stringify({ month, question, use_model }),
    }),
  health: () => request<{ status: string }>("/health"),
  localMLStatus: () => request<LocalMLStatus>("/ml/status"),
  overview: (month?: string) => request<DashboardOverview>(`/dashboard/overview${params({ month })}`),
  whatIf: (month: string) => request<WhatIfProjection>(`/what-if${params({ month })}`),
  saveWhatIf: (values: WhatIfExpenseInput, id?: string) => request<WhatIfExpense>(id ? `/what-if/${encodeURIComponent(id)}` : "/what-if", {
    method: id ? "PUT" : "POST", body: JSON.stringify(values),
  }),
  toggleWhatIf: (id: string, enabled: boolean) => request<WhatIfExpense>(`/what-if/${encodeURIComponent(id)}`, {
    method: "PATCH", body: JSON.stringify({ enabled }),
  }),
  deleteWhatIf: (id: string) => request<void>(`/what-if/${encodeURIComponent(id)}`, { method: "DELETE" }),
  monthPlan: (month: string, spendingLookbackMonths?: number, incomeLookbackMonths?: number) =>
    request<import("@/types/finance").MonthlyFinancePlan>(`/monthly-plan${params({ month, spending_lookback_months: spendingLookbackMonths, income_lookback_months: incomeLookbackMonths })}`),
  saveMonthPlan: (month: string, values: import("@/types/finance").MonthlyPlanInput) =>
    request<import("@/types/finance").MonthlyFinancePlan>(`/monthly-plan/${encodeURIComponent(month)}`, { method: "PUT", body: JSON.stringify(values) }),
  forecastSettings: (spendingLookbackMonths?: number, incomeLookbackMonths?: number) =>
    request<import("@/types/finance").MonthlyFinancePlan>(`/forecast-settings${params({ spending_lookback_months: spendingLookbackMonths, income_lookback_months: incomeLookbackMonths })}`),
  livingPreview: (values: { month: string; defaults: boolean; category_ids: string[] | null; override: string | null; window: number }, signal?: AbortSignal) =>
    request<{
      booked: string; remaining: string | null; total: string | null; closed: boolean; months: string[];
      following?: {month: string; total: string | null} | null;
      detail: import("@/types/finance").MonthlyFinancePlan["forecast"]["living_detail"] | null;
      comparison: {
        months: string[]; recommended: number | null; scores: {window: number; mae: string}[];
        impact?: {path: string[]; without: string; delta: string}[];
      } | null;
    }>("/forecast-settings/living-preview", { method: "POST", body: JSON.stringify(values), signal }),
  saveForecastSettings: (values: import("@/types/finance").ForecastDefaultsInput) =>
    request<import("@/types/finance").MonthlyFinancePlan>("/forecast-settings", { method: "PUT", body: JSON.stringify(values) }),
  exportMonthPlan: (month: string, through?: string, includeDetails = false) =>
    `${API_BASE}/monthly-report/export${params({ month, through, include_details: includeDetails })}`,
  reportData: (month: string, through: string, includeDetails: boolean) =>
    request<unknown>(`/monthly-report/export${params({month, through, include_details: includeDetails})}`),
  saveCommitmentSchedule: (id: string, values: Record<string, unknown>) =>
    request<RecurringPayment>(`/recurring-payments/${encodeURIComponent(id)}/schedule`, { method: "PUT", body: JSON.stringify(values) }),
  accounts: () => request<Account[]>("/accounts"),
  account: (id: EntityId, month: string) => request<AccountDetail>(`/accounts/${encodeURIComponent(id)}${params({ month })}`),
  categories: () => request<Category[]>("/categories"),
  spendingTree: () => request<{ categories: Category[]; total: string; unallocated_credits?: string }>("/categories/spending-tree"),
  categoryInsights: (id: EntityId, from?: string, to?: string) =>
    request<CategoryInsights>(`/categories/${id}/insights${params({ date_from: from, date_to: to })}`),
  createCategory: (values: Partial<Category>) =>
    request<Category>("/categories", { method: "POST", body: JSON.stringify(values) }),
  updateCategory: (id: EntityId, values: Partial<Category>) =>
    request<Category>(`/categories/${id}`, { method: "PATCH", body: JSON.stringify(values) }),
  mergeCategory: (id: EntityId, targetCategoryId: EntityId) =>
    request<{ merged: EntityId; target_category_id: EntityId }>(`/categories/${id}/merge`, {
      method: "POST",
      body: JSON.stringify({ target_category_id: targetCategoryId }),
    }),
  categoryRules: () => request<CategoryRule[]>("/category-rules"),
  createCategoryRule: (values: Partial<CategoryRule>) =>
    request<CategoryRule>("/category-rules", { method: "POST", body: JSON.stringify(values) }),
  updateCategoryRule: (id: EntityId, values: Partial<CategoryRule>) =>
    request<CategoryRule>(`/category-rules/${id}`, {
      method: "PATCH",
      body: JSON.stringify(values),
    }),
  deleteCategoryRule: (id: EntityId) =>
    request<void>(`/category-rules/${id}`, { method: "DELETE" }),
  transactions: (filters: Record<string, string | number | boolean | null | undefined>) =>
    request<Paginated<Transaction>>(`/transactions${params(filters)}`),
  updateTransaction: (id: EntityId, values: TransactionUpdateInput) =>
    request<Transaction>(`/transactions/${id}`, { method: "PATCH", body: JSON.stringify(values) }),
  bulkUpdateTransactions: (transactionIds: EntityId[], values: TransactionUpdateInput) =>
    request<{ updated: number }>("/transactions/bulk", { method: "POST", body: JSON.stringify({ ids: transactionIds, ...values }) }),
  reclassifyTransactions: (values: { only_needs_review?: boolean; include_manual?: boolean } = {}) =>
    request<{ updated: number; resolved: number; still_review: number }>("/transactions/reclassify", {
      method: "POST",
      body: JSON.stringify({ only_needs_review: true, include_manual: false, ...values }),
    }),
  classifyWithLocalModel: () => request<{
    reviewed: number;
    changed: number;
    student_refined: number;
    model_predictions?: number;
    learned?: number;
    new_subcategories: number;
    unclassified: number;
    legacy_categories: number;
  }>(
    "/ml/classify", { method: "POST" },
  ),
  merchantClassificationQueue: () =>
    request<MerchantClassificationQueue>("/classification/merchant-queue"),
  decideCategory: ({ id, current, suggested, apply }: {
    id: string; current: string[]; suggested: string[]; apply: boolean;
  }) => request<{updated: boolean}>(`/classification/review/${id}`, {
    method: "POST", body: JSON.stringify({ current, suggested, apply }),
  }),
  assignMerchantCategory: (merchantId: EntityId, categoryId: EntityId) =>
    request<{ merchant_id: EntityId; merchant: string; category_id: EntityId; category: string; updated: number }>(`/classification/merchants/${merchantId}`, {
      method: "POST",
      body: JSON.stringify({ category_id: categoryId, apply_to_history: true }),
    }),
  splitTransaction: (id: EntityId, splits: Array<{ category_id: EntityId; amount: string; memo?: string }>) =>
    request<Transaction>(`/transactions/${id}/splits`, { method: "POST", body: JSON.stringify({ splits }) }),
  analytics: (from?: string, to?: string) => request<AnalyticsData>(`/analytics${params({ date_from: from, date_to: to })}`),
  budgets: (month?: string) => request<Budget[]>(`/budgets${params({ month })}`),
  budgetLimit: (month: string) => request<BudgetLimit>(`/budget-limit${params({ month })}`),
  saveBudgetLimit: (month: string, values: { amount: string; repeat_monthly: boolean }) =>
    request<BudgetLimit>(`/budget-limit/${encodeURIComponent(month)}`, { method: "PUT", body: JSON.stringify(values) }),
  deleteBudget: (id: string) => request<void>(`/budgets/${encodeURIComponent(id)}`, { method: "DELETE" }),
  deleteBudgetLimit: (month: string) => request<void>(`/budget-limit/${encodeURIComponent(month)}`, { method: "DELETE" }),
  saveBudget: (values: Partial<Budget>) => {
    const payload = { ...values, month: values.month?.length === 7 ? `${values.month}-01` : values.month };
    return values.id
      ? request<Budget>(`/budgets/${values.id}`, { method: "PATCH", body: JSON.stringify(payload) })
      : request<Budget>("/budgets", { method: "POST", body: JSON.stringify(payload) });
  },
  subscriptions: () => request<RecurringPayment[]>("/recurring-payments"),
  subscriptionsForManagement: () => request<RecurringPayment[]>("/recurring-payments?include_archived=true"),
  recurringForecast: (months: number) =>
    request<{ currency: string; months: CashFlowForecastMonth[] }>(`/recurring-payments/forecast${params({ months })}`),
  createSubscription: (values: Partial<RecurringPayment>) =>
    request<RecurringPayment>("/recurring-payments", { method: "POST", body: JSON.stringify(values) }),
  updateSubscription: (id: EntityId, values: Partial<RecurringPayment>) =>
    request<RecurringPayment>(`/recurring-payments/${id}`, { method: "PATCH", body: JSON.stringify(values) }),
  deleteSubscription: (id: EntityId) =>
    request<void>(`/recurring-payments/${encodeURIComponent(id)}`, { method: "DELETE" }),
  savingsGoals: () => request<SavingsGoal[]>("/savings-goals"),
  deleteSavingsGoal: (id: string) => request<void>(`/savings-goals/${encodeURIComponent(id)}`, { method: "DELETE" }),
  planningOpportunities: (months = 6) =>
    request<SavingsPlanningData>(`/planning/opportunities${params({ months })}`),
  saveSavingsGoal: (values: Partial<SavingsGoal>) =>
    values.id
      ? request<SavingsGoal>(`/savings-goals/${values.id}`, { method: "PATCH", body: JSON.stringify(values) })
      : request<SavingsGoal>("/savings-goals", { method: "POST", body: JSON.stringify(values) }),
  previewImport: async (files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request<ImportPreview>("/imports/preview", { method: "POST", body: form });
  },
  commitImport: (batchId: number | string) =>
    request<ImportCommitResult>(`/imports/${batchId}/confirm`, { method: "POST" }),
  discardImport: (batchId: number | string) => request<void>(`/imports/${batchId}`, { method: "DELETE" }),
};
