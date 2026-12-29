export type MoneyValue = string | number;
export type EntityId = string;

export interface Category {
  net_spending_eur?: MoneyValue;
  transaction_count?: number;
  id: EntityId;
  name: string;
  parent_id?: EntityId | null;
  color?: string | null;
  icon?: string | null;
  is_income?: boolean;
  is_essential?: boolean | null;
  sort_order?: number;
}

export interface CategoryRule {
  id: EntityId;
  name: string;
  match_field: "description" | "merchant" | "counterparty";
  pattern: string;
  is_regex: boolean;
  case_sensitive: boolean;
  priority: number;
  enabled: boolean;
  category_id: EntityId;
  category_name: string;
}

export interface CategoryInsights {
  category: Category;
  included_category_ids: EntityId[];
  date_from?: string | null;
  date_to?: string | null;
  total_spent: MoneyValue;
  share_of_spending: MoneyValue;
  transaction_count: number;
  average_transaction: MoneyValue;
  review_count: number;
  average_confidence?: MoneyValue | null;
  monthly: Array<{ month: string; amount: MoneyValue }>;
  merchants: Array<{ merchant: string; amount: MoneyValue; count: number }>;
  subcategories: Array<{ category_id: EntityId; category: string; color?: string | null; amount: MoneyValue }>;
  transactions: Transaction[];
}

export type SpendingReviewReason =
  | "marketplace" | "bank_payment" | "cash" | "named_payee" | "missing_details" | "legacy";

export interface MerchantClassificationQueue {
  category_reviews?: Array<{
    id: string; date: string; merchant: string; currency: string; amount: string;
    current: string[]; suggested: string[]; manual: boolean; reason: string;
  }>;
  summary: {
    total: number;
    classified: number;
    high_confidence: number;
    needs_review: number;
    coverage_percent: number;
  };
  review_groups: Array<{ reason: SpendingReviewReason; transaction_count: number }>;
  items: Array<{
    merchant_id: EntityId;
    merchant: string;
    transaction_count: number;
    total_amount: MoneyValue;
    currency: string;
    latest_date: string;
    example: string;
    multi_category?: boolean;
  }>;
}

export interface LocalMLStatus {
  mode?: string;
  id?: EntityId;
  status: string;
  started_at?: string;
  completed_at?: string | null;
  metrics: {
    transaction_count?: number;
    cluster_count?: number;
    noise_count?: number;
    fallback_count?: number;
    coverage?: {
      total_transactions: number;
      categorized_transactions: number;
      uncategorized_transactions: number;
    };
    decisions?: Record<string, number>;
    validation?: string;
  };
  suggestion_groups: Array<{
    id: string;
    category_id?: EntityId | null;
    category: string;
    path: string[];
    confidence: number;
    decision: string;
    explanation?: string | null;
    transactions: Array<{
      id: EntityId;
      date: string;
      description: string;
      counterparty?: string | null;
      amount: MoneyValue;
      currency: string;
    }>;
  }>;
}

export interface SavingsPlanningData {
  period: { date_from: string; date_to: string; months: string[]; coverage: string } | null;
  opportunities: Array<{
    name: string;
    monthly_amount: MoneyValue;
    period_amount: MoneyValue;
    purchases: Array<{ id: string; name: string; date: string; category: string; amount: MoneyValue }>;
  }>;
}

export interface Account {
  id: EntityId;
  name: string;
  institution: string;
  currency: string;
  balance: MoneyValue | null;
  current_balance?: MoneyValue | null;
  balance_as_of?: string | null;
  balance_is_reconstructed?: boolean;
  last_booked_date?: string | null;
  is_owned?: boolean;
  available_balance?: MoneyValue | null;
  last_reconciled_at?: string | null;
  transaction_count?: number;
  color?: string;
  balance_history?: Array<{ date: string; balance: MoneyValue }>;
}

