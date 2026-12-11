/**
 * The only place that talks to the backend.
 *
 * Every error from FastAPI arrives as {detail, code} (app/schemas/common.py),
 * so it is turned into an ApiError carrying both — screens can show the
 * sentence and branch on the code.
 */

import type {
  AccessRequest,
  Approval,
  AuditEvent,
  DashboardStats,
  Deal,
  DecisionCreate,
  InvoiceDetail,
  InvoiceStatus,
  InvoiceSummary,
  Connection,
  Meeting,
  PurchaseOrder,
  SyncResult,
  StoredDocument,
  UploadResponse,
  User,
  Watcher,
  WatcherSetUp,
} from "./types";

export const API_URL = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(message: string, code: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

const OFFLINE =
  "Cannot reach the backend. Start it with `uvicorn app.main:app --reload` in the backend folder.";

/**
 * Say what a JSON body is, because fetch will not.
 *
 * Given a string body and no Content-Type, the browser sends
 * "text/plain;charset=UTF-8". FastAPI then refuses to read it as JSON and
 * answers 422, with a validation message about a body that is in fact
 * perfectly valid — so the bug reads as the server rejecting good data, and
 * every call site has to remember to set the header itself. Two of them
 * forgot, and the buttons they belong to simply did not work.
 *
 * FormData is left alone on purpose: the browser has to set its own
 * multipart boundary, and overriding that breaks every upload.
 */
function withBodyType(init?: RequestInit): RequestInit | undefined {
  if (!init?.body || typeof init.body !== "string") return init;
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  return { ...init, headers };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      cache: "no-store",
      // The session lives in an httpOnly cookie, so it must be sent explicitly:
      // the API is on a different origin to this page.
      credentials: "include",
      ...withBodyType(init),
    });
  } catch {
    throw new ApiError(OFFLINE, "BACKEND_UNREACHABLE", 0);
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    let code = "ERROR";
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      if (typeof body?.code === "string") code = body.code;
    } catch {
      /* a non-JSON error body: keep the generic message */
    }
    throw new ApiError(detail, code, response.status);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export interface Page<T> {
  items: T[];
  total: number;
  hasMore: boolean;
}

