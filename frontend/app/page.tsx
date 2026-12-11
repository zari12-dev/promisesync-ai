"use client";

import Link from "next/link";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { absMoney, day, money } from "@/lib/format";
import { REASON_LABEL, STATUS, rowClass } from "@/lib/status";
import {
  Confidence,
  Empty,
  ErrorNote,
  EventPill,
  Figures,
  InvoiceLink,
  PoRef,
  Loading,
  SectionTitle,
  StatusPill,
} from "@/components/Bits";
import type { InvoiceSummary } from "@/lib/types";

export default function DashboardPage() {
  const stats = useAsync(() => api.stats(), []);
  const invoices = useAsync(() => api.invoices({ limit: 20 }), []);
  const audit = useAsync(() => api.audit({ limit: 8 }), []);

  const error = stats.error ?? invoices.error ?? audit.error;

  if (error) {
    return (
      <>
        <h1 className="text-[clamp(26px,3.4vw,38px)]">Invoice review</h1>
        <ErrorNote
          message={error}
          onRetry={() => {
            stats.reload();
            invoices.reload();
            audit.reload();
          }}
        />
      </>
    );
  }

  if (stats.loading && !stats.data) {
    return (
      <>
        <h1 className="text-[clamp(26px,3.4vw,38px)]">Invoice review</h1>
        <Loading what="Reading the ledger" />
      </>
    );
  }

  const s = stats.data!;
  const empty = s.total_invoices === 0;
  const needsAttention: InvoiceSummary[] = (invoices.data?.items ?? []).filter(
    (invoice) => invoice.status === "overbilled" || invoice.status === "pending_review",
  );

  return (
    <>
      <header>
        <h1 className="text-[clamp(26px,3.4vw,38px)]">
          Every invoice, checked against what was agreed
        </h1>
        <p className="text-mute mt-2 text-[15px] max-w-[62ch]">
          PromiseSync AI reads each supplier invoice against its purchase order and
          against what the supplier promised on the call, word for word. Anything
          billed above either one is held back for a person to decide, and every
          decision is written down and cannot be edited afterwards.
        </p>

        <div className="mt-7">
          <Figures
            items={[
              {
                value: s.overbilled,
                label: "Overbilled",
                tone: "red",
                hint: "Billed above the order or the agreed deal.",
              },
              {
                value: absMoney(s.overbilled_amount),
                label: "At stake",
                tone: "amber",
                hint: "What those invoices would cost if paid.",
              },
              {
                value: s.pending_review,
                label: "Needs a person",
                tone: "teal",
                hint: "Too unclear to settle automatically.",
              },
              {
                value: s.total_invoices - s.overbilled - s.pending_review,
                label: "Cleared",
                tone: "green",
                hint: "Matched the order and the call.",
              },
            ]}
          />
        </div>

        <div className="flex flex-wrap gap-2.5 mt-6">
          <Link href="/upload" className="btn btn-primary no-underline">
            Upload documents
          </Link>
          <Link href="/invoices" className="btn no-underline">
            Open the review queue
          </Link>
        </div>
      </header>

      {empty ? null : (
        <div className="grid gap-x-10 gap-y-9 mt-10 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <section>
            <SectionTitle
              right={
                <Link href="/invoices" className="text-[14px] text-teal no-underline hover:underline">
                  All {s.total_invoices} invoices →
                </Link>
              }
            >
              Needs attention
            </SectionTitle>

            {invoices.loading && !invoices.data ? (
              <Loading />
            ) : needsAttention.length === 0 ? (
              <Empty
                title="Nothing needs attention."
                hint="Every invoice on file matches its purchase order and the agreed deals."
              />
            ) : (
              <table className="ledger stack">
                <thead>
                  <tr>
                    <th>Invoice</th>
                    <th>Vendor</th>
                    <th className="nums">Billed</th>
                    <th className="nums">Expected</th>
                    <th className="nums">Difference</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {needsAttention.map((invoice) => (
                    <tr
                      key={invoice.invoice_number}
                      className={rowClass[STATUS[invoice.status].tone]}
                    >
                      <td data-label="Invoice">
                        <InvoiceLink invoiceNumber={invoice.invoice_number} />
                        <div className="text-[13px]"><PoRef po={invoice.po_number} /></div>
                      </td>
                      <td data-label="Vendor">{invoice.vendor}</td>
                      <td data-label="Billed" className="nums">
                        {money(invoice.total_due)}
                      </td>
                      <td data-label="Expected" className="nums text-mute">
                        {money(invoice.expected_amount)}
                      </td>
                      <td data-label="Difference" className="nums">
                        {Number(invoice.variance ?? 0) > 0 ? (
                          <span className="text-red font-semibold">
                            {absMoney(invoice.variance)}
                          </span>
                        ) : (
                          <span className="text-mute">—</span>
                        )}
                      </td>
                      <td data-label="Status">
                        <StatusPill status={invoice.status} />
                        {invoice.reason_code ? (
                          <div className="text-[13px] text-mute mt-1">
                            {REASON_LABEL[invoice.reason_code]}
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <aside>
            <SectionTitle
              right={
                <Link href="/audit" className="text-[14px] text-teal no-underline hover:underline">
                  Full trail →
                </Link>
              }
            >
              Latest activity
            </SectionTitle>

            {audit.loading && !audit.data ? (
              <Loading />
            ) : (audit.data ?? []).length === 0 ? (
              <Empty title="Nothing recorded yet." />
            ) : (
              <ol className="list-none p-0 m-0">
                {(audit.data ?? []).map((event) => (
                  <li key={event.id} className="py-3 border-b border-rule">
                    <EventPill type={event.event_type} />
                    <p className="m-0 mt-1.5 text-[14px]">{event.message}</p>
                    <p className="m-0 text-[13px] text-mute nums">
                      {day(event.created_at)} · {event.actor}
                    </p>
                  </li>
                ))}
              </ol>
            )}

            <div className="mt-7">
              <SectionTitle>Reading quality</SectionTitle>
              <p className="text-[13px] text-mute mt-0 mb-3">
                Below 90% a person decides.
              </p>
              {(invoices.data?.items ?? []).slice(0, 5).map((invoice) => (
                <div
                  key={invoice.invoice_number}
                  className="flex items-center justify-between gap-3 py-2 border-b border-rule text-[14px]"
                >
                  <InvoiceLink invoiceNumber={invoice.invoice_number} />
                  <Confidence value={invoice.extraction_confidence} />
                </div>
              ))}
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
