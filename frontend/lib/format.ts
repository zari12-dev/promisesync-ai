/** Formatting money, dates and percentages. Money stays a string end to end. */

import type { Money } from "./types";

const CURRENCY = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** "$850.00". Null and empty render as an em dash. */
export function money(value: Money | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return String(value);
  return CURRENCY.format(amount);
}

/** Money without the leading sign, for "Overbilled by $150.00" style labels. */
export function absMoney(value: Money | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return String(value);
  return CURRENCY.format(Math.abs(amount));
}

/** "−$100.00" for a deduction, "+$150.00" for an overbill. */
export function signedMoney(value: Money | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount) || amount === 0) return CURRENCY.format(0);
  return `${amount > 0 ? "+" : "−"}${CURRENCY.format(Math.abs(amount))}`;
}

export function isZero(value: Money | null | undefined): boolean {
  if (value === null || value === undefined || value === "") return true;
  return Number(value) === 0;
}

export function sign(value: Money | null | undefined): -1 | 0 | 1 {
  const amount = Number(value ?? 0);
  if (!Number.isFinite(amount) || amount === 0) return 0;
  return amount > 0 ? 1 : -1;
}

/** "28 Oct 2026" */
export function day(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value.length <= 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

/** "28 Oct 2026, 14:05" */
export function moment(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** 0.98 -> "98%" */
export function percent(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}

/** "3" from Decimal "3.00", for "3% discount". */
export function plainNumber(value: Money | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return String(value);
  return String(amount);
}
