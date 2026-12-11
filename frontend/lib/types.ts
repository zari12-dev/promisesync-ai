/**
 * TypeScript mirrors of the backend schemas.
 *
 * Values match app/schemas/common.py and app/schemas/api.py exactly. Money is
 * a `string` on purpose: the backend stores Numeric(12,2) and serialises it as
 * a JSON string, so parsing it into a float here would lose the precision the
 * matching rules are careful about. Format it, never arithmetic on it.
 */

export type Money = string;

export type InvoiceStatus = "overbilled" | "pending_review" | "verified" | "resolved";

export type ReasonCode =
  | "PO_NOT_FOUND"
  | "OVERBILLED"
  | "UNCONFIRMED_DEAL"
  | "LOW_CONFIDENCE"
  | "UNDERBILLED"
  | "AMBIGUOUS_DEAL"
  | "CREDIT_NOTE"
  | "INCOMPLETE_READ";

export type DealType = "credit" | "shortfall" | "percent_discount";

export type SourceType = "teams" | "zoom" | "meet" | "email";

export type DecisionAction = "approve_short_pay" | "confirm_match";

export type AuditEventType =
  | "DOCUMENT_UPLOADED"
  | "DEAL_EXTRACTED"
  | "MATCH_COMPUTED"
  | "DECISION_RECORDED"
  | "STATUS_CHANGED"
  | "AUDIT_PROOF_GENERATED"
  | "MEETING_BOOKED";

export interface User {
  id: number;
  email: string;
  full_name: string;
  created_at: string | null;
  organisation_id: number;
  organisation_name: string;
  /** Share this with a colleague so they can join the same workspace. */
  organisation_invite_code: string;
  organisation_closed: boolean;
  email_verified: boolean;
}

export interface InvoiceLine {
  description: string;
  quantity: number;
  unit_price: Money;
  amount: Money;
}

export interface PurchaseOrder {
  po_number: string;
  vendor: string;
  item: string;
  quantity: number;
  unit_price: Money;
  total_amount: Money;
  status: string;
  created_date: string;
  uploaded_at: string | null;
}

/** A call booked against an order, and the link the supplier is sent. */
export interface Meeting {
  po_number: string;
  provider: string;
  topic: string;
  join_url: string;
  starts_at: string;
  minutes: number;
  /** What the platform agreed to, which on a free plan is not what we asked. */
  auto_recording: string;
  created_at: string;
}

export interface Deal {
  id: number;
  po_number: string;
  source: SourceType;
  source_file: string;
  meeting_at: string;
  supplier_speaker: string;
  quote: string;
  deal_type: DealType;
  amount: Money | null;
  percent: Money | null;
  delivered_quantity: number | null;
  supplier_firm: boolean;
  buyer_accepted: boolean;
  buyer_quote: string | null;
  confidence: number;
  applicable: boolean;
  reason: string;
  deduction: Money | null;
}

export interface Decision {
  action: DecisionAction;
  call_note: string;
  signed_off: boolean;
  dispute_email: string | null;
  from_status: InvoiceStatus;
  expected_amount: Money | null;
  variance: Money | null;
  decided_by: string;
  decided_at: string;
}

export interface InvoiceSummary {
  invoice_number: string;
  vendor: string;
  po_number: string | null;
  /** Null when the PDF could not be read in full. See `missing`. */
  invoice_date: string | null;
  due_date: string | null;
  subtotal: Money | null;
  tax: Money | null;
  total_due: Money | null;
  extraction_confidence: number;
  /** Plain names of the fields that could not be read. Empty when whole. */
  missing: string[];
  status: InvoiceStatus;
  reason_code: ReasonCode | null;
  expected_amount: Money | null;
  variance: Money | null;
  needs_signoff: boolean;
  has_decision: boolean;
  created_at: string | null;
}

export type BreakdownKind = "base" | "deduction" | "expected" | "billed" | "variance" | "note";

export interface BreakdownStep {
  label: string;
  amount: Money | null;
  kind: BreakdownKind;
  note: string | null;
}

