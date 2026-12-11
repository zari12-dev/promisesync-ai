"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { moment } from "@/lib/format";
import { pillClass, type Tone } from "@/lib/status";
import { Empty, ErrorNote, Loading, SectionTitle } from "@/components/Bits";
import type { Connection, ConnectionStatus, SyncResult } from "@/lib/types";

const STATUS: Record<ConnectionStatus, { label: string; tone: Tone }> = {
  connected: { label: "Connected", tone: "green" },
  disconnected: { label: "Not connected", tone: "mute" },
  error: { label: "Needs attention", tone: "red" },
};

function ConnectionCard({
  connection,
  onChanged,
}: {
  connection: Connection;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SyncResult | null>(null);
  const [accountId, setAccountId] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");

  const status = STATUS[connection.status] ?? STATUS.disconnected;
  const connected = connection.status !== "disconnected";
  const askForAccount = !connected && connection.needs_account_id;
  const accountMissing = askForAccount && !accountId.trim();
  const askForKeys = !connected && connection.needs_own_credentials;
  const keysMissing =
    askForKeys && !connection.has_credentials && !(clientId.trim() && clientSecret.trim());

  async function run(action: string, work: () => Promise<void>) {
    setBusy(action);
    setError(null);
    try {
      await work();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "That did not work.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="card">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-[20px] m-0">{connection.display_name}</h2>
        <span className={pillClass[status.tone]}>{status.label}</span>
      </div>

      <p className="text-[14px] text-mute m-0 mt-2">
        {connection.capability === "transcripts"
          ? "Reads meeting transcripts and finds the promises made in them. Read-only — nothing is ever written back."
          : "Reads purchase orders so invoices can be checked against them. Read-only — nothing is ever written back to your books."}
      </p>

      {askForKeys ? (
        <div className="mt-4">
          <p className="text-[14px] m-0 mb-3">
            This integration lives inside your own {connection.display_name} account, so
            the keys are yours rather than ours. {connection.credentials_help}
          </p>

          <label className="label" htmlFor={`cid-${connection.provider}`}>
            Client ID
          </label>
          <input
            id={`cid-${connection.provider}`}
            className="field"
            value={clientId}
            onChange={(event) => setClientId(event.target.value)}
            placeholder={connection.has_credentials ? "Already saved — leave blank to keep" : ""}
            autoComplete="off"
          />

          <label className="label mt-3" htmlFor={`csec-${connection.provider}`}>
            Client secret
          </label>
          <input
            id={`csec-${connection.provider}`}
            type="password"
            className="field"
            value={clientSecret}
            onChange={(event) => setClientSecret(event.target.value)}
            placeholder={connection.has_credentials ? "Already saved — leave blank to keep" : ""}
            autoComplete="off"
          />
          <p className="text-[13px] text-mute m-0 mt-1.5">
            Stored encrypted against your organisation, and never shown again.
          </p>
        </div>
      ) : null}

      {!connection.configured ? (
        <div className="card bg-amberbg mt-4">
          <p className="m-0 text-[14px]">
            <strong>Not set up on this server yet.</strong> An app has to be registered
            with the provider and its client id and secret put in{" "}
            <code>backend/.env</code> before anyone can connect.
          </p>
        </div>
      ) : null}

      {askForAccount && connection.configured ? (
        <div className="mt-4">
          <label className="label" htmlFor={`account-${connection.provider}`}>
            {connection.account_id_label}
          </label>
          <input
            id={`account-${connection.provider}`}
            className="field"
            value={accountId}
            onChange={(event) => setAccountId(event.target.value)}
            placeholder="1234567 or 1234567_SB1"
            aria-describedby={`account-help-${connection.provider}`}
          />
          <p id={`account-help-${connection.provider}`} className="text-[13px] text-mute m-0 mt-1.5">
            {connection.account_id_help}
          </p>
        </div>
      ) : null}

      {connected ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 mt-4 text-[14px]">
          <dt className="text-mute">{connection.needs_account_id ? "Account" : "Company"}</dt>
          <dd className="m-0 nums">{connection.company_id ?? "—"}</dd>
          <dt className="text-mute">Connected</dt>
          <dd className="m-0 nums">{moment(connection.connected_at)}</dd>
          {connection.can_sync ? (
            <>
              <dt className="text-mute">Last sync</dt>
              <dd className="m-0 nums">
                {connection.last_sync_at ? moment(connection.last_sync_at) : "Never"}
              </dd>
              <dt className="text-mute">
                {connection.capability === "transcripts"
                  ? "Read last sync"
                  : "Orders last sync"}
              </dt>
              <dd className="m-0 nums">{connection.purchase_orders_synced}</dd>
            </>
          ) : (
            <>
              <dt className="text-mute">Calls booked</dt>
              <dd className="m-0 nums">
                Each purchase order gets its own link on the Orders page.
              </dd>
            </>
          )}
        </dl>
      ) : null}

      {connection.last_sync_error ? (
        <p className="card bg-redbg mt-4 mb-0 text-[14px] text-red">
          {connection.last_sync_error}
        </p>
      ) : null}

      {error ? <ErrorNote message={error} /> : null}

      {result ? (
        <div className="card bg-greenbg mt-4">
          <p className="m-0 text-[14px]">
            {result.capability === "transcripts"
              ? `${result.transcripts.length} transcript(s) read, ${result.deals_found} deal(s) found`
              : `${result.saved.length} new purchase order(s), ${result.updated.length} updated`}
            {result.rematched.length > 0
              ? `, ${result.rematched.length} invoice(s) re-checked`
              : ""}
            .
          </p>
          {result.skipped.length > 0 ? (
            <p className="m-0 mt-1.5 text-[13px] text-mute">
              {result.skipped.length} skipped — no PO number was mentioned, so there is
              nothing to attach a deal to.
            </p>
          ) : null}
          {result.rematched.length > 0 ? (
            <p className="m-0 mt-2 text-[13px]">
              <Link href="/invoices" className="text-teal no-underline hover:underline">
                Open the review queue →
              </Link>
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="flex flex-wrap gap-2.5 mt-5">
        {connected ? (
          <>
            {connection.can_sync ? (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy !== null}
                onClick={() =>
                  run("sync", async () => {
                    setResult(await api.syncConnector(connection.provider));
                    onChanged();
                  })
                }
              >
                {busy === "sync" ? "Syncing…" : "Sync now"}
              </button>
            ) : null}
            <button
              type="button"
              className="btn"
              disabled={busy !== null}
              onClick={() =>
                run("disconnect", async () => {
                  await api.disconnectConnector(connection.provider);
                  setResult(null);
                  onChanged();
                })
              }
            >
              {busy === "disconnect" ? "Disconnecting…" : "Disconnect"}
            </button>
          </>
        ) : (
          <button
            type="button"
            className="btn btn-primary"
            disabled={
              busy !== null || !connection.configured || accountMissing || keysMissing
            }
            onClick={() =>
              run("connect", async () => {
                const { authorize_url, connected } = await api.authorizeConnector(
                  connection.provider,
                  accountId.trim(),
                  clientId.trim(),
                  clientSecret.trim(),
                );
                if (connected || !authorize_url) {
                  // Nobody to redirect: the provider authenticates as itself
                  onChanged();
                  return;
                }
                // Leaves our app: the provider asks the person to approve, then
                // sends them back to /connections
                window.location.href = authorize_url;
              })
            }
          >
            {busy === "connect" ? "Opening…" : `Connect ${connection.display_name}`}
          </button>
        )}
      </div>
    </div>
  );
}

function ConnectionsBody() {
  const params = useSearchParams();
  const justConnected = params.get("connected");
  const callbackError = params.get("error");

  const { data, error, loading, reload } = useAsync(() => api.connections(), []);
  const connections = data ?? [];

  return (
    <>
      <header>
        <h1 className="text-[clamp(28px,3.6vw,40px)]">Connections</h1>
        <p className="text-mute mt-3 max-w-[68ch]">
          Pull purchase orders straight from your accounting system instead of uploading a
          CSV every time. Invoices are re-checked automatically against whatever comes in.
        </p>
      </header>

      {justConnected ? (
        <p className="card bg-greenbg mt-6 text-[15px]">
          Connected.
        </p>
      ) : null}

      {callbackError ? (
        <ErrorNote message={`The provider sent us back with: ${callbackError}`} />
      ) : null}

      {error ? <ErrorNote message={error} onRetry={reload} /> : null}

      <div className="mt-8 grid gap-5 max-w-[720px]">
        {loading && !data ? (
          <Loading what="Loading connections" />
        ) : connections.length === 0 ? (
          <Empty title="No connectors are available in this build." />
        ) : (
          <>
            <SectionTitle>Accounting systems</SectionTitle>
            {connections
              .filter((c) => c.capability !== "transcripts")
              .map((connection) => (
                <ConnectionCard
                  key={connection.provider}
                  connection={connection}
                  onChanged={reload}
                />
              ))}

            <div className="mt-4">
              <SectionTitle>Meetings and calls</SectionTitle>
              <p className="text-[14px] text-mute mt-0 mb-4">
                Transcripts are read after a meeting ends, and the promises in them are
                found the same way as in a file you upload. Each platform needs
                recording and transcription switched on.
              </p>
            </div>
            {connections
              .filter((c) => c.capability === "transcripts")
              .map((connection) => (
                <ConnectionCard
                  key={connection.provider}
                  connection={connection}
                  onChanged={reload}
                />
              ))}
          </>
        )}
      </div>

      <div className="mt-10 max-w-[720px]">
        <SectionTitle>No connection yet?</SectionTitle>
        <p className="text-[14px] text-mute mt-0">
          Nothing here is required. You can keep uploading the ERP export by hand on the{" "}
          <Link href="/upload" className="text-teal no-underline hover:underline">
            upload page
          </Link>
          , and a connection can be added at any time without losing what is already in.
        </p>
      </div>
    </>
  );
}

export default function ConnectionsPage() {
  // useSearchParams needs a Suspense boundary during prerender
  return (
    <Suspense fallback={<Loading what="Loading connections" />}>
      <ConnectionsBody />
    </Suspense>
  );
}
