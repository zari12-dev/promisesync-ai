"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Mark } from "@/components/Chrome";
import { ErrorNote, Loading } from "@/components/Bits";

const MIN_PASSWORD = 8; // app/core/security.py: MIN_PASSWORD_LENGTH

function ResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  const { setUser } = useAuth();

  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const tooShort = password.length > 0 && password.length < MIN_PASSWORD;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setUser(await api.resetPassword(token, password));
      router.replace("/");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "That did not work.");
      setBusy(false);
    }
  }

  return (
    <div className="max-w-[420px] mx-auto pt-10 pb-16">
      <div className="flex items-center gap-2.5 font-semibold text-teal mb-7">
        <Mark className="w-[26px] h-[26px]" />
        PromiseSync AI
      </div>

      <h1 className="text-[clamp(26px,3.2vw,34px)]">Choose a new password</h1>

      {!token ? (
        <div className="card bg-redbg mt-6">
          <p className="m-0 text-[15px]">
            This link is missing its token. Open the link from the email exactly as it
            was sent.
          </p>
        </div>
      ) : (
        <form onSubmit={submit} className="card mt-6">
          <label className="label" htmlFor="new-password">
            New password
          </label>
          <input
            id="new-password"
            type="password"
            className="field"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="new-password"
            required
          />
          <p className={`text-[13px] m-0 mt-1.5 ${tooShort ? "text-amber" : "text-mute"}`}>
            At least {MIN_PASSWORD} characters, and not something commonly guessed.
          </p>

          {error ? <ErrorNote message={error} /> : null}

          <p className="text-[13px] text-mute m-0 mt-3">
            Every other browser signed in as you will be signed out.
          </p>

          <button
            type="submit"
            className="btn btn-primary w-full mt-4"
            disabled={busy || tooShort || !password}
          >
            {busy ? "Saving…" : "Set the new password"}
          </button>
        </form>
      )}

      <p className="text-[14px] text-mute mt-5 text-center">
        <Link href="/forgot-password" className="text-teal no-underline hover:underline">
          Ask for a new link
        </Link>
      </p>
    </div>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ResetForm />
    </Suspense>
  );
}