/** Like request, but also reads the paging headers the API sets. */
async function requestPage<T>(path: string, init?: RequestInit): Promise<Page<T>> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      cache: "no-store",
      credentials: "include",
      ...withBodyType(init),
    });
  } catch {
    throw new ApiError(OFFLINE, "BACKEND_UNREACHABLE", 0);
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    let code = "ERROR";
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      if (typeof body?.code === "string") code = body.code;
    } catch {
      /* a non-JSON error body */
    }
    throw new ApiError(detail, code, response.status);
  }

  const items = (await response.json()) as T[];
  const total = Number(response.headers.get("X-Total-Count") ?? items.length);
  return {
    items,
    total: Number.isFinite(total) ? total : items.length,
    hasMore: response.headers.get("X-Has-More") === "true",
  };
}

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  signup: (body: {
    email: string;
    full_name: string;
    password: string;
    organisation_name?: string;
    invite_code?: string;
  }) =>
    request<User>("/api/auth/signup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  login: (body: { email: string; password: string }) =>
    request<User>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  logout: () => request<void>("/api/auth/logout", { method: "POST" }),

  changePassword: (body: { current_password: string; new_password: string }) =>
    request<User>("/api/auth/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  closeOrganisation: (password: string) =>
    request<User>("/api/auth/organisation/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    }),

  forgotPassword: (email: string) =>
    request<{ detail: string }>("/api/auth/password/forgot", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    }),

  resetPassword: (token: string, newPassword: string) =>
    request<User>("/api/auth/password/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, new_password: newPassword }),
    }),

  verifyEmail: (token: string) =>
    request<User>("/api/auth/email/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    }),

  resendVerification: () =>
    request<{ detail: string }>("/api/auth/email/verify/resend", { method: "POST" }),

  me: () => request<User>("/api/auth/me"),

  health: () => request<{ status: string; app: string; environment: string }>("/health"),

  stats: () => request<DashboardStats>("/api/stats"),

  invoices: (
    options: { status?: InvoiceStatus | null; q?: string; limit?: number; offset?: number } = {},
  ) =>
    requestPage<InvoiceSummary>(
      `/api/invoices${query({
        status: options.status,
        q: options.q,
        limit: options.limit,
        offset: options.offset,
      })}`,
    ),

  invoice: (invoiceNumber: string) =>
    request<InvoiceDetail>(`/api/invoices/${encodeURIComponent(invoiceNumber)}`),

  decide: (invoiceNumber: string, body: DecisionCreate) =>
    request<InvoiceDetail>(`/api/invoices/${encodeURIComponent(invoiceNumber)}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  invoiceDocuments: (invoiceNumber: string) =>
    request<StoredDocument[]>(
      `/api/invoices/${encodeURIComponent(invoiceNumber)}/documents`,
    ),

  documentUrl: (id: number) => `${API_URL}/api/documents/${id}/download`,

  proofUrl: (invoiceNumber: string) =>
    `${API_URL}/api/invoices/${encodeURIComponent(invoiceNumber)}/proof.html`,

  connections: () => request<Connection[]>("/api/connectors"),

  authorizeConnector: (
    provider: string,
    accountId = "",
    clientId = "",
    clientSecret = "",
  ) =>
    request<{ authorize_url: string; connected: boolean }>(
      `/api/connectors/${encodeURIComponent(provider)}/authorize`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: accountId,
          client_id: clientId,
          client_secret: clientSecret,
        }),
      },
    ),

  syncConnector: (provider: string) =>
    request<SyncResult>(`/api/connectors/${encodeURIComponent(provider)}/sync`, {
      method: "POST",
    }),

  disconnectConnector: (provider: string) =>
    request<Connection>(`/api/connectors/${encodeURIComponent(provider)}`, {
      method: "DELETE",
    }),

  purchaseOrders: () => request<PurchaseOrder[]>("/api/purchase-orders"),

  meetings: () => request<Meeting[]>("/api/purchase-orders/meetings"),

  meeting: (poNumber: string) =>
    request<Meeting>(`/api/purchase-orders/${encodeURIComponent(poNumber)}/meeting`),

  bookMeeting: (poNumber: string) =>
    request<Meeting>(`/api/purchase-orders/${encodeURIComponent(poNumber)}/meeting`, {
      method: "POST",
      body: JSON.stringify({}),
    }),


  watchers: () => request<Watcher[]>("/api/watchers"),

  setUpWatcher: (label: string) =>
    request<WatcherSetUp>("/api/watchers", {
      method: "POST",
      body: JSON.stringify({ label }),
    }),

  stopWatcher: (id: number) =>
    request<void>(`/api/watchers/${id}`, { method: "DELETE" }),

  deals: (poNumber?: string) => request<Deal[]>(`/api/deals${query({ po_number: poNumber })}`),

  audit: (options: { invoiceNumber?: string; eventType?: string; limit?: number } = {}) =>
    request<AuditEvent[]>(
      `/api/audit${query({
        invoice_number: options.invoiceNumber,
        event_type: options.eventType,
        limit: options.limit ?? 200,
      })}`,
    ),

  requestAccess: (body: {
    full_name: string;
    organisation_name: string;
    email: string;
    note?: string;
  }) =>
    request<{ detail: string }>("/api/access-requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  accessRequests: (status?: string) =>
    request<AccessRequest[]>(`/api/access-requests${query({ status })}`),

  approveAccess: (id: number) =>
    request<Approval>(`/api/access-requests/${id}/approve`, { method: "POST" }),

  declineAccess: (id: number, reason?: string) =>
    request<void>(`/api/access-requests/${id}/decline`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: reason || null }),
    }),

  upload: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return request<UploadResponse>("/api/uploads", { method: "POST", body: form });
  },
};