export interface SourceFile {
  role: "invoice" | "purchase_order" | "transcript" | string;
  filename: string;
  /** Null when the file itself is no longer held — the name is still shown. */
  document_id: number | null;
  content_type: string | null;
  size_bytes: number | null;
}

export interface InvoiceDetail extends InvoiceSummary {
  payment_terms: string | null;
  source_file: string;
  lines: InvoiceLine[];
  purchase_order: PurchaseOrder | null;
  deals: Deal[];
  decision: Decision | null;
  allowed_action: DecisionAction | null;
  breakdown: BreakdownStep[];
  /** Call transcripts read for this order, deal or no deal. */
  calls_read: number;
  sources: SourceFile[];
}

export interface AuditEvent {
  id: number;
  event_type: AuditEventType | string;
  invoice_number: string | null;
  po_number: string | null;
  message: string;
  actor: string;
  details: Record<string, string>;
  created_at: string;
}

export type FileOutcome =
  | "saved"
  | "updated"
  | "duplicate"
  | "rejected"
  | "flagged"
  | "too_large";

export interface FileReport {
  filename: string;
  kind: "purchase_orders" | "invoice" | "transcript" | "unknown";
  ok: boolean;
  outcome: FileOutcome;
  message: string;
  errors: string[];
  warnings: string[];
  invoice_number: string | null;
  status: InvoiceStatus | null;
  po_numbers: string[];
  deals_found: number;
}

export interface UploadResponse {
  reports: FileReport[];
  invoices_touched: string[];
}

export interface DashboardStats {
  total_invoices: number;
  by_status: Record<string, number>;
  overbilled: number;
  pending_review: number;
  verified: number;
  resolved: number;
  open_reviews: number;
  purchase_orders: number;
  deals: number;
  total_billed: Money;
  overbilled_amount: Money;
  recovered_amount: Money;
}

export interface DecisionCreate {
  action: DecisionAction;
  call_note: string;
  signed_off: boolean;
  dispute_email: string | null;
}

export type ConnectionStatus = "connected" | "disconnected" | "error";

export interface Connection {
  provider: string;
  display_name: string;
  /** Whether the server has credentials for this provider at all. */
  configured: boolean;
  /** "purchase_orders" or "transcripts". */
  capability: string;
  /** "redirect", or "client_credentials" for providers with nobody to redirect. */
  auth_style: string;
  status: ConnectionStatus;
  company_id: string | null;
  /** True when you register the integration in your own system and supply the keys. */
  needs_own_credentials: boolean;
  credentials_help: string;
  /** Whether a pair is stored. The secret itself is never returned. */
  has_credentials: boolean;
  /** Providers whose URLs contain the customer's own account ask for it first. */
  /** False where asking the provider for new data cannot succeed. */
  can_sync: boolean;
  needs_account_id: boolean;
  account_id_label: string;
  account_id_help: string;
  connected_at: string | null;
  last_sync_at: string | null;
  last_sync_error: string | null;
  purchase_orders_synced: number;
}

export interface SyncResult {
  provider: string;
  capability: string;
  saved: string[];
  updated: string[];
  transcripts: string[];
  skipped: string[];
  deals_found: number;
  rematched: string[];
  connection: Connection;
}

export interface StoredDocument {
  id: number;
  filename: string;
  kind: string;
  content_type: string;
  size_bytes: number;
  invoice_number: string | null;
  po_number: string | null;
  uploaded_at: string | null;
  uploaded_by: string | null;
}

/** Somebody asking to be let in, and what was decided. */
export interface AccessRequest {
  id: number;
  full_name: string;
  organisation_name: string;
  email: string;
  note: string | null;
  status: "pending" | "approved" | "declined";
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
  decision_note: string | null;
  invite_code: string | null;
}

/** What comes back when a request is approved. */
export interface Approval {
  organisation_name: string;
  invite_code: string;
  email_sent: boolean;
}

export interface Watcher {
  id: number;
  label: string;
  created_at: string;
  /** When a recording last came in. Null means it has never sent anything —
   *  which is how a watcher that was never finished being set up looks. */
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface WatcherSetUp {
  watcher: Watcher;
  /** Shown once. It is not stored anywhere it can be read back. */
  token: string;
  buyer: string;
}
