import { describe, expect, it } from "vitest";
import { cn, formatDate, formatMoney, percent, titleCase } from "@/lib/utils";

describe("finance formatting", () => {
  it("formats decimal strings without binary-money arithmetic in the view", () => {
    expect(formatMoney("1234.50", "EUR")).toMatch(/1[.,]234,50\s?€/);
    expect(formatMoney("not-a-number", "EUR")).toContain("0,00");
  });

  it("formats source dates consistently", () => {
    expect(formatDate("2026-11-11")).toBe("11 Nov 2026");
    expect(formatDate(undefined)).toBe("—");
  });

  it("normalizes labels, percentages, and merged classes", () => {
    expect(titleCase("possible_external-funding_duplicate")).toBe("Possible External Funding Duplicate");
    expect(percent("12.345", 1)).toBe("12.3%");
    expect(cn("px-2", "px-4")).toBe("px-4");
  });
});

