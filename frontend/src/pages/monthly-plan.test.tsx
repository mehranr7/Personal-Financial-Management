import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "@/lib/api";
import { ForecastSettingsPage, MonthlyPlanPage } from "@/pages/monthly-plan";
import type { MonthlyFinancePlan } from "@/types/finance";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("opens a category, shows its allocated transaction amount and keeps the month in other views", async () => {
  vi.spyOn(api, "livingPreview").mockResolvedValue({
    booked: "0", remaining: "25", total: "25", closed: false, months: [], detail: null, comparison: null,
  });
  const report: MonthlyFinancePlan = {
    month: "2026-10",
    scope: "Finalized EUR entries only",
    actual: { income: "100", gross: "20", credits: "0", net: "20", surplus: "80", living: "20", recurring: "0", other_expenses: "0" },
    assumptions: { income_override: null, living_override: "0", planned_one_off: "0", coverage_confirmed: false, baseline_months: [], income_estimate: null, living_estimate: "0" },
    forecast: { closed_month: true, income: "100", expenses: "20", surplus: "80", remaining_income: "0", remaining_living: "0", remaining_expenses: "0", scheduled_expenses: "0", due: [], matched: [
      { name: "Booked gym", due: "2026-10-02", amount: "9", automatic: false, transaction_id: "booked-small" },
      { name: "Booked internet", due: "2026-10-05", amount: "11", automatic: true, transaction_id: "booked-large" },
    ] },
    categories: [{ path: ["Food", "Groceries"], net: "20" }],
    category_tree: [
      { path: ["Food"], net: "20", direct_net: "0", transaction_count: 1, share_of_net_percent: "100" },
      { path: ["Food", "Groceries"], net: "20", direct_net: "20", transaction_count: 1, share_of_net_percent: "100" },
    ],
    uncategorized_gross: "0",
    categorized_gross_percent: "100",
    transactions: [{
      id: "split-a",
      date: "2026-10-15",
      description: "Test supermarket purchase",
      amount: "-50",
      type: "expense",
      allocations: [{ path: ["Food", "Groceries"], net: "20", bucket: "living" }],
    }, {
      id: "income-a", date: "2026-10-25", description: "Test income",
      amount: "100", type: "income", allocations: [],
    }],
  };
  const loadMonth = vi.spyOn(api, "monthPlan").mockResolvedValue(report);
  vi.spyOn(api, "categories").mockResolvedValue([
    { id: "expenses", name: "Expenses" },
    { id: "food", name: "Food", parent_id: "expenses" },
    { id: "groceries", name: "Groceries", parent_id: "food" },
  ]);
  const save = vi.spyOn(api, "saveMonthPlan").mockResolvedValue({
    ...report,
    assumptions: { ...report.assumptions, living_category_ids: ["groceries"], inherit_living_categories: false },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={["/monthly-plan?month=2026-10"]}><MonthlyPlanPage /></MemoryRouter>
  </QueryClientProvider>);

  await user.click(await screen.findByRole("button", { name: "Expand Food" }));
  const booked = screen.getByRole("heading", { name: "Booked commitments" }).parentElement!.parentElement!;
  expect(within(booked).getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
    "/transactions?transaction_id=booked-large", "/transactions?transaction_id=booked-small",
  ]);
  await user.click(screen.getByRole("button", { name: /Groceries/ }));
  const selectedCategory = screen.getByLabelText("Transactions in selected category");
  const transaction = within(selectedCategory).getByRole("link", { name: /Test supermarket purchase/ });
  expect(transaction).toHaveAttribute("href", "/transactions?transaction_id=split-a");
  expect(within(transaction).getByText(/20,00/)).toBeInTheDocument();
  expect(within(selectedCategory).getByText("Total Groceries")).toBeVisible();
  const livingDetails = screen.getByText("Living expenses", { selector: "summary" });
  await user.click(livingDetails);
  expect(within(livingDetails.closest("details")!).getByRole("link", { name: /Test supermarket purchase/ })).toBeVisible();
  expect(within(livingDetails.closest("details")!).getByText("Total living expenses")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Income" }));
  expect(screen.getByRole("link", { name: /Test income/ })).toBeVisible();
  expect(screen.getByText("Total recorded income")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Plan settings" }));
  expect(screen.getByLabelText("Living expenses (€)")).toHaveValue(0);
  await user.selectOptions(screen.getByLabelText("Categories that count as living expenses"), "custom");
  await user.click(await screen.findByText("Subcategories"));
  await user.click(screen.getByRole("checkbox", { name: "Groceries" }));
  const incomeWindow = screen.getByRole("spinbutton", { name: /Income lookback/ });
  await user.clear(incomeWindow);
  await user.type(incomeWindow, "2");
  const spendingWindow = screen.getByRole("spinbutton", { name: /Living expense lookback/ });
  await user.clear(spendingWindow);
  await user.type(spendingWindow, "6");
  await user.click(screen.getByRole("button", { name: "Save plan settings" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith("2026-10", expect.objectContaining({
    living_category_ids: ["groceries"], income_lookback_months: 2, spending_lookback_months: 6,
  })));
  await user.click(screen.getByRole("button", { name: "Export" }));
  expect(screen.getByLabelText("Through")).toHaveValue("2026-10");
  expect(screen.getByRole("link", { name: "Download JSON" })).toHaveAttribute("href", expect.stringContaining("month=2026-10"));

  const now = new Date();
  const next = new Date(now.getFullYear(), now.getMonth() + 1, 1);
  const nextMonth = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}`;
  loadMonth.mockResolvedValue({
    ...report,
    month: nextMonth,
    actual: { income: "0", gross: "0", credits: "0", net: "0", surplus: "0", living: "0", recurring: "0", other_expenses: "0" },
    transactions: [],
    assumptions: {
      ...report.assumptions,
      living_override: null,
      baseline_months: ["2026-10", "2026-09"],
      living_category_ids: ["groceries"],
      living_category_paths: [["Food", "Groceries"]],
      living_baseline_allocations: [
        { category_ids: ["expenses", "food", "groceries"], net: "40.0000" },
        { category_ids: ["expenses", "food"], net: "10.0000" },
      ],
    },
    forecast: {
      ...report.forecast,
      closed_month: false,
      scheduled_expenses: "409",
      living_detail: {
        through: null, latest_booking: null, days: 30, samples: 5, low: "65", high: "105", mae: "15",
        rows: [{ path: ["Food", "Groceries"], method: "Calendar", remaining: "85", spent: "0", tested_months: 5, pace_adjusted: true }],
      },
      baseline_categories: [
        { path: ["Food", "Groceries"], living: true, monthly_net: ["20"], average_net: "20" },
        { path: ["Food", "Bakery"], living: true, monthly_net: ["5"], average_net: "5" },
        { path: ["Food", "Pantry"], living: true, monthly_net: ["60"], average_net: "60" },
        { path: ["Travel"], living: false, monthly_net: ["150"], average_net: "150" },
      ],
      due: [
        { name: "Music plan", due: `${nextMonth}-01`, amount: "9", overdue: false },
        { name: "Rent", due: `${nextMonth}-04`, amount: "400", overdue: false },
      ],
      matched: [],
    },
  });
  await user.click(screen.getByRole("button", { name: "Forecast next month" }));
  await waitFor(() => expect(loadMonth).toHaveBeenLastCalledWith(nextMonth));
  const scheduledTotal = await screen.findByText("Total scheduled payments");
  expect(scheduledTotal.nextElementSibling).toHaveTextContent(/409,00/);
  const scheduled = screen.getByRole("heading", { name: "Scheduled this month" }).parentElement!.parentElement!;
  const dueItems = within(scheduled).getAllByRole("listitem");
  expect(dueItems[0]).toHaveTextContent("Rent");
  expect(dueItems[1]).toHaveTextContent("Music plan");
  await user.click(await screen.findByRole("button", { name: "Net spending" }));
  expect(screen.getByRole("heading", { name: "How net spending is forecast" })).toBeVisible();
  expect(screen.getByText(/Average absolute error across 5 past months/)).toBeVisible();
  expect(screen.getByText(/Monthly average scaled to days left/)).toBeVisible();
  expect(screen.getByText(/Adjusted for this month/)).toBeVisible();
  await user.click(screen.getByText("Living expenses · 3 categories"));
  expect(within(screen.getByRole("row", { name: /Food › Groceries/ })).getByText("Typical")).toBeVisible();
  expect(within(screen.getByRole("row", { name: /Food › Bakery/ })).getByText("Low")).toBeVisible();
  expect(within(screen.getByRole("row", { name: /Food › Pantry/ })).getByText("High")).toBeVisible();
  const livingTable = screen.getByRole("table", { name: "Living expenses" });
  const historyTotal = within(livingTable).getByRole("row", { name: /Total living expenses/ });
  expect(within(historyTotal).getAllByRole("cell").at(-1)).toHaveTextContent(/42,50/);
  const sortByAverage = within(livingTable).getByRole("button", { name: "Monthly average" });
  await user.click(sortByAverage);
  expect(within(livingTable).getByRole("columnheader", { name: "Monthly average" })).toHaveAttribute("aria-sort", "descending");
  expect(within(livingTable).getAllByRole("rowheader")[0]).toHaveTextContent("Pantry");
  await user.click(sortByAverage);
  expect(within(livingTable).getAllByRole("rowheader")[0]).toHaveTextContent("Bakery");
  await user.click(screen.getByText("Excluded from the forecast · 1 category"));
  expect(within(screen.getByRole("row", { name: /Travel/ })).getByText("Typical")).toBeVisible();
  expect(within(screen.getByRole("table", { name: "Excluded from the forecast" })).getByRole("columnheader", { name: "Monthly average" })).toHaveAttribute("aria-sort", "none");
  expect(screen.getByRole("heading", { name: "Payments still due" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Choose living expense categories" }));
  expect(await screen.findByRole("checkbox", { name: "Food" })).toBeEnabled();
  await user.click(screen.getByText("Subcategories"));
  const estimate = screen.getByLabelText("Estimated living expenses per month");
  expect(screen.getByRole("checkbox", { name: "Groceries" })).toBeChecked();
  expect(estimate).toHaveTextContent(/20,00/);
  await user.click(screen.getByRole("checkbox", { name: "Food" }));
  expect(estimate).toHaveTextContent(/25,00/);
  await user.click(screen.getByRole("checkbox", { name: "Food" }));
  expect(screen.getByRole("checkbox", { name: "Groceries" })).not.toBeChecked();
  expect(estimate).toHaveTextContent(/0,00/);
  expect(save).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("checkbox", { name: "Food" }));
  await user.click(screen.getByRole("button", { name: "Save plan settings" }));
  await waitFor(() => expect(save).toHaveBeenLastCalledWith(nextMonth, expect.objectContaining({ living_category_ids: ["food"] })));
  const oneOffs = screen.getByLabelText("Unpaid one-offs (€)");
  await user.clear(oneOffs);
  await user.type(oneOffs, "25");
  await user.click(screen.getByRole("button", { name: "Reset to forecast defaults" }));
  expect(save).toHaveBeenCalledTimes(2);
  expect(screen.getByRole("combobox", { name: "Income estimate" })).toHaveValue("default");
  expect(screen.getByRole("combobox", { name: "Living expenses estimate" })).toHaveValue("default");
  expect(screen.getByLabelText("Categories that count as living expenses")).toHaveValue("inherit");
  expect(oneOffs).toHaveValue(25);
  await user.click(screen.getByRole("button", { name: "Save plan settings" }));
  await waitFor(() => expect(save).toHaveBeenLastCalledWith(nextMonth, expect.objectContaining({
    inherit_income_override: true, inherit_living_override: true, inherit_living_categories: true,
    income_lookback_months: null, spending_lookback_months: null,
  })));
  expect(Number(save.mock.lastCall?.[1].planned_one_off)).toBe(25);
}, 15000);

it("updates the default living estimate before saving and clears overlapping selections", async () => {
  const preview = vi.spyOn(api, "livingPreview").mockImplementation(async ({category_ids}) => ({
    booked: "50", remaining: "24", total: "74", closed: false, months: [], detail: null,
    following: { month: "2027-01", total: "98" },
    comparison: category_ids?.length ? {months: ["2026-06","2026-07","2026-08","2026-09"], recommended: 3,
      impact: [{path: ["Groceries", "Supermarkets"], without: "50", delta: "20"}],
      scores: [{window: 3, mae: "15"}, {window: 6, mae: "30"}]} : null,
  }));
  const assumptions: MonthlyFinancePlan["assumptions"] = {
    income_override: null, living_override: null, planned_one_off: "0", coverage_confirmed: false,
    living_category_ids: ["groceries", "supermarkets"], income_lookback_months: 3, spending_lookback_months: 6,
    income_estimate: null, living_estimate: "120.00", baseline_months: ["2026-10", "2026-09"],
    living_baseline_allocations: [
      { category_ids: ["expenses", "groceries", "supermarkets"], net: "200.00" },
      { category_ids: ["expenses", "groceries"], net: "40.00" },
    ],
  };
  const data = { month: "2026-12", assumptions } as MonthlyFinancePlan;
  vi.spyOn(api, "forecastSettings").mockResolvedValue(data);
  vi.spyOn(api, "categories").mockResolvedValue([
    { id: "expenses", name: "Expenses" },
    { id: "groceries", name: "Groceries", parent_id: "expenses" },
    { id: "supermarkets", name: "Supermarkets", parent_id: "groceries" },
    { id: "rent", name: "Rent", parent_id: "expenses" },
  ]);
  const save = vi.spyOn(api, "saveForecastSettings").mockResolvedValue({
    ...data, assumptions: { ...assumptions, income_override: "1700", living_category_ids: [] },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><ForecastSettingsPage /></MemoryRouter></QueryClientProvider>);
  const user = userEvent.setup();
  expect(await screen.findByRole("button", {name: "Try 3 months"})).toBeVisible();
  await user.click(screen.getByText("Compare lookback periods"));
  expect(screen.getByText("Groceries › Supermarkets").parentElement).toHaveTextContent(/20,00.*more error/);
  expect(screen.getByText("Projected · 2026-12").parentElement).toHaveTextContent(/74,00/);
  expect(screen.getByText(/Next month at these defaults/).parentElement).toHaveTextContent(/98,00/);
  await user.selectOptions(await screen.findByRole("combobox", { name: "Income estimate" }), "manual");
  await user.type(screen.getByLabelText("Income (€)"), "1700");
  const estimate = screen.getByLabelText("Estimated living expenses per month");
  expect(estimate).toHaveTextContent(/120,00/);
  expect(screen.getByText("No spending in lookback")).toBeInTheDocument();
  await user.click(await screen.findByRole("checkbox", { name: "Groceries" }));
  expect(estimate).toHaveTextContent(/^0,00/);
  await user.click(screen.getByText("Subcategories"));
  const supermarkets = screen.getByRole("checkbox", { name: "Supermarkets" });
  expect(supermarkets).not.toBeChecked();
  await user.click(supermarkets);
  expect(estimate).toHaveTextContent(/100,00/);
  await waitFor(() => expect(preview.mock.calls.at(-1)?.[0].category_ids).toEqual(["supermarkets"]));
  await user.click(supermarkets);
  expect(estimate).toHaveTextContent(/^0,00/);
  expect(save).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Save forecast defaults" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith({
    income_override: "1700", living_override: null, income_lookback_months: 3,
    spending_lookback_months: 6, living_category_ids: [],
  }));
  expect(screen.queryByLabelText("Unpaid one-offs (€)")).toBeNull();
});
