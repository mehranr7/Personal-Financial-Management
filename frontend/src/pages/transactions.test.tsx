import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "@/lib/api";
import { TransactionsPage } from "@/pages/transactions";
import type { Transaction } from "@/types/finance";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("opens a viewport modal with reachable actions and restores the ledger on close", async () => {
  const nativeModal = vi.fn(function (this: HTMLDialogElement) {
    this.open = true;
  });
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value: nativeModal },
    close: { configurable: true, value: function (this: HTMLDialogElement) { this.open = false; } },
  });
  const transaction: Transaction = {
    id: "purchase", account_id: "account", posting_date: "2026-11-02", amount: "-18.50",
    currency: "EUR", transaction_type: "expense", status: "booked", is_finalized: true,
    description: "Example source record", merchant_name: "Example merchant",
    category_id: "woolworth", category_name: "Woolworth",
  };
  vi.spyOn(api, "transactions").mockResolvedValue({ items: [transaction], total: 1, page: 1, page_size: 25 });
  vi.spyOn(api, "categories").mockResolvedValue([
    { id: "travel", name: "Travel" },
    { id: "groceries", name: "Groceries" },
    { id: "bank-fees", name: "Bank fees" },
    { id: "expenses", name: "Expenses" },
    { id: "home", name: "Home", parent_id: "expenses" },
    { id: "household", name: "Household goods", parent_id: "home" },
    { id: "woolworth", name: "Woolworth", parent_id: "household" },
  ]);
  vi.spyOn(api, "accounts").mockResolvedValue([]);
  const save = vi.spyOn(api, "updateTransaction").mockResolvedValue(transaction);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><TransactionsPage /></MemoryRouter></QueryClientProvider>);

  const user = userEvent.setup();
  const categoryCell = await screen.findByRole("cell", { name: /Home › Household goods.*Woolworth/ });
  expect(within(categoryCell).getByText("Home › Household goods")).toBeVisible();
  expect(screen.getByText(/· Home › Household goods › Woolworth/)).toBeInTheDocument();
  const trigger = (await screen.findAllByRole("button", { name: /example merchant/i }))[0];
  await user.click(trigger);
  const dialog = within(screen.getByRole("dialog", { name: "Example merchant" }));
  expect(nativeModal).toHaveBeenCalledOnce();
  expect(document.documentElement.style.overflow).toBe("hidden");
  expect(dialog.getByRole("button", { name: "Close transaction details" })).toHaveFocus();
  expect(dialog.getByRole("button", { name: "Save classification" })).toBeVisible();
  await user.click(dialog.getByRole("button", { name: "Split transaction" }));
  expect(dialog.getByRole("button", { name: "Save split" })).toBeVisible();
  const splitCategory = within(dialog.getByRole("combobox", { name: "Split 1 category" }));
  expect(splitCategory.getAllByRole("option").map((option) => option.textContent))
    .toEqual(["Choose category", "Bank fees", "Expenses", "Groceries", "Home", "Home › Household goods", "Home › Household goods › Woolworth", "Travel"]);
  await user.click(dialog.getByRole("button", { name: "Back to classification" }));
  await user.selectOptions(dialog.getByLabelText("Category"), "groceries");
  await user.click(dialog.getByRole("button", { name: "Save classification" }));
  expect(save).toHaveBeenCalledWith("purchase", expect.objectContaining({ category_id: "groceries" }));

  const modal = screen.getByRole("dialog");
  fireEvent(modal, new Event("cancel", { cancelable: true, bubbles: true }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.documentElement.style.overflow).toBe("");
  expect(trigger).toHaveFocus();
});

it("sorts the filtered ledger by column and returns to the first page", async () => {
  const transaction: Transaction = {
    id: "purchase", account_id: "account", posting_date: "2026-11-02", amount: "-18.50",
    currency: "EUR", transaction_type: "expense", status: "booked", is_finalized: true,
    description: "Example source record",
  };
  const load = vi.spyOn(api, "transactions").mockResolvedValue({ items: [transaction], total: 26, page: 1, page_size: 25 });
  vi.spyOn(api, "categories").mockResolvedValue([]);
  vi.spyOn(api, "accounts").mockResolvedValue([]);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><TransactionsPage /></MemoryRouter></QueryClientProvider>);
  const user = userEvent.setup();

  await user.selectOptions(screen.getByLabelText("Filter status"), "booked");
  await user.click(await screen.findByRole("button", { name: "Next page" }));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2, status: "booked" })));
  const amount = screen.getByRole("columnheader", { name: "Amount" });
  await user.click(within(amount).getByRole("button"));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, status: "booked", sort_by: "amount", sort_direction: "desc" })));
  expect(amount).toHaveAttribute("aria-sort", "descending");
  await user.click(within(amount).getByRole("button"));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith(expect.objectContaining({ sort_by: "amount", sort_direction: "asc" })));
  expect(amount).toHaveAttribute("aria-sort", "ascending");
});