export interface AccountDetail extends Account {
  monthly_activity: { month: string; count: number; money_in: MoneyValue; money_out: MoneyValue; last_recorded: string | null };
  recent_transactions: Transaction[];
}

export interface Transaction {
  sync_version?: string;
  splits?: {category_id:string;amount:MoneyValue;memo?:string|null}[];
  id: EntityId;
  account_id: EntityId;
  account_name?: string;
  institution?: string;
  posting_date: string;
  transaction_date?: string | null;
  amount: MoneyValue;
  fee_amount?: MoneyValue;
  currency: string;
  description: string;
  user_note?: string | null;
  merchant_name?: string | null;
  merchant_id?: EntityId | null;
  merchant_profile?: {
    description: string;
    website?: string | null;
    multi_category?: boolean;
  } | null;
  transaction_type: string;
  status: string;
  category_id?: EntityId | null;
  category_name?: string | null;
  category_color?: string | null;
  needs_review?: boolean;
  is_finalized?: boolean;
  counterparty?: string | null;
  ultimate_creditor?: string | null;
  balance_after?: MoneyValue | null;
  tags?: string[];
  classification_confidence?: MoneyValue | null;
  classification_source?: string | null;
  classification_explanation?: string | null;
  classification_evidence?: Record<string, unknown>;
}

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages?: number;
}

export interface DashboardSummary {
  total_assets: MoneyValue;
  monthly_income: MoneyValue;
  monthly_expenses: MoneyValue;
  net_cash_flow: MoneyValue;
  savings_rate: number;
  budget_used_percent: number;
  currency: string;
  comparison?: {
    income_percent?: number | null;
    expenses_percent?: number | null;
    cash_flow_percent?: number | null;
  };
}

export interface DashboardOverview {
  month: string;
  currency: string;
  total_assets: MoneyValue;
  monthly_income: MoneyValue;
  monthly_expenses: MoneyValue;
  net_cash_flow: MoneyValue;
  savings_rate: number;
  budget_spent: MoneyValue;
  budget_total: MoneyValue;
  recent_transactions: Transaction[];
  spending_by_category: Array<{
    category_id?: EntityId | null;
    category: string;
    amount: MoneyValue;
    color?: string;
    percent?: number;
  }>;
  income_vs_expenses: Array<{
    month: string;
    income: MoneyValue;
    expenses: MoneyValue;
    net?: MoneyValue;
  }>;
}

export interface AnalyticsData {
  monthly: Array<{ month: string; income: MoneyValue; expenses: MoneyValue; savings_rate?: number }>;
  category_trends: Array<{ category: string; amount: MoneyValue; previous_amount?: MoneyValue; color?: string }>;
  merchants: Array<{ merchant: string; amount: MoneyValue; count: number }>;
  fixed_vs_variable?: { fixed: MoneyValue; variable: MoneyValue };
  essential_vs_discretionary?: {
    essential: MoneyValue;
    discretionary: MoneyValue;
    unclassified: MoneyValue;
  };
  largest_changes?: Array<{ label: string; current: MoneyValue; previous: MoneyValue; change_percent?: number | null }>;
  savings_rate?: Array<{ month: string; rate: number }>;
  recurring_candidates?: RecurringPayment[];
}

export interface Budget {
  sync_version?: string;
  id: EntityId;
  category_id: EntityId;
  category_name: string;
  month: string;
  source_month?: string;
  repeat_monthly?: boolean;
  rollover?: boolean;
  amount: MoneyValue;
  spent: MoneyValue;
  currency: string;
}

export interface BudgetLimit {
  month: string;
  source_month: string | null;
  amount: MoneyValue | null;
  spent: MoneyValue;
  repeat_monthly: boolean;
}

export interface SavingsGoal {
  sync_version?: string;
  id: EntityId;
  name: string;
  target_amount: MoneyValue;
  current_amount: MoneyValue;
  currency: string;
  target_date?: string | null;
  projected_completion_date?: string | null;
  monthly_contribution?: MoneyValue | null;
  required_monthly?: MoneyValue | null;
  months_to_goal?: number | null;
}

