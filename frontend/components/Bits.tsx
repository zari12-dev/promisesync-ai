"use client";

import Link from "next/link";
import { pillClass, textClass, STATUS, eventInfo, type Tone } from "@/lib/status";
import type { InvoiceStatus } from "@/lib/types";

export function StatusPill({ status }: { status: InvoiceStatus }) {
  const info = STATUS[status];
  return <span className={pillClass[info.tone]}>{info.label}</span>;
}

export function EventPill({ type }: { type: string }) {
  const info = eventInfo(type);
  return <span className={pillClass[info.tone]}>{info.label}</span>;
}

export function Tag({ tone = "mute", children }: { tone?: Tone; children: React.ReactNode }) {
  return <span className={pillClass[tone]}>{children}</span>;
}

/** The ruled figures row from the ledger: a number, then what it counts. */
export function Figures({
  items,
}: {
  items: {
    value: React.ReactNode;
    label: string;
    tone?: Tone;
    hint?: string;
  }[];
}) {
  return (
    <div className="statgrid">
      {items.map((item) => {
        // A count of zero is good news here, not an alarm. Colouring it like
        // one teaches people to ignore the colour.
        const quiet = item.value === 0 || item.value === "0";
        return (
          <div
            key={item.label}
            className={[
              "statcard",
              item.tone ? `t-${item.tone}` : "",
              quiet ? "quiet" : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            <b>{item.value}</b>
            <span>{item.label}</span>
            {item.hint ? <em>{item.hint}</em> : null}
          </div>
        );
      })}
    </div>
  );
}

export function SectionTitle({
  children,
  right,
}: {
  children: React.ReactNode;
  right?: React.ReactNode;
}) {
  return (
    <div className="ruled flex flex-wrap items-baseline justify-between gap-3 mb-3">
      <h2 className="text-[21px]">{children}</h2>
      {right}
    </div>
  );
}

export function Empty({ title, hint }: { title: string; hint?: React.ReactNode }) {
  return (
    <div className="py-12 text-center">
      <p className="text-ink">{title}</p>
      {hint ? <p className="text-mute text-[14px] mt-1.5">{hint}</p> : null}
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <p className="py-12 text-center text-mute" role="status">
      {what}…
    </p>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      className="card bg-redbg my-4 flex flex-wrap items-center gap-3"
      role="alert"
    >
      <p className="text-red m-0 flex-1 min-w-[220px] text-[15px]">{message}</p>
      {onRetry ? (
        <button type="button" className="btn btn-sm" onClick={onRetry}>
          Try again
        </button>
      ) : null}
    </div>
  );
}

/** The PO an invoice names, or a plain statement that it names none. */
export function PoRef({ po }: { po: string | null }) {
  if (po) return <span className="text-mute">{po}</span>;
  return (
    <span className="text-amber font-medium" title="This invoice carries no purchase order number">
      No purchase order
    </span>
  );
}

export function InvoiceLink({ invoiceNumber }: { invoiceNumber: string }) {
  return (
    <Link
      href={`/invoices/${encodeURIComponent(invoiceNumber)}`}
      className="font-semibold text-teal no-underline hover:underline"
    >
      {invoiceNumber}
    </Link>
  );
}

/** A quote from a call, shown word for word — the evidence behind a deal. */
export function Quote({ children, by }: { children: React.ReactNode; by?: string }) {
  return (
    <blockquote className="m-0 border-l-2 border-rule pl-3 py-0.5 text-[14px] italic text-mute">
      “{children}”
      {by ? <footer className="not-italic text-[13px] mt-1">— {by}</footer> : null}
    </blockquote>
  );
}

/** A small confidence meter. Below 90% the rules demand a human check. */
export function Confidence({ value }: { value: number }) {
  const low = value < 0.9;
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span
        aria-hidden="true"
        className="inline-block w-[42px] h-1.5 rounded-full bg-rule overflow-hidden"
      >
        <span
          className={`block h-full rounded-full ${low ? "bg-amber" : "bg-teal"}`}
          style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }}
        />
      </span>
      <span className={`nums text-[13px] ${low ? "text-amber" : "text-mute"}`}>
        {Math.round(value * 100)}%
      </span>
    </span>
  );
}
