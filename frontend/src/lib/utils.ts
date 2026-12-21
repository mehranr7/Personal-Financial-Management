import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";
import type { SpendingReviewReason } from "@/types/finance";

export const spendingReviewLabels: Record<SpendingReviewReason, string> = {
  marketplace: "Marketplace orders without item details",
  bank_payment: "Bank payments with unclear purpose",
  cash: "Cash withdrawals with no purchase details",
  named_payee: "Payee or description with unclear purpose",
  missing_details: "Payments missing payee and purchase details",
  legacy: "Legacy categories to review",
};

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatMoney(
  value: string | number | null | undefined,
  currency = "EUR",
  options?: Intl.NumberFormatOptions,
) {
  const amount = typeof value === "string" ? Number(value) : value ?? 0;
  return new Intl.NumberFormat("de-DE", {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    ...options,
  }).format(Number.isFinite(amount) ? amount : 0);
}

export function formatDate(value: string | null | undefined, withYear = true) {
  if (!value) return "—";
  const date = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    ...(withYear ? { year: "numeric" } : {}),
  }).format(date);
}

export function percent(value: string | number | null | undefined, digits = 0) {
  const number = typeof value === "string" ? Number(value) : value ?? 0;
  return `${(Number.isFinite(number) ? number : 0).toFixed(digits)}%`;
}

export function titleCase(value: string | null | undefined) {
  if (!value) return "Unknown";
  return value
    .replace(/[_-]/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function byPaymentAmount(
  a: { amount: string; due: string; booked_date?: string },
  b: { amount: string; due: string; booked_date?: string },
) {
  return Number(b.amount) - Number(a.amount)
    || (a.booked_date ?? a.due).localeCompare(b.booked_date ?? b.due);
}
