"use client";

import Link from "next/link";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Mark } from "@/components/Chrome";
import { ErrorNote } from "@/components/Bits";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.forgotPassword(email);
      setSent(true);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-[420px] mx-auto pt-10 pb-16">
      <div className="flex items-center gap-2.5 font-semibold text-teal mb-7">
        <Mark className="w-[26px] h-[26px]" />
        PromiseSync AI
      </div>

      <h1 className="text-[clamp(26px,3.2vw,34px)]">Reset your password</h1>

      {sent ? (
        <div className="card bg-greenbg mt-6">
          <p className="m-0 text-[15px]">
            If that address has an account, a reset link is on its way. It is good for
            one hour.
          </p>
          <p className="m-0 mt-2 text-[14px] text-mute">
            Nothing has changed yet — your current password still works until you use
            the link.
          </p>
        </div>
      ) : (
        <>
          <p className="text-mute mt-2.5 text-[15px]">
            Enter your email and we will send you a link to choose a new password.
          </p>

          <form onSubmit={submit} className="card mt-6">
            <label className="label" htmlFor="email">
              Email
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

            {error ? <ErrorNote message={error} /> : null}

            <button type="submit" className="btn btn-primary w-full mt-5" disabled={busy}>
              {busy ? "Sending…" : "Send the link"}
            </button>
          </form>
        </>
      )}

      <p className="text-[14px] text-mute mt-5 text-center">
        <Link href="/login" className="text-teal no-underline hover:underline">
          Back to sign in
        </Link>
      </p>
    </div>
  );
}
