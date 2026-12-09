"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { absMoney, day, money, sign } from "@/lib/format";
import { REASON_LABEL, STATUS, STATUS_ORDER } from "@/lib/status";
import {
  Confidence,
  Empty,
  ErrorNote,
  InvoiceLink,
  Loading,
  StatusPill,
} from "@/components/Bits";
import type { InvoiceStatus } from "@/lib/types";

type Filter = InvoiceStatus | "all";

// The queue grows without limit, so only a window is fetched at a time
const PAGE = 50;

export default function InvoicesPage() {
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");

  // How many rows we have asked the API for — not how many pass the filters below
  const [fetchLimit, setFetchLimit] = useState(PAGE);
  const { data, error, loading, reload } = useAsync(
    () => api.invoices({ limit: fetchLimit }),
    [fetchLimit],
  );
  const invoices = data?.items ?? [];
  const total = data?.total ?? invoices.length;

  // Counted by the database over the whole organisation. Counting the loaded
  // rows instead would understate every tab the moment paging kicks in.
  const stats = useAsync(() => api.stats(), []);
  const counts = useMemo(() => {
    const tally: Record<string, number> = {
      all: stats.data?.total_invoices ?? invoices.length,
    };
    for (const status of STATUS_ORDER) {
      tally[status] =
        stats.data?.by_status?.[status] ??
        invoices.filter((invoice) => invoice.status === status).length;
    }
    return tally;
  }, [invoices, stats.data]);

  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return invoices.filter((invoice) => {
      if (filter !== "all" && invoice.status !== filter) return false;
      if (!needle) return true;
      return [invoice.invoice_number, invoice.vendor, invoice.po_number]
        .join(" ")
        .toLowerCase()
        .includes(needle);
    });
  }, [invoices, filter, search]);

  const tabs: { key: Filter; label: string }[] = [
    { key: "all", label: "All" },
    ...STATUS_ORDER.map((status) => ({ key: status as Filter, label: STATUS[status].label })),
  ];

  return (
    <>
      <header>
        <h1 className="text-[clamp(28px,3.6vw,40px)]">Review queue</h1>
        <p className="text-mute mt-3 max-w-[68ch]">
          Worst first. An invoice is overbilled when it asks for more than the purchase
          order and the agreed deals allow; it is pending review when something could not
          be settled by the rules alone.
        </p>
      </header>

      <div className="flex flex-wrap items-center gap-2 mt-7 mb-4">
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Filter by status">
          {tabs.map((tab) => {
            const active = filter === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setFilter(tab.key)}
                className={`btn btn-sm ${active ? "!bg-ink !text-bg !border-ink" : ""}`}
              >
                {tab.label} · {counts[tab.key] ?? 0}
              </button>
            );
          })}
        </div>

        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search invoice, vendor or PO"
          aria-label="Search invoices"
          className="field ml-auto max-w-[270px]"
        />
      </div>

      {error ? <ErrorNote message={error} onRetry={reload} /> : null}

      {loading && !data ? (
        <Loading what="Loading the queue" />
      ) : invoices.length === 0 ? (
        <Empty
          title="No invoices on file yet."
          hint={
            <Link href="/upload" className="text-teal no-underline hover:underline">
              Upload a purchase order export, the call transcripts and some invoices →
            </Link>
          }
        />
      ) : shown.length === 0 ? (
        <Empty title="Nothing matches that filter." />
      ) : (
        <table className="ledger stack">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Vendor</th>
              <th className="nums">Due</th>
              <th className="nums">Billed</th>
              <th className="nums">Expected</th>
              <th className="nums">Difference</th>
              <th>Read</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((invoice) => {
              const direction = sign(invoice.variance);
              return (
                <tr key={invoice.invoice_number}>
                  <td data-label="Invoice">
                    <InvoiceLink invoiceNumber={invoice.invoice_number} />
                    <div className="text-[13px] text-mute">{invoice.po_number}</div>
                  </td>
                  <td data-label="Vendor">{invoice.vendor}</td>
                  <td data-label="Due" className="nums whitespace-nowrap">
                    {day(invoice.due_date)}
                  </td>
                  <td data-label="Billed" className="nums font-medium">
                    {money(invoice.total_due)}
                  </td>
                  <td data-label="Expected" className="nums text-mute">
                    {money(invoice.expected_amount)}
                  </td>
                  <td data-label="Difference" className="nums">
                    {direction > 0 ? (
                      <span className="text-red font-semibold">
                        {absMoney(invoice.variance)} over
                      </span>
                    ) : direction < 0 ? (
                      <span className="text-amber font-semibold">
                        {absMoney(invoice.variance)} under
                      </span>
                    ) : (
                      <span className="text-mute">No difference</span>
                    )}
                  </td>
                  <td data-label="Read">
                    <Confidence value={invoice.extraction_confidence} />
                  </td>
                  <td data-label="Status">
                    <StatusPill status={invoice.status} />
                    {invoice.reason_code ? (
                      <div className="text-[13px] text-mute mt-1">
                        {REASON_LABEL[invoice.reason_code]}
                      </div>
                    ) : null}
                    {invoice.needs_signoff ? (
                      <div className="text-[13px] text-amber mt-1">Sign-off required</div>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {data?.hasMore ? (
        <div className="flex flex-wrap items-center gap-3 mt-6">
          <button
            type="button"
            className="btn"
            disabled={loading}
            onClick={() => setFetchLimit((count) => count + PAGE)}
          >
            {loading ? "Loading…" : `Show more`}
          </button>
          <span className="text-[14px] text-mute nums">
            {invoices.length} of {total} loaded
          </span>
        </div>
      ) : total > PAGE ? (
        <p className="text-[14px] text-mute mt-6 nums">All {total} shown.</p>
      ) : null}
    </>
  );
}
