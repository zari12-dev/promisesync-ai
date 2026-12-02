"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useReviewer } from "@/lib/hooks";
import { absMoney, money } from "@/lib/format";
import { ACTION } from "@/lib/status";
import { ErrorNote } from "@/components/Bits";
import type { InvoiceDetail } from "@/lib/types";

const MIN_CALL_NOTE = 10; // app/rules/matching.py: MIN_CALL_NOTE

export function DecisionForm({
  invoice,
  onDecided,
}: {
  invoice: InvoiceDetail;
  onDecided: (updated: InvoiceDetail) => void;
}) {
  const action = invoice.allowed_action!;
  const info = ACTION[action];
  const { reviewer, setReviewer } = useReviewer();

  const [callNote, setCallNote] = useState("");
  const [signedOff, setSignedOff] = useState(false);
  const [disputeEmail, setDisputeEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const noteLength = callNote.trim().length;
  const noteShort = noteLength < MIN_CALL_NOTE;
  const signoffMissing = invoice.needs_signoff && !signedOff;
  const blocked = noteShort || signoffMissing || busy;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const updated = await api.decide(invoice.invoice_number, {
        action,
        call_note: callNote.trim(),
        signed_off: signedOff,
        dispute_email: disputeEmail.trim() || null,
        decided_by: reviewer.trim() || "reviewer",
      });
      onDecided(updated);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The decision was not saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="card">
      <h3 className="text-[19px] m-0">{info.label}</h3>
      <p className="text-[14px] text-mute m-0 mt-1.5">{info.blurb}</p>

      {action === "approve_short_pay" ? (
        <p className="text-[14px] m-0 mt-3 p-3 rounded-lg bg-surface">
          Pay <strong className="nums">{money(invoice.expected_amount)}</strong> instead of{" "}
          <strong className="nums">{money(invoice.total_due)}</strong> — holding back{" "}
          <strong className="nums text-red">{absMoney(invoice.variance)}</strong>.
        </p>
      ) : null}

      <div className="mt-4">
        <label className="label" htmlFor="reviewer-name">
          Your name
        </label>
        <input
          id="reviewer-name"
          className="field"
          value={reviewer}
          onChange={(event) => setReviewer(event.target.value)}
          placeholder="Recorded against this decision"
        />
      </div>

      <div className="mt-4">
        <label className="label" htmlFor="call-note">
          Call note
        </label>
        <textarea
          id="call-note"
          className="field min-h-[110px] leading-relaxed"
          value={callNote}
          onChange={(event) => setCallNote(event.target.value)}
          placeholder="Who you spoke to, what was agreed, and when."
          aria-describedby="call-note-help"
          required
        />
        <p
          id="call-note-help"
          className={`text-[13px] m-0 mt-1.5 nums ${noteShort ? "text-amber" : "text-mute"}`}
        >
          {noteShort
            ? `${MIN_CALL_NOTE - noteLength} more character${
                MIN_CALL_NOTE - noteLength === 1 ? "" : "s"
              } needed — the rules require at least ${MIN_CALL_NOTE}.`
            : `${noteLength} characters. Long enough.`}
        </p>
      </div>

      {action === "approve_short_pay" ? (
        <div className="mt-4">
          <label className="label" htmlFor="dispute-email">
            Dispute email <span className="font-normal text-mute">(optional)</span>
          </label>
          <textarea
            id="dispute-email"
            className="field min-h-[80px] leading-relaxed"
            value={disputeEmail}
            onChange={(event) => setDisputeEmail(event.target.value)}
            placeholder="The note you are sending the supplier about the short payment."
          />
        </div>
      ) : null}

      {invoice.needs_signoff ? (
        <label className="flex items-start gap-2.5 mt-4 p-3 rounded-lg bg-amberbg cursor-pointer">
          <input
            type="checkbox"
            checked={signedOff}
            onChange={(event) => setSignedOff(event.target.checked)}
            className="mt-1 w-4 h-4 accent-amber shrink-0"
          />
          <span className="text-[14px]">
            <strong>Sign-off required.</strong> This invoice is above $5,000 or was read
            with less than 90% confidence, so a person must take responsibility for the
            decision.
          </span>
        </label>
      ) : null}

      {error ? <ErrorNote message={error} /> : null}

      <div className="flex flex-wrap items-center gap-3 mt-5">
        <button type="submit" className="btn btn-primary" disabled={blocked}>
          {busy ? "Recording…" : info.label}
        </button>
        <span className="text-[13px] text-mute">
          {signoffMissing
            ? "Tick the sign-off to continue."
            : "One decision per invoice, and it cannot be undone."}
        </span>
      </div>
    </form>
  );
}
