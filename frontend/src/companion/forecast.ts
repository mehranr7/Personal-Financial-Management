import type { CashFlowForecastMonth } from "@/types/finance";

// Keep this list explicit. Neither payment labels nor transaction IDs belong here.
const amounts = ["income", "expenses", "fixed", "variable", "surplus", "amount"] as const;
export type ForecastSummary = Pick<CashFlowForecastMonth, "month" | typeof amounts[number]>;
export type ForecastSnapshot = {
  version: 1;
  currency: "EUR";
  months: ForecastSummary[];
};

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function readMonth(row: unknown): ForecastSummary {
  if (!record(row) || typeof row.month !== "string" || !/^\d{4}-(0[1-9]|1[0-2])$/.test(row.month)) {
    throw new Error("Invalid forecast month");
  }
  function decimal(value: unknown) {
    if (typeof value !== "string" || !/^-?\d{1,14}(\.\d{1,4})?$/.test(value)) {
      throw new Error("Invalid forecast amount");
    }
    return value;
  }
  const optional = (value: unknown) => value === null ? null : decimal(value);
  return {
    month: row.month, fixed: decimal(row.fixed), amount: decimal(row.amount),
    income: optional(row.income), expenses: optional(row.expenses),
    variable: optional(row.variable), surplus: optional(row.surplus),
  };
}

export function readForecast(value: unknown): ForecastSnapshot {
  if (!record(value) || value.version !== 1 || value.currency !== "EUR" ||
      !Array.isArray(value.months) || !value.months.length || value.months.length > 12) {
    throw new Error("Unsupported forecast snapshot");
  }
  const months = value.months.map(readMonth);
  if (months.some((row, i) => i > 0 && row.month <= months[i - 1].month)) {
    throw new Error("Forecast months must be unique and ordered");
  }
  return {version: 1, currency: "EUR", months};
}
