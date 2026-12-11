"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { absMoney, day, money, moment } from "@/lib/format";
import { ACTION, REASON, STATUS } from "@/lib/status";
import {
  Confidence,
  Empty,
  ErrorNote,
  EventPill,
  Loading,
  SectionTitle,
  StatusPill,
  Tag,
} from "@/components/Bits";
import { Breakdown, DealCard } from "@/components/Evidence";
import { DecisionForm } from "@/components/DecisionForm";
import type { InvoiceDetail } from "@/lib/types";

const SOURCE_LABEL: Record<string, string> = {
  invoice: "Invoice",
  purchase_order: "Purchase order",
  transcript: "Call transcript",
};

const SOURCE_TONE: Record<string, string> = {
  invoice: "pill-mute",
  purchase_order: "pill-teal",
  transcript: "pill-green",
};

export default function InvoiceDetailPage() {
  const params = useParams<{ invoiceNumber: string }>();
  const invoiceNumber = decodeURIComponent(
    Array.isArray(params.invoiceNumber) ? params.invoiceNumber[0] : params.invoiceNumber,
  );

  const { data, error, loading, reload } = useAsync(
    () => api.invoice(invoiceNumber),
    [invoiceNumber],
  );
  const [invoice, setInvoice] = useState<InvoiceDetail | null>(null);
  const [justDecided, setJustDecided] = useState(false);

  useEffect(() => {
    if (data) setInvoice(data);
  }, [data]);

  const audit = useAsync(
    () => api.audit({ invoiceNumber, limit: 30 }),
    [invoiceNumber, justDecided],
  );
  const files = useAsync(() => api.invoiceDocuments(invoiceNumber), [invoiceNumber]);

  if (error) {
    return (
      <>
        <Breadcrumb invoiceNumber={invoiceNumber} />
        <ErrorNote message={error} onRetry={reload} />
      </>
    );
  }

  if (!invoice) {
    return (
      <>
        <Breadcrumb invoiceNumber={invoiceNumber} />
        {loading ? <Loading what={`Loading ${invoiceNumber}`} /> : <Empty title="Not found." />}
      </>
    );
  }

  const status = STATUS[invoice.status];
  const po = invoice.purchase_order;

  return (
    <>
      <Breadcrumb invoiceNumber={invoiceNumber} />

      <header className="mt-4">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-[clamp(28px,3.6vw,40px)] m-0">{invoice.invoice_number}</h1>
          <StatusPill status={invoice.status} />
          {invoice.needs_signoff ? <Tag tone="amber">Sign-off required</Tag> : null}
        </div>

        <p className="text-mute mt-3 max-w-[70ch]">
          {invoice.vendor} · {invoice.po_number ?? "no purchase order"} · invoiced{" "}
          {day(invoice.invoice_date)}, due{" "}
          {day(invoice.due_date)}
          {invoice.payment_terms ? ` · ${invoice.payment_terms}` : ""}
        </p>

        <p className="mt-3 max-w-[70ch]">
          {invoice.reason_code ? REASON[invoice.reason_code] : status.blurb}
        </p>

        <div className="flex flex-wrap gap-2.5 mt-5">
          <a
            href={api.proofUrl(invoice.invoice_number)}
            target="_blank"
            rel="noopener"
            className="btn no-underline"
          >
            Audit proof
          </a>
        </div>

        {justDecided ? (
          <p className="card bg-greenbg mt-4 text-[15px] flash">
            Decision recorded. This invoice is resolved and the audit trail below has been
            updated.
          </p>
        ) : null}
      </header>

      {invoice.missing.length > 0 ? (
        <section className="card mt-6 border-l-4 border-l-amber">
          <h2 className="m-0 text-[15px] font-semibold text-amber">
            {invoice.missing.length === 1
              ? "One field could not be read from this PDF"
              : `${invoice.missing.length} fields could not be read from this PDF`}
          </h2>
          <p className="mt-2 mb-3 text-[14px] text-mute max-w-[62ch]">
            Nothing has been guessed to fill these in, and no verdict has been
            reached on figures that are not there. Open the file under{" "}
            <strong>Source documents</strong> below and type in what it says.
          </p>
          <ul className="list-none p-0 m-0 flex flex-wrap gap-2">
            {invoice.missing.map((gap) => (
              <li key={gap} className="pill pill-amber">
                {gap}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <div className="mt-8">
        <SectionTitle>How the figures were reached</SectionTitle>
        <div className="max-w-[640px]">
          <Breakdown steps={invoice.breakdown} />
        </div>
      </div>

      <div className="grid gap-x-10 gap-y-9 mt-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section>
          <SectionTitle>What the supplier billed</SectionTitle>
          <table className="ledger stack">
            <thead>
              <tr>
                <th>Description</th>
                <th className="nums">Qty</th>
                <th className="nums">Unit</th>
                <th className="nums">Amount</th>
              </tr>
            </thead>
            <tbody>
              {invoice.lines.map((line, index) => (
                <tr key={`${line.description}-${index}`}>
                  <td data-label="Item">{line.description}</td>
                  <td data-label="Qty" className="nums">
                    {line.quantity}
                  </td>
                  <td data-label="Unit" className="nums">
                    {money(line.unit_price)}
                  </td>
                  <td data-label="Amount" className="nums">
                    {money(line.amount)}
                  </td>
                </tr>
              ))}
              <tr className="hover:bg-transparent">
                <td colSpan={3} data-label="Subtotal" className="text-mute">
                  Subtotal
                </td>
                <td className="nums text-mute">{money(invoice.subtotal)}</td>
              </tr>
              <tr className="hover:bg-transparent">
                <td colSpan={3} data-label="Tax" className="text-mute">
                  Tax
                </td>
                <td className="nums text-mute">{money(invoice.tax)}</td>
              </tr>
              <tr className="hover:bg-transparent">
                <td colSpan={3} data-label="Total due" className="font-semibold">
                  Total due
                </td>
                <td className="nums font-semibold">{money(invoice.total_due)}</td>
              </tr>
            </tbody>
          </table>

          <div className="flex items-center justify-between gap-3 mt-4 text-[14px]">
            <span className="text-mute">
              Read from <code className="break-all">{invoice.source_file}</code>
            </span>
            <Confidence value={invoice.extraction_confidence} />
          </div>
        </section>

        <section>
          <SectionTitle>What was ordered</SectionTitle>
          {po ? (
            <dl className="card m-0 grid grid-cols-[auto_1fr] gap-x-5 gap-y-2.5 text-[15px]">
              <Row label="Purchase order" value={po.po_number} />
              <Row label="Vendor" value={po.vendor} />
              <Row label="Item" value={po.item} />
              <Row label="Quantity" value={String(po.quantity)} nums />
              <Row label="Unit price" value={money(po.unit_price)} nums />
              <Row label="Order total" value={money(po.total_amount)} nums strong />
              <Row label="ERP status" value={po.status} />
              <Row label="Raised" value={day(po.created_date)} nums />
            </dl>
          ) : (
            <div className="card bg-amberbg">
              <p className="m-0 text-[15px]">
                {invoice.po_number
                  ? `No purchase order on file for ${invoice.po_number}.`
                  : "This invoice carries no purchase order number, so there is nothing to check it against."}
              </p>
              <p className="m-0 mt-2 text-[14px] text-mute">
                Upload the ERP export that contains it, and this invoice will be re-checked
                automatically.
              </p>
              <Link href="/upload" className="btn btn-sm mt-3 no-underline">
                Upload purchase orders
              </Link>
            </div>
          )}


          <div className="mt-8">
            <SectionTitle>
              Deals found on calls{invoice.deals.length > 0 ? ` · ${invoice.deals.length}` : ""}
            </SectionTitle>
            {invoice.deals.length === 0 ? (
              <Empty
                title={
                  invoice.calls_read > 0
                    ? `${invoice.calls_read} call${
                        invoice.calls_read === 1 ? "" : "s"
                      } read for this order, and no promise was made.`
                    : "No call has been read for this purchase order."
                }
                hint={
                  invoice.calls_read > 0
                    ? "The transcript is below. Read it yourself rather than taking our word for it."
                    : "Nothing has been checked against a conversation. Only what a supplier said word for word in a Teams or Zoom transcript counts."
                }
              />
            ) : (
              <ul className="list-none p-0 m-0">
                {invoice.deals.map((deal) => (
                  <DealCard key={deal.id} deal={deal} />
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>

      <div className="grid gap-x-10 gap-y-9 mt-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section>
          <SectionTitle>Decision</SectionTitle>

          {invoice.decision ? (
            <div className="card">
              <div className="flex flex-wrap items-center gap-2.5">
                <Tag tone="green">Recorded</Tag>
                <strong>{ACTION[invoice.decision.action].label}</strong>
              </div>
              <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-2.5 mt-4 text-[15px]">
                <Row label="Decided by" value={invoice.decision.decided_by} />
                <Row label="When" value={moment(invoice.decision.decided_at)} nums />
                <Row label="Was" value={STATUS[invoice.decision.from_status].label} />
                <Row
                  label="Short-paid"
                  value={
                    invoice.decision.variance && Number(invoice.decision.variance) !== 0
                      ? absMoney(invoice.decision.variance)
                      : "Nothing withheld"
                  }
                  nums
                />
                <Row
                  label="Signed off"
                  value={invoice.decision.signed_off ? "Yes" : "Not required"}
                />
              </dl>
              <div className="mt-4">
                <p className="label">Call note</p>
                <p className="m-0 text-[15px] whitespace-pre-wrap">
                  {invoice.decision.call_note}
                </p>
              </div>
              {invoice.decision.dispute_email ? (
                <div className="mt-4">
                  <p className="label">Dispute email</p>
                  <p className="m-0 text-[14px] text-mute whitespace-pre-wrap">
                    {invoice.decision.dispute_email}
                  </p>
                </div>
              ) : null}
            </div>
          ) : invoice.allowed_action ? (
            <DecisionForm
              invoice={invoice}
              onDecided={(updated) => {
                setInvoice(updated);
                setJustDecided(true);
                audit.reload();
              }}
            />
          ) : (
            <div className="card bg-greenbg">
              <p className="m-0 text-[15px]">
                <strong>No decision needed.</strong> {status.blurb}
              </p>
            </div>
          )}
        </section>

        <section>
          <SectionTitle>Source documents</SectionTitle>
          <p className="text-[14px] text-mute mt-0 mb-3">
            The files behind this verdict. Open the transcript to read the
            supplier&apos;s promise in their own words, rather than ours.
          </p>

          {invoice.sources.length === 0 ? (
            <Empty
              title="No file is held for this invoice."
              hint="Invoices uploaded before file storage was added were parsed and discarded."
            />
          ) : (
            <ul className="list-none p-0 m-0 mb-8 grid gap-2">
              {invoice.sources.map((file) => (
                <li
                  key={`${file.role}-${file.filename}`}
                  className="card flex flex-wrap items-center gap-x-3 gap-y-1.5"
                >
                  <span className={`pill ${SOURCE_TONE[file.role] ?? "pill-mute"}`}>
                    {SOURCE_LABEL[file.role] ?? file.role}
                  </span>

                  {file.document_id === null ? (
                    <span className="break-all text-mute">{file.filename}</span>
                  ) : (
                    <a
                      href={api.documentUrl(file.document_id)}
                      target="_blank"
                      rel="noopener"
                      className="text-teal no-underline hover:underline break-all font-medium"
                    >
                      {file.filename}
                    </a>
                  )}

                  {file.size_bytes !== null ? (
                    <span className="text-[13px] text-mute nums ml-auto">
                      {(file.size_bytes / 1024).toFixed(1)} kB
                    </span>
                  ) : (
                    <span className="text-[13px] text-amber ml-auto">
                      File not kept
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}

          <SectionTitle>Audit trail for this invoice</SectionTitle>
          {audit.loading && !audit.data ? (
            <Loading />
          ) : (audit.data ?? []).length === 0 ? (
            <Empty title="Nothing recorded yet." />
          ) : (
            <ol className="list-none p-0 m-0">
              {(audit.data ?? []).map((event) => (
                <li key={event.id} className="py-3 border-b border-rule">
                  <div className="flex flex-wrap items-center gap-2">
                    <EventPill type={event.event_type} />
                    <span className="text-[13px] text-mute nums ml-auto">
                      {moment(event.created_at)}
                    </span>
                  </div>
                  <p className="m-0 mt-1.5 text-[14px]">{event.message}</p>
                  <p className="m-0 text-[13px] text-mute">by {event.actor}</p>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    </>
  );
}

function Breadcrumb({ invoiceNumber }: { invoiceNumber: string }) {
  return (
    <p className="m-0 text-[14px] text-mute">
      <Link href="/invoices" className="text-teal no-underline hover:underline">
        Review queue
      </Link>{" "}
      / {invoiceNumber}
    </p>
  );
}

function Row({
  label,
  value,
  nums,
  strong,
}: {
  label: string;
  value: string;
  nums?: boolean;
  strong?: boolean;
}) {
  return (
    <>
      <dt className="text-mute text-[14px] whitespace-nowrap">{label}</dt>
      <dd
        className={`m-0 ${nums ? "nums" : ""} ${strong ? "font-semibold" : ""}`}
      >
        {value}
      </dd>
    </>
  );
}
