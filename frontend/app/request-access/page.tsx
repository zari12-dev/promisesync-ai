"use client";

/**
 * The front door for a company nobody has invited.
 *
 * With open signup off, an invite code is the only way in — which works for a
 * colleague joining an existing workspace and not at all for a company that
 * has never heard of us. This is where those ask.
 */

import Link from "next/link";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Mark } from "@/components/Chrome";
import { ErrorNote } from "@/components/Bits";

export default function RequestAccessPage() {
  const [fullName, setFullName] = useState("");
  const [organisation, setOrganisation] = useState("");
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.requestAccess({
        full_name: fullName,
        organisation_name: organisation,
        email,
        note: note.trim() || undefined,
      });
      setSent(true);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "That did not work.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-[480px] mx-auto pt-10 pb-16">
      <div className="flex items-center gap-2.5 font-semibold text-teal mb-7">
        <Mark className="w-[26px] h-[26px]" />
        PromiseSync AI
      </div>

      {sent ? (
        <>
          <h1 className="text-[clamp(26px,3.2vw,34px)]">Request received</h1>
          <div className="card bg-greenbg mt-6">
            <p className="m-0 text-[15px]">
              Thanks — your request is with us. If it is approved you will get an
              email with a code to set up your workspace.
            </p>
            <p className="m-0 mt-2 text-[14px] text-mute">
              Nothing has been created yet, and no account exists until you
              choose your own password.
            </p>
          </div>
        </>
      ) : (
        <>
          <h1 className="text-[clamp(26px,3.2vw,34px)]">Request access</h1>
          <p className="text-mute mt-2.5 text-[15px]">
            PromiseSync is invite-only while we are getting started. Tell us
            about your company and we will be in touch.
          </p>

          <form onSubmit={submit} className="card mt-6">
            <label className="label" htmlFor="full_name">
              Your name
            </label>
            <input
              id="full_name"
              className="field"
              value={fullName}
              onChange={(event) => setFullName(event.target.value)}
              autoComplete="name"
              maxLength={200}
              required
            />

            <label className="label mt-4" htmlFor="organisation">
              Company
            </label>
            <input
              id="organisation"
              className="field"
              value={organisation}
              onChange={(event) => setOrganisation(event.target.value)}
              autoComplete="organization"
              maxLength={200}
              required
            />

            <label className="label mt-4" htmlFor="email">
              Work email
            </label>
            <input
              id="email"
              type="email"
              className="field"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              required
            />

            <label className="label mt-4" htmlFor="note">
              Anything we should know{" "}
              <span className="text-mute font-normal">(optional)</span>
            </label>
            <textarea
              id="note"
              className="field min-h-[90px]"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              maxLength={2000}
              placeholder="How many supplier invoices do you handle in a month?"
            />

            {error ? <ErrorNote message={error} /> : null}

            <button
              type="submit"
              className="btn btn-primary w-full mt-5"
              disabled={busy}
            >
              {busy ? "Sending…" : "Request access"}
            </button>
          </form>
        </>
      )}

      <p className="text-[14px] text-mute mt-5 text-center">
        Already have an account?{" "}
        <Link href="/login" className="text-teal no-underline hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