export interface ForecastDefaultsInput {
  income_override: string | null;
  living_override: string | null;
  living_category_ids: string[] | null;
  income_lookback_months: number;
  spending_lookback_months: number;
}

export interface MonthlyPlanInput {
  income_override: string | null;
  living_override: string | null;
  planned_one_off: string;
  coverage_confirmed: boolean;
  living_category_ids?: string[] | null;
  inherit_income_override?: boolean;
  inherit_living_override?: boolean;
  inherit_living_categories?: boolean;
  income_lookback_months?: number | null;
  spending_lookback_months?: number | null;
  one_off_transaction_ids?: string[] | null;
}

export interface CashbackEvent {
  name: string; date: string; amount: string;
  status: "expected" | "received" | "missing" | "ambiguous" | "unconfirmed";
  transaction_id: string | null; payment_id: string | null;
}
export interface CashFlowForecastMonth {
  cashbacks?: CashbackEvent[];
  month: string;
  amount: string;
  fixed: string;
  variable: string | null;
  living: string | null;
  other: string;
  planned_one_off: string;
  income: string | null;
  expenses: string | null;
  surplus: string | null;
  due?: MonthlyFinancePlan["forecast"]["due"];
}

export interface MonthlyFinancePlan {
  month: string;
  scope: string;
  account_balance?: {
    currency: string;
    current: MoneyValue | null;
    current_known_accounts: number;
    owned_accounts: number;
    other_currency_accounts: number;
    month_end: MoneyValue | null;
    month_end_known_accounts: number;
    change_from_current: MoneyValue | null;
    forecast_horizon_exceeded: boolean;
  };
  actual: { income: string; gross: string; credits: string; net: string; surplus: string; living: string; recurring: string; other_expenses: string };
  assumptions: MonthlyPlanInput & {
    baseline_months: string[];
    baseline_source?: "confirmed" | "provisional" | "unavailable";
    income_baseline_months?: string[];
    income_baseline_source?: "confirmed" | "provisional" | "unavailable";
    living_category_paths?: string[][];
    forecast_defaults?: ForecastDefaultsInput;
    month_income_lookback_months?: number | null;
    month_spending_lookback_months?: number | null;
    living_baseline_allocations?: Array<{ category_ids: string[]; net: string }>;
    income_estimate: string | null;
    income_historical_average?: string | null;
    living_estimate: string | null;
    other_spending_estimate?: string | null;
    living_support_months?: number;
  };
  forecast: {
    closed_month: boolean;
    income: string | null;
    expenses: string | null;
    remaining_income: string | null;
    remaining_expenses: string | null;
    remaining_living: string | null;
    living_detail?: {
      through: string | null; latest_booking: string | null; stale?: boolean; days: number; samples: number;
      low?: string; high?: string; mae?: string;
      rows: Array<{ path: string[]; method: string; remaining: string; spent: string; tested_months: number; pace_adjusted?: boolean }>;
    };
    remaining_other?: string;
    baseline_categories?: Array<{ path: string[]; living: boolean; monthly_net: string[]; average_net: string }>;
    income_history?: Record<string, string>;
    surplus: string | null;
    scheduled_expenses: string;
    cashbacks?: CashbackEvent[];
    remaining_cashback?: string;
    due: Array<{ name: string; due: string; amount: string; overdue: boolean; ambiguous?: boolean }>;
    matched: Array<{ name: string; due: string; booked_date?: string; amount: string; scheduled_amount?: string; automatic: boolean; transaction_id: string }>;
  };
  categories: Array<{ path: string[]; net: string }>;
  category_tree: Array<{ path: string[]; net: string; direct_net: string; transaction_count: number; share_of_net_percent: string | null }>;
  categorized_gross_percent: string | null;
  uncategorized_gross: string;
  transactions?: Array<{
    id: string; date: string; description: string; merchant_name?: string | null; amount: string; type: string;
    allocations: Array<{ path: string[]; net: string; bucket?: "living" | "commitments" | "other" }>;
  }>;
}

