import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { ImportsPage } from "@/pages/imports";

vi.mock("@/lib/api", () => ({
  api: {
    previewImport: vi.fn(),
    commitImport: vi.fn(),
  },
}));

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={queryClient}><ImportsPage /></QueryClientProvider>);
}

describe("ImportsPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows each supported bank's export formats in its own dialog", async () => {
    Object.defineProperties(HTMLDialogElement.prototype, {
      showModal: { configurable: true, value: function (this: HTMLDialogElement) { this.open = true; } },
      close: { configurable: true, value: function (this: HTMLDialogElement) { this.open = false; } },
    });
    const user = userEvent.setup();
    const { container } = renderPage();
    expect(container.querySelector('input[type="file"]')).toHaveAttribute("accept", ".csv,.zip");

    await user.click(screen.getByRole("button", { name: /Sparkasse/ }));
    const sparkasse = within(screen.getByRole("dialog", { name: "Sparkasse import formats" }));
    expect(sparkasse.getByText(/CAMT\.052\.001\.08/)).toBeVisible();
    expect(sparkasse.getByText(/categorized transactions/i)).toBeVisible();
    await user.click(sparkasse.getByRole("button", { name: "Close dialog" }));

    await user.click(screen.getByRole("button", { name: /Revolut/ }));
    const revolut = screen.getByRole("dialog", { name: "Revolut import formats" });
    expect(within(revolut).getByText("Account statement")).toBeVisible();
    fireEvent(revolut, new Event("cancel", { cancelable: true }));
    expect(revolut).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /PayPal/ }));
    expect(within(screen.getByRole("dialog", { name: "PayPal import formats" }))
      .getByText("Activity report")).toBeVisible();
    expect(api.previewImport).not.toHaveBeenCalled();
  });

  it("renders the normalized backend preview shape and full record count", async () => {
    vi.mocked(api.previewImport).mockResolvedValue({
      batch_id: "batch-1",
      status: "preview",
      summary: { record_count: 414, finalized_count: 414, non_finalized_count: 0 },
      duplicate_count: 2,
      warnings: [],
      items: [{
        institution: "sparkasse",
        format_key: "sparkasse_camt052_v8",
        account_name: "Primary account",
        source_uid: "camt:one",
        posting_date: "2026-11-11",
        description: "Anonymized transaction",
        amount: "-12.34",
        currency: "EUR",
        status: "booked",
        transaction_type: "expense",
        potential_duplicate: false,
        needs_review: true,
      }],
      transfer_candidates: [],
    });

    const user = userEvent.setup();
    const { container } = renderPage();
    const input = container.querySelector<HTMLInputElement>('input[type="file"]');
    expect(input).not.toBeNull();
    await user.upload(input!, new File(["sample"], "statement.zip", { type: "application/zip" }));
    await user.click(screen.getByRole("button", { name: /build import preview/i }));

    expect(await screen.findByText("414")).toBeInTheDocument();
    expect(screen.getByText("Anonymized transaction")).toBeInTheDocument();
    expect(screen.getByText("Review")).toBeInTheDocument();
    expect(api.previewImport).toHaveBeenCalledTimes(1);
  });
});

