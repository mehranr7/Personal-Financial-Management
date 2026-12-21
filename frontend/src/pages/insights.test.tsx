import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import InsightsPage from "./insights";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("shows source records, filters findings and asks about the selected month locally", async () => {
  const user = userEvent.setup();
  vi.spyOn(api, "insights").mockResolvedValue({
    month: "2024-05", summary: "Monthly summary text", actual: {}, projected: null,
    balance: null, model: true, history: [], outlook: [],
    evidence: { booked: { label: "Bakery", date: "2024-05-01", amount: "-10" } },
    cards: [{ id: "save0", title: "Dining", text: "Check spending", method: "Using monthly averages",
      group: "action", sources: ["booked"], importance: "Normal", confidence: "Estimate", impact: "2" }],
  });
  const ask = vi.spyOn(api, "askInsights").mockResolvedValue({
    ids: ["save0"], facts: ["Source fact"], comment: "Review dining", model: true,
  });
  render(<QueryClientProvider client={new QueryClient()}>
    <MemoryRouter initialEntries={["/insights?month=2024-05"]}><InsightsPage /></MemoryRouter>
  </QueryClientProvider>);
  await user.click(await screen.findByText(/How this was calculated/));
  expect(screen.getByRole("link", { name: /Bakery/ })).toHaveAttribute("href","/transactions?transaction_id=booked");
  await user.click(screen.getByRole("button",{name:/Risks/}));
  expect(screen.queryByText("Dining")).not.toBeInTheDocument();
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByText("What could I cut to save more?"));
  expect(ask).toHaveBeenCalledWith("2024-05","What could I cut to save more?",true);
  expect(await screen.findByText("Source fact")).toBeInTheDocument();
});
