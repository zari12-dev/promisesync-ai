"use client";

import { useCallback, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { day, money } from "@/lib/format";
import { Empty, ErrorNote, Loading } from "@/components/Bits";
import type { Meeting } from "@/lib/types";

/**
 * Every order, each with a way to book the call about it.
 *
 * The call happens before the invoice does — that is the point of it — so
 * this cannot live on the invoice page alone. An order with no invoice yet
 * is exactly the order you are about to go and negotiate.
 *
 * The link is shown rather than sent. The manager knows which person at the
 * supplier to send it to, and in which thread; this tool does not, and a
 * meeting invitation that lands in the wrong inbox is worse than none.
 */
export default function PurchaseOrdersPage() {
  const orders = useAsync(() => api.purchaseOrders(), []);
  const booked = useAsync(() => api.meetings(), []);
  const [search, setSearch] = useState("");

  // Meetings booked since the page loaded, so a new link appears at once
  const [justBooked, setJustBooked] = useState<Record<string, Meeting>>({});
  const [working, setWorking] = useState<string | null>(null);
  const [failed, setFailed] = useState<Record<string, string>>({});
  const [copied, setCopied] = useState<string | null>(null);

  const meetings = useMemo(() => {
    const found: Record<string, Meeting> = {};
    for (const meeting of booked.data ?? []) {
      // Newest first from the API, so the first one seen is the one that counts
      if (!found[meeting.po_number]) found[meeting.po_number] = meeting;
    }
    return { ...found, ...justBooked };
  }, [booked.data, justBooked]);

  const book = useCallback(async (poNumber: string) => {
    setWorking(poNumber);
    setFailed((was) => {
      const next = { ...was };
      delete next[poNumber];
      return next;
    });
    try {
      const meeting = await api.bookMeeting(poNumber);
      setJustBooked((was) => ({ ...was, [poNumber]: meeting }));
    } catch (error) {
      setFailed((was) => ({
        ...was,
        [poNumber]: error instanceof Error ? error.message : "Could not book the call.",
      }));
    } finally {
      setWorking(null);
    }
  }, []);

  const copy = useCallback(async (poNumber: string, link: string) => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(poNumber);
      window.setTimeout(() => setCopied((was) => (was === poNumber ? null : was)), 2000);
    } catch {
      // Clipboard refused: the link is on screen and can be copied by hand
    }
  }, []);

  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return orders.data ?? [];
    return (orders.data ?? []).filter((order) =>
      [order.po_number, order.vendor, order.item]
        .join(" ")
        .toLowerCase()
        .includes(needle),
    );
  }, [orders.data, search]);

  return (
    <main className="mx-auto w-full max-w-5xl px-5 py-8">
      <header className="mb-6">
        <h1 className="m-0 text-2xl">Purchase orders</h1>
        <p className="m-0 mt-1 text-[15px] text-mute">
          Book the call about an order here, send the supplier the link, and what is
          promised on the call is checked against the invoice when it arrives.
        </p>
      </header>

      <input
        type="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        placeholder="Search by order, supplier or item"
        aria-label="Search purchase orders"
        className="input mb-5 w-full max-w-md"
      />

      {orders.error ? <ErrorNote message={orders.error} /> : null}
      {orders.loading ? <Loading /> : null}

      {!orders.loading && shown.length === 0 ? (
        <Empty
          title={search ? "No order matches that." : "No purchase orders yet."}
          hint={
            search
              ? "Try the order number or the supplier's name."
              : "Upload an ERP export, or connect QuickBooks on the Connections page."
          }
        />
      ) : null}

      <ul className="m-0 list-none space-y-3 p-0">
        {shown.map((order) => {
          const meeting = meetings[order.po_number];
          const busy = working === order.po_number;
          const error = failed[order.po_number];

          return (
            <li key={order.po_number} className="card">
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <div>
                  <strong className="text-[16px]">{order.po_number}</strong>
                  <span className="ml-2 text-[15px]">{order.vendor}</span>
                  <div className="mt-1 text-[14px] text-mute">
                    {order.item} · <span className="nums">{order.quantity}</span> ×{" "}
                    <span className="nums">{money(order.unit_price)}</span>
                  </div>
                </div>
                <div className="text-right">
                  <div className="nums text-[16px] font-semibold">
                    {money(order.total_amount)}
                  </div>
                  <div className="text-[13px] text-mute">
                    {order.status} · raised <span className="nums">{day(order.created_date)}</span>
                  </div>
                </div>
              </div>

              <div className="mt-3 border-t border-rule pt-3">
                {meeting ? (
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[13px] text-mute">Supplier call link</span>
                      <a
                        href={meeting.join_url}
                        target="_blank"
                        rel="noreferrer"
                        className="break-all text-[14px] underline"
                      >
                        {meeting.join_url}
                      </a>
                      <button
                        type="button"
                        onClick={() => copy(order.po_number, meeting.join_url)}
                        className="btn text-[13px]"
                      >
                        {copied === order.po_number ? "Copied" : "Copy"}
                      </button>
                    </div>
                    <div className="mt-1 text-[13px] text-mute">
                      Named “{meeting.topic}” — that name is how the recording is traced
                      back to this order.
                      {meeting.auto_recording === "local" ? (
                        " Recording starts by itself on the host's computer."
                      ) : (
                        <strong className="text-amber">
                          {" "}
                          Zoom would not start the recording by itself ({meeting.auto_recording}),
                          so somebody must press record.
                        </strong>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={() => book(order.po_number)}
                      disabled={busy}
                      className="btn text-[14px]"
                    >
                      {busy ? "Booking…" : "Create meeting link"}
                    </button>
                    <span className="text-[13px] text-mute">
                      Send it to the supplier yourself.
                    </span>
                  </div>
                )}
                {error ? <ErrorNote message={error} /> : null}
              </div>
            </li>
          );
        })}
      </ul>
    </main>
  );
}
