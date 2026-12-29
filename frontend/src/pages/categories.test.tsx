import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "@/lib/api";
import { CategoriesPage } from "@/pages/categories";
import { TransactionsPage } from "@/pages/transactions";

afterEach(() => vi.restoreAllMocks());

it("opens only the spending review group the user selected", async () => {
  vi.spyOn(api, "categories").mockResolvedValue([]);
  vi.spyOn(api, "spendingTree").mockResolvedValue({ categories: [], total: "0" });
  vi.spyOn(api, "categoryRules").mockResolvedValue([]);
  vi.spyOn(api, "accounts").mockResolvedValue([]);
  vi.spyOn(api, "localMLStatus").mockResolvedValue({
    mode: "local_ml", status: "not_run", metrics: {}, suggestion_groups: [],
  });
  vi.spyOn(api, "merchantClassificationQueue").mockResolvedValue({
    category_reviews: [{
      id: "sample", date: "2025-11-02", merchant: "Example", currency: "EUR", amount: "12",
      current: ["Home"], suggested: ["Rent"], manual: true, reason: "Verify this payment",
    }],
    summary: { total: 3, classified: 1, high_confidence: 1, needs_review: 2, coverage_percent: 33.3 },
    items: [],
    review_groups: [
      { reason: "marketplace", transaction_count: 1 },
      { reason: "legacy", transaction_count: 1 },
    ],
  });
  const loadTransactions = vi.spyOn(api, "transactions").mockResolvedValue({
    total: 0, page: 1, page_size: 25, items: [],
  });

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/categories"]}>
        <Routes>
          <Route path="/categories" element={<CategoriesPage />} />
          <Route path="/transactions" element={<TransactionsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  const decide = vi.spyOn(api, "decideCategory").mockResolvedValue({ updated: true });
  await user.click(await screen.findByText(/Category checks/));
  expect(screen.getByText("Verify this payment")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Apply" }));
  await waitFor(() => expect(decide.mock.calls[0]?.[0]).toMatchObject({ id: "sample", apply: true }));
  await user.click(await screen.findByRole("link", { name: /legacy categories to review/i }));

  expect(screen.getByRole("heading", { name: "Legacy categories to review" })).toBeVisible();
  await waitFor(() => expect(loadTransactions).toHaveBeenLastCalledWith(
    expect.objectContaining({ classification_gap: "legacy" }),
  ));
  await user.click(screen.getByRole("button", { name: /clear filters/i }));
  await waitFor(() => expect(loadTransactions).toHaveBeenLastCalledWith(
    expect.objectContaining({ classification_gap: undefined }),
  ));
});