export type CommitmentEndMode = "open" | "date" | "installments";

export interface RecurringPayment {
  sync_version?: string;
  cashback_suggestion?: {percent: string; delay_days: number; count: number; gross: string; start_date: string};
  id: EntityId;
  merchant_id?: EntityId | null;
  merchant_name?: string;
  display_name?: string;
  amount?: MoneyValue;
  expected_amount?: MoneyValue;
  currency: string;
  cadence?: string;
  cadence_days?: number;
  schedule?: "days" | "calendar_monthly";
  anchor_day?: number | null;
  amount_basis?: "latest_payment" | "average" | "monthly_billing_line";
  end_mode?: CommitmentEndMode;
  end_date?: string | null;
  remaining_installments?: number | null;
  next_expected_date?: string | null;
  last_payment_date?: string | null;
  status?: string;
  active?: boolean;
  confirmed?: boolean;
  confidence?: number;
  category_name?: string | null;
  kind?: "subscription" | "installment" | "fixed_cost" | "recurring" | string;
  occurrences?: number;
  source_transactions?: Transaction[];
  metadata?: Record<string, unknown>;
}

export interface ImportWarning {
  code?: string;
  message?: string;
  row?: number | null;
  severity?: "info" | "warning" | "error" | string;
}

export interface ImportPreviewRecord {
  preview_id?: string;
  source_uid?: string;
  institution: string;
  format_key: string;
  account_name: string;
  posting_date: string;
  description: string;
  amount: MoneyValue;
  currency: string;
  status: string;
  transaction_type: string;
  potential_duplicate?: boolean;
  needs_review?: boolean;
}

export interface ImportPreview {
  batch_id: number | string;
  status: string;
  summary: Record<string, unknown>;
  items: ImportPreviewRecord[];
  duplicate_count: number;
  warnings: ImportWarning[];
  transfer_candidates?: Array<{
    id?: string;
    outgoing_source_uid: string;
    incoming_source_uid: string;
    left_description?: string;
    right_description?: string;
    amount: MoneyValue;
    currency: string;
    confidence?: number;
  }>;
  refund_candidates?: Array<{
    refund_description: string;
    original_description?: string | null;
    amount: MoneyValue;
    currency: string;
  }>;
  reconciliation?: Array<{ label: string; expected?: MoneyValue | null; actual?: MoneyValue | null; status: string }>;
}

export interface ImportCommitResult {
  batch_id: number | string;
  imported: number;
  status: string;
  skipped_duplicates: number;
  reviews_created: number;
  transfer_candidates?: number;
  message?: string;
}
export type WhatIfExpenseInput = {
  name: string;
  amount: string;
  first_payment: string;
  schedule: "once" | "monthly";
  interval_months: number;
  payment_count: number | null;
  enabled: boolean;
};

export type WhatIfExpense = WhatIfExpenseInput & { id: string };

export type WhatIfMonth = {
  month: string;
  closed_month: boolean;
  baseline_remaining: string | null;
  scenario_cost: string;
  remaining: string | null;
  payments: { id: string; name: string; amount: string; payment_number: number; payment_count: number | null }[];
};

export type WhatIfProjection = { expenses: WhatIfExpense[]; months: WhatIfMonth[] };


export interface InsightReport {
  month: string;
  summary: string;
  history: string[];
  actual: Record<string, string>;
  projected: string | null;
  balance: string | null;
  model: boolean;
  cards: Array<{
    id: string; title: string; text: string; method: string; sources: string[];
    group: "insight" | "risk" | "action"; confidence: string; importance: string; impact: string | null;
  }>;
  evidence: Record<string, {date: string; label: string; amount: string}>;
  outlook: Array<{month: string; fixed: string; surplus: string | null; balance: string | null}>;
}
