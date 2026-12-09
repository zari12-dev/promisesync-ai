"use client";

import Link from "next/link";
import { useCallback, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { pillClass, type Tone } from "@/lib/status";
import { ErrorNote, InvoiceLink, SectionTitle, StatusPill } from "@/components/Bits";
import type { FileOutcome, FileReport, UploadResponse } from "@/lib/types";

const ACCEPT = ".csv,.pdf,.vtt,.eml";

// Must match MAX_UPLOAD_MB on the API. It is checked here as well as there so
// the person gets a sentence rather than the host's bare "413 payload too
// large" — on a serverless host the request is rejected before our code runs,
// so by then there is nobody left to explain it.
const MAX_MB = Number(process.env.NEXT_PUBLIC_MAX_UPLOAD_MB ?? 4);
const MAX_BYTES = MAX_MB * 1024 * 1024;

const KINDS: { ext: string; title: string; detail: string }[] = [
  {
    ext: ".csv",
    title: "Purchase orders",
    detail: "The ERP export: po_number, vendor, item, quantity, unit_price, total_amount…",
  },
  {
    ext: ".vtt",
    title: "Call transcripts",
    detail: "Teams or Zoom WEBVTT files. Credits, shortfalls and discounts are read out of them.",
  },
  {
    ext: ".eml",
    title: "Emails",
    detail:
      "A saved email thread. Promises written down are read the same way as ones said on a call.",
  },
  {
    ext: ".pdf",
    title: "Supplier invoices",
    detail: "The invoice PDF. Checked against its purchase order and the deals above.",
  },
];

const OUTCOME: Record<FileOutcome, { label: string; tone: Tone }> = {
  saved: { label: "Saved", tone: "green" },
  updated: { label: "Updated", tone: "teal" },
  duplicate: { label: "Already on file", tone: "mute" },
  rejected: { label: "Not saved", tone: "red" },
  flagged: { label: "Flagged for a person", tone: "amber" },
  too_large: { label: "Too large", tone: "red" },
};

function mb(bytes: number): string {
  return (bytes / 1024 / 1024).toFixed(1);
}

function ReportCard({ report }: { report: FileReport }) {
  const outcome = OUTCOME[report.outcome] ?? { label: report.outcome, tone: "mute" as Tone };

  return (
    <li className="card mb-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className={pillClass[outcome.tone]}>{outcome.label}</span>
        <code className="text-[14px] font-medium break-all">{report.filename}</code>
        {report.invoice_number ? (
          <span className="ml-auto flex items-center gap-2 text-[14px]">
            <InvoiceLink invoiceNumber={report.invoice_number} />
            {report.status ? <StatusPill status={report.status} /> : null}
          </span>
        ) : null}
      </div>

      <p className="m-0 mt-2 text-[14px]">{report.message}</p>

      {report.po_numbers.length > 0 ? (
        <p className="m-0 mt-1 text-[13px] text-mute">
          Purchase orders: {report.po_numbers.join(", ")}
          {report.deals_found > 0 ? ` · ${report.deals_found} deal(s) read` : ""}
        </p>
      ) : null}

      {report.errors.length > 0 ? (
        <ul className="list-none p-0 m-0 mt-2.5">
          {report.errors.map((message) => (
            <li key={message} className="text-[13px] text-red py-0.5">
              {message}
            </li>
          ))}
        </ul>
      ) : null}

      {report.warnings.length > 0 ? (
        <ul className="list-none p-0 m-0 mt-2.5">
          {report.warnings.map((message) => (
            <li key={message} className="text-[13px] text-amber py-0.5">
              {message}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

export default function UploadPage() {
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [queued, setQueued] = useState<File[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const send = useCallback(async (files: File[]) => {
    if (files.length === 0) return;

    const tooBig = files.filter((file) => file.size > MAX_BYTES);
    if (tooBig.length > 0) {
      const names = tooBig.map((file) => `${file.name} (${mb(file.size)} MB)`).join(", ");
      setError(
        `${names} ${tooBig.length === 1 ? "is" : "are"} over the ${MAX_MB} MB limit. ` +
          "Nothing was uploaded. A scanned invoice can usually be made smaller by " +
          "saving it in black and white, or at a lower resolution.",
      );
      setResult(null);
      return;
    }

    setBusy(true);
    setError(null);
    setQueued(files);
    try {
      setResult(await api.upload(files));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The upload failed.");
      setResult(null);
    } finally {
      setBusy(false);
    }
  }, []);

  const onDrop = useCallback(
    (event: React.DragEvent) => {
      event.preventDefault();
      setDragging(false);
      void send(Array.from(event.dataTransfer.files));
    },
    [send],
  );

  const saved = (result?.reports ?? []).filter((report) => report.ok);
  const failed = (result?.reports ?? []).filter((report) => !report.ok);

  return (
    <>
      <header>
        <h1 className="text-[clamp(28px,3.6vw,40px)]">Upload documents</h1>
        <p className="text-mute mt-3 max-w-[68ch]">
          Drop everything in together. Purchase orders are read first, then the call
          transcripts, then the invoices — so each invoice is always checked against data
          that is already saved, whatever order you drop the files in.
        </p>
      </header>

      <div className="grid gap-x-10 gap-y-8 mt-8 lg:grid-cols-[minmax(0,1fr)_320px]">
        <section>
          <div
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={`rounded-xl border-2 border-dashed px-6 py-12 text-center transition-colors ${
              dragging ? "border-teal bg-tealbg" : "border-rule bg-surface"
            }`}
          >
            <p className="m-0 font-serif text-[22px]">Drop your files here</p>
            <p className="m-0 mt-2 text-mute text-[14px]">
              .csv purchase orders · .vtt calls · .eml emails · .pdf invoices
              <br />
              Up to {MAX_MB} MB per file
            </p>

            <input
              ref={inputRef}
              type="file"
              multiple
              accept={ACCEPT}
              className="sr-only"
              onChange={(event) => {
                void send(Array.from(event.target.files ?? []));
                event.target.value = "";
              }}
            />

            <button
              type="button"
              className="btn btn-primary mt-5"
              disabled={busy}
              onClick={() => inputRef.current?.click()}
            >
              {busy ? `Reading ${queued.length} file(s)…` : "Choose files"}
            </button>
          </div>

          {error ? <ErrorNote message={error} /> : null}

          {result ? (
            <div className="mt-8">
              <SectionTitle
                right={
                  result.invoices_touched.length > 0 ? (
                    <Link
                      href="/invoices"
                      className="text-[14px] text-teal no-underline hover:underline"
                    >
                      Open the review queue →
                    </Link>
                  ) : null
                }
              >
                {saved.length} read, {failed.length} not saved
              </SectionTitle>

              <ul className="list-none p-0 m-0">
                {result.reports.map((report, index) => (
                  <ReportCard key={`${report.filename}-${index}`} report={report} />
                ))}
              </ul>

              {result.invoices_touched.length > 0 ? (
                <p className="text-[14px] text-mute mt-4">
                  Re-checked against their purchase orders and deals:{" "}
                  {result.invoices_touched.map((number, index) => (
                    <span key={number}>
                      {index > 0 ? ", " : ""}
                      <InvoiceLink invoiceNumber={number} />
                    </span>
                  ))}
                  .
                </p>
              ) : null}
            </div>
          ) : null}
        </section>

        <aside>
          <SectionTitle>What can be read</SectionTitle>
          {KINDS.map((kind) => (
            <div key={kind.ext} className="py-3 border-b border-rule">
              <p className="m-0 font-semibold text-[15px]">
                <code className="text-teal">{kind.ext}</code> — {kind.title}
              </p>
              <p className="m-0 mt-1 text-[13px] text-mute">{kind.detail}</p>
            </div>
          ))}

          <p className="text-[13px] text-mute mt-5">
            Uploading the same invoice PDF twice is safe: the file is recognised and
            nothing is duplicated. A scanned PDF with no text layer is kept and flagged
            for a person rather than being matched.
          </p>
        </aside>
      </div>
    </>
  );
}
