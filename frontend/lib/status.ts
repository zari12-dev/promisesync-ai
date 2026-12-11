/**
 * The one place that turns a backend code into words and a colour.
 *
 * Presentation only — every decision about *what* a status is comes from
 * app/rules/matching.py. Keeping the wording here means two screens can never
 * describe the same status differently.
 */

import type {
  AuditEventType,
  DealType,
  DecisionAction,
  InvoiceStatus,
  ReasonCode,
  SourceType,
} from "./types";

export type Tone = "red" | "amber" | "green" | "teal" | "mute";

export const pillClass: Record<Tone, string> = {
  red: "pill pill-red",
  amber: "pill pill-amber",
  green: "pill pill-green",
  teal: "pill pill-teal",
  mute: "pill pill-mute",
};

/** The coloured edge on a table row, so a queue can be scanned down one side. */
export const rowClass: Record<Tone, string> = {
  red: "row-red",
  amber: "row-amber",
  green: "row-green",
  teal: "row-teal",
  mute: "",
};

export const textClass: Record<Tone, string> = {
  red: "text-red",
  amber: "text-amber",
  green: "text-green",
  teal: "text-teal",
  mute: "text-mute",
};

interface StatusInfo {
  label: string;
  tone: Tone;
  blurb: string;
}

export const STATUS: Record<InvoiceStatus, StatusInfo> = {
  overbilled: {
    label: "Overbilled",
    tone: "red",
    blurb: "Billed above the order and the deals agreed on calls.",
  },
  pending_review: {
    label: "Pending review",
    tone: "amber",
    blurb: "A person needs to look at this before it is paid.",
  },
  verified: {
    label: "Verified",
    tone: "green",
    blurb: "Matches the order and every agreed deal. No action needed.",
  },
  resolved: {
    label: "Resolved",
    tone: "teal",
    blurb: "A reviewer has decided. The decision is final.",
  },
};

export const STATUS_ORDER: InvoiceStatus[] = [
  "overbilled",
  "pending_review",
  "verified",
  "resolved",
];

export const REASON: Record<ReasonCode, string> = {
  PO_NOT_FOUND:
    "No purchase order matches this invoice, so there is nothing to check it against.",
  OVERBILLED:
    "The supplier billed more than the purchase order and the agreed deals allow.",
  UNCONFIRMED_DEAL:
    "A deal was mentioned on a call but was not firm, or the buyer never accepted it.",
  LOW_CONFIDENCE:
    "The PDF could not be read clearly enough to trust the figures without a check.",
  UNDERBILLED:
    "The supplier billed less than was agreed — worth confirming before paying.",
  AMBIGUOUS_DEAL:
    "A deal was agreed, but this order has several lines and the deal does not say "
    + "which one it applies to. No figure is shown, because any figure would be a guess.",
  CREDIT_NOTE:
    "This document's total is below zero, so it is a credit note rather than a bill. "
    + "It is kept with the invoices so the audit trail is complete, but it is not "
    + "something to approve for payment.",
  INCOMPLETE_READ:
    "Part of this PDF could not be read, so there is nothing to check the "
    + "invoice against. The missing fields are listed below; open the file "
    + "and type in what it says.",
};

export const REASON_LABEL: Record<ReasonCode, string> = {
  PO_NOT_FOUND: "No purchase order",
  OVERBILLED: "Overbilled",
  UNCONFIRMED_DEAL: "Deal not confirmed",
  LOW_CONFIDENCE: "Low read confidence",
  UNDERBILLED: "Underbilled",
  AMBIGUOUS_DEAL: "Deal cannot be priced",
  CREDIT_NOTE: "Credit note, not a bill",
  INCOMPLETE_READ: "Could not be read in full",
};

export const ACTION: Record<DecisionAction, { label: string; blurb: string }> = {
  approve_short_pay: {
    label: "Approve short pay",
    blurb: "Pay the expected amount instead of the invoiced amount, and tell the supplier why.",
  },
  confirm_match: {
    label: "Confirm match",
    blurb: "Confirm the invoice is right after checking it, and close the review.",
  },
};

export const DEAL_TYPE: Record<DealType, string> = {
  credit: "Credit",
  shortfall: "Shortfall",
  percent_discount: "Discount",
};

export const SOURCE: Record<SourceType, string> = {
  teams: "Teams call",
  zoom: "Zoom call",
  meet: "Meet call",
  email: "Email",
};

export const EVENT: Record<AuditEventType, { label: string; tone: Tone }> = {
  DOCUMENT_UPLOADED: { label: "Document uploaded", tone: "mute" },
  DEAL_EXTRACTED: { label: "Deal found", tone: "teal" },
  MATCH_COMPUTED: { label: "Match computed", tone: "mute" },
  DECISION_RECORDED: { label: "Decision recorded", tone: "green" },
  STATUS_CHANGED: { label: "Status changed", tone: "amber" },
  AUDIT_PROOF_GENERATED: { label: "Audit proof", tone: "mute" },
  MEETING_BOOKED: { label: "Call booked", tone: "teal" },
};

export function eventInfo(type: string): { label: string; tone: Tone } {
  return EVENT[type as AuditEventType] ?? { label: type.replace(/_/g, " "), tone: "mute" };
}

/** The headline on the dashboard: states the finding, not the feature. */
export function headline(overbilled: number, pending: number, amount: string): string {
  if (overbilled > 0 && pending > 0) {
    return `${overbilled} invoice${overbilled > 1 ? "s" : ""} overbilled by ${amount}, and ${pending} more need${pending > 1 ? "" : "s"} a look`;
  }
  if (overbilled > 0) {
    return `${overbilled} invoice${overbilled > 1 ? "s are" : " is"} overbilled by ${amount}`;
  }
  if (pending > 0) {
    return `Nothing overbilled — ${pending} invoice${pending > 1 ? "s need" : " needs"} a review`;
  }
  return "Every invoice matches its order";
}
