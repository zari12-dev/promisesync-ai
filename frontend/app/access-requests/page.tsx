"use client";

/**
 * The queue of companies waiting to be let in.
 *
 * Only an admin can load this — to everybody else the API answers 404, so a
 * customer who finds the URL sees "nothing here" rather than a locked door.
 */

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ErrorNote } from "@/components/Bits";
import type { AccessRequest, Approval } from "@/lib/types";

const STATUS_LABEL: Record<string, string> = {
  pending: "Waiting",
  approved: "Approved",
  declined: "Declined",
};

export default function AccessRequestsPage() {
  const [rows, setRows] = useState<AccessRequest[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [approved, setApproved] = useState<Record<number, Approval>>({});

  const load = useCallback(async () => {
    try {
      setRows(await api.accessRequests());
      setError(null);
    } catch (caught) {
      // 404 is how the API says "not for you" — show that, not an error.
      if (caught instanceof ApiError && caught.status === 404) {
        setHidden(true);
        return;
      }
      setError(
        caught instanceof ApiError ? caught.message : "Could not load those.",
      );
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function approve(row: AccessRequest) {
    setBusyId(row.id);
    setError(null);
    try {
      const result = await api.approveAccess(row.id);
      setApproved((current) => ({ ...current, [row.id]: result }));
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "That did not work.",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function decline(row: AccessRequest) {
    const reason = window.prompt(
      `Turn down ${row.organisation_name}? You can note why (optional):`,
      "",
    );
    if (reason === null) return;
    setBusyId(row.id);
    setError(null);
    try {
      await api.declineAccess(row.id, reason);
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "That did not work.",
      );
    } finally {
      setBusyId(null);
    }
  }

  if (hidden) {
    return (
      <div className="card mt-6">
        <p className="m-0 text-[15px]">Nothing here.</p>
      </div>
    );
  }

  const waiting = (rows ?? []).filter((row) => row.status === "pending");
  const decided = (rows ?? []).filter((row) => row.status !== "pending");

  return (
    <div className="pb-16">
      <h1 className="text-[clamp(26px,3.2vw,34px)]">Access requests</h1>
      <p className="text-mute mt-2.5 text-[15px]">
        Companies asking to be let in. Approving creates their workspace and
        emails them a code — they choose their own password.
      </p>

      {error ? <ErrorNote message={error} /> : null}

      {rows === null ? (
        <p className="text-mute mt-6">Loading…</p>
      ) : (
        <>
          <h2 className="text-[18px] mt-8 mb-3">
            Waiting{waiting.length > 0 ? ` (${waiting.length})` : ""}
          </h2>

          {waiting.length === 0 ? (
            <div className="card">
              <p className="m-0 text-[15px] text-mute">
                Nothing waiting. New requests appear here.
              </p>
            </div>
          ) : (
            waiting.map((row) => (
              <div key={row.id} className="card mb-3">
                <div className="flex items-start justify-between gap-4 flex-wrap">
                  <div>
                    <strong className="text-[16px]">
                      {row.organisation_name}
                    </strong>
                    <div className="text-[14px] text-mute mt-1">
                      {row.full_name} · {row.email}
                    </div>
                    <div className="text-[13px] text-mute mt-1">
                      Asked {new Date(row.created_at).toLocaleString("en-GB")}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      className="btn btn-primary"
                      onClick={() => approve(row)}
                      disabled={busyId === row.id}
                    >
                      {busyId === row.id ? "Working…" : "Approve"}
                    </button>
                    <button
                      className="btn"
                      onClick={() => decline(row)}
                      disabled={busyId === row.id}
                    >
                      Decline
                    </button>
                  </div>
                </div>

                {row.note ? (
                  <p className="text-[14px] mt-3 mb-0 whitespace-pre-wrap">
                    {row.note}
                  </p>
                ) : null}
              </div>
            ))
          )}

          {Object.entries(approved).map(([id, result]) => (
            <div key={id} className="card bg-greenbg mb-3">
              <p className="m-0 text-[15px]">
                <strong>{result.organisation_name}</strong> is set up. Invite
                code: <code>{result.invite_code}</code>
              </p>
              {/* email_sent is what actually happened, not what was
                  configured — the send may simply have failed. Either way
                  the approval stands and the code above still works. */}
              <p className="m-0 mt-2 text-[14px] text-mute">
                {result.email_sent
                  ? "The code has been emailed to them."
                  : "Nothing was emailed — either email is not switched on, or the send failed. They are still approved, so pass this code on yourself."}
              </p>
            </div>
          ))}

          {decided.length > 0 ? (
            <>
              <h2 className="text-[18px] mt-8 mb-3">Decided</h2>
              {decided.map((row) => (
                <div key={row.id} className="card mb-2 py-3">
                  <div className="flex items-center justify-between gap-4 flex-wrap text-[14px]">
                    <span>
                      <strong>{row.organisation_name}</strong>{" "}
                      <span className="text-mute">· {row.email}</span>
                    </span>
                    <span className="text-mute">
                      {STATUS_LABEL[row.status] ?? row.status}
                      {row.decided_by ? ` by ${row.decided_by}` : ""}
                      {row.invite_code ? ` · code ${row.invite_code}` : ""}
                    </span>
                  </div>
                  {row.decision_note ? (
                    <p className="text-[13px] text-mute mt-2 mb-0">
                      {row.decision_note}
                    </p>
                  ) : null}
                </div>
              ))}
            </>
          ) : null}
        </>
      )}
    </div>
  );
}
