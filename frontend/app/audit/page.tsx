"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { moment } from "@/lib/format";
import { EVENT, eventInfo } from "@/lib/status";
import { Empty, ErrorNote, EventPill, InvoiceLink, Loading } from "@/components/Bits";
import type { AuditEventType } from "@/lib/types";

const TYPES = Object.keys(EVENT) as AuditEventType[];

/** Keys worth showing inline; the rest stay collapsed behind "details". */
const HIDE_KEYS = new Set(["file"]);

export default function AuditPage() {
  const [type, setType] = useState<string>("all");
  const [search, setSearch] = useState("");

  const { data, error, loading, reload } = useAsync(() => api.audit({ limit: 500 }), []);
  const events = data ?? [];

  const counts = useMemo(() => {
    const tally: Record<string, number> = { all: events.length };
    for (const event of events) {
      tally[event.event_type] = (tally[event.event_type] ?? 0) + 1;
    }
    return tally;
  }, [events]);

  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return events.filter((event) => {
      if (type !== "all" && event.event_type !== type) return false;
      if (!needle) return true;
      return [event.message, event.invoice_number, event.po_number, event.actor]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(needle);
    });
  }, [events, type, search]);

  return (
    <>
      <header>
        <h1 className="text-[clamp(28px,3.6vw,40px)]">Audit trail</h1>
        <p className="text-mute mt-3 max-w-[68ch]">
          Every document read, every deal found, every match computed and every decision
          taken. Lines are only ever added — nothing here is edited or removed.
        </p>
      </header>

      <div className="flex flex-wrap items-center gap-2 mt-7 mb-4">
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => setType("all")}
            className={`btn btn-sm ${type === "all" ? "!bg-ink !text-bg !border-ink" : ""}`}
          >
            Everything · {counts.all ?? 0}
          </button>
          {TYPES.filter((key) => (counts[key] ?? 0) > 0).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setType(key)}
              className={`btn btn-sm ${type === key ? "!bg-ink !text-bg !border-ink" : ""}`}
            >
              {eventInfo(key).label} · {counts[key]}
            </button>
          ))}
        </div>

        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search the trail"
          aria-label="Search the audit trail"
          className="field ml-auto max-w-[260px]"
        />
      </div>

      {error ? <ErrorNote message={error} onRetry={reload} /> : null}

      {loading && !data ? (
        <Loading what="Loading the trail" />
      ) : events.length === 0 ? (
        <Empty
          title="Nothing has been recorded yet."
          hint={
            <Link href="/upload" className="text-teal no-underline hover:underline">
              Upload your first documents →
            </Link>
          }
        />
      ) : shown.length === 0 ? (
        <Empty title="Nothing matches that filter." />
      ) : (
        <table className="ledger stack">
          <thead>
            <tr>
              <th className="nums">When</th>
              <th>Event</th>
              <th>What happened</th>
              <th>Invoice</th>
              <th>Actor</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((event) => {
              const details = Object.entries(event.details ?? {}).filter(
                ([key, value]) => value && !HIDE_KEYS.has(key),
              );
              return (
                <tr key={event.id}>
                  <td data-label="When" className="nums whitespace-nowrap text-mute">
                    {moment(event.created_at)}
                  </td>
                  <td data-label="Event">
                    <EventPill type={event.event_type} />
                  </td>
                  <td data-label="What">
                    {event.message}
                    {details.length > 0 ? (
                      <details className="mt-1.5">
                        <summary className="text-[13px] text-mute cursor-pointer">
                          details
                        </summary>
                        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 mt-2 text-[13px]">
                          {details.map(([key, value]) => (
                            <div key={key} className="contents">
                              <dt className="text-mute whitespace-nowrap">
                                {key.replace(/_/g, " ")}
                              </dt>
                              <dd className="m-0 break-words">{value}</dd>
                            </div>
                          ))}
                        </dl>
                      </details>
                    ) : null}
                  </td>
                  <td data-label="Invoice">
                    {event.invoice_number ? (
                      <InvoiceLink invoiceNumber={event.invoice_number} />
                    ) : event.po_number ? (
                      <span className="text-mute">{event.po_number}</span>
                    ) : (
                      ""
                    )}
                  </td>
                  <td data-label="Actor" className="text-mute">
                    {event.actor}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </>
  );
}
