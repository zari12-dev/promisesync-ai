"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { ErrorNote, SectionTitle } from "@/components/Bits";
import { moment } from "@/lib/format";

const MIN_PASSWORD = 8; // app/core/security.py: MIN_PASSWORD_LENGTH

export default function AccountPage() {
  const { user, setUser } = useAuth();
  const router = useRouter();
  const [closePassword, setClosePassword] = useState("");
  const [closing, setClosing] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const [closeError, setCloseError] = useState<string | null>(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const tooShort = next.length > 0 && next.length < MIN_PASSWORD;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      await api.changePassword({ current_password: current, new_password: next });
      setCurrent("");
      setNext("");
      setDone(true);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The password was not changed.");
    } finally {
      setBusy(false);
    }
  }

  if (!user) return null;

  return (
    <div className="max-w-[620px]">
      <h1 className="text-[clamp(28px,3.6vw,40px)]">Your account</h1>

      <div className="mt-8">
        <SectionTitle>Details</SectionTitle>
        <dl className="card m-0 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2.5 text-[15px]">
          <dt className="text-mute text-[14px]">Name</dt>
          <dd className="m-0">{user.full_name}</dd>
          <dt className="text-mute text-[14px]">Email</dt>
          <dd className="m-0">{user.email}</dd>
          <dt className="text-mute text-[14px]">Organisation</dt>
          <dd className="m-0">{user.organisation_name}</dd>
          <dt className="text-mute text-[14px]">Joined</dt>
          <dd className="m-0 nums">{moment(user.created_at)}</dd>
        </dl>
      </div>

      <div className="mt-8">
        <SectionTitle>Invite a colleague</SectionTitle>
        <p className="text-[14px] text-mute mt-0 mb-3">
          Anyone who signs up with this code joins your organisation and sees the same
          invoices. Treat it like a password.
        </p>
        <code className="card block nums text-[15px] break-all">
          {user.organisation_invite_code}
        </code>
      </div>

      <div className="mt-8">
        <SectionTitle>Change password</SectionTitle>
        <form onSubmit={submit} className="card">
          <div className="mb-4">
            <label className="label" htmlFor="current-password">
              Current password
            </label>
            <input
              id="current-password"
              type="password"
              className="field"
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
              autoComplete="current-password"
              required
            />
          </div>

          <div>
            <label className="label" htmlFor="new-password">
              New password
            </label>
            <input
              id="new-password"
              type="password"
              className="field"
              value={next}
              onChange={(event) => setNext(event.target.value)}
              autoComplete="new-password"
              required
            />
            <p className={`text-[13px] m-0 mt-1.5 ${tooShort ? "text-amber" : "text-mute"}`}>
              At least {MIN_PASSWORD} characters, and not something commonly guessed.
            </p>
          </div>

          {error ? <ErrorNote message={error} /> : null}

          {done ? (
            <p className="card bg-greenbg mt-4 mb-0 text-[14px]">
              Password changed. Any other browser signed in as you has been signed out.
            </p>
          ) : null}

          <button type="submit" className="btn btn-primary mt-5" disabled={busy || tooShort}>
            {busy ? "Changing…" : "Change password"}
          </button>
        </form>
      </div>

      <div className="mt-10">
        <SectionTitle>Close this organisation</SectionTitle>
        <div className="card bg-redbg">
          <p className="m-0 text-[14px]">
            Closing retires <strong>{user.organisation_name}</strong>. Everyone is signed
            out, the invite code stops working, and nobody can sign in again.
          </p>
          <p className="m-0 mt-2 text-[14px] text-mute">
            <strong>Nothing is deleted.</strong> Every invoice, decision and audit line
            stays exactly where it is — an audit trail that could be erased would not be
            worth keeping. It can be reopened.
          </p>

          {!confirmClose ? (
            <button
              type="button"
              className="btn mt-4"
              onClick={() => setConfirmClose(true)}
            >
              Close organisation…
            </button>
          ) : (
            <div className="mt-4">
              <label className="label" htmlFor="close-password">
                Confirm with your password
              </label>
              <input
                id="close-password"
                type="password"
                className="field"
                value={closePassword}
                onChange={(event) => setClosePassword(event.target.value)}
                autoComplete="current-password"
              />
              {closeError ? <ErrorNote message={closeError} /> : null}
              <div className="flex flex-wrap gap-2.5 mt-4">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={closing || !closePassword}
                  onClick={async () => {
                    setClosing(true);
                    setCloseError(null);
                    try {
                      await api.closeOrganisation(closePassword);
                      setUser(null);
                      router.replace("/login");
                    } catch (caught) {
                      setCloseError(
                        caught instanceof ApiError
                          ? caught.message
                          : "The organisation was not closed.",
                      );
                      setClosing(false);
                    }
                  }}
                >
                  {closing ? "Closing…" : "Yes, close it"}
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setConfirmClose(false);
                    setClosePassword("");
                    setCloseError(null);
                  }}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
