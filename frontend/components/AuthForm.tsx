"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { Mark } from "@/components/Chrome";
import { ErrorNote } from "@/components/Bits";

const MIN_PASSWORD = 8; // app/core/security.py: MIN_PASSWORD_LENGTH

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const signup = mode === "signup";
  const router = useRouter();
  const { setUser } = useAuth();

  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const passwordShort = signup && password.length > 0 && password.length < MIN_PASSWORD;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const user = signup
        ? await api.signup({ email, full_name: fullName, password })
        : await api.login({ email, password });
      setUser(user);
      router.replace("/");
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Something went wrong. Try again.",
      );
      setBusy(false);
    }
  }

  return (
    <div className="max-w-[420px] mx-auto pt-10 pb-16">
      <div className="flex items-center gap-2.5 font-semibold text-teal mb-7">
        <Mark className="w-[26px] h-[26px]" />
        PromiseSync AI
      </div>

      <h1 className="text-[clamp(26px,3.2vw,34px)]">
        {signup ? "Create an account" : "Sign in"}
      </h1>
      <p className="text-mute mt-2.5 text-[15px]">
        {signup
          ? "Every decision you record is stored under your name in the audit trail."
          : "Review supplier invoices against their orders and the deals agreed on calls."}
      </p>

      <form onSubmit={submit} className="card mt-6">
        {signup ? (
          <div className="mb-4">
            <label className="label" htmlFor="full-name">
              Full name
            </label>
            <input
              id="full-name"
              className="field"
              value={fullName}
              onChange={(event) => setFullName(event.target.value)}
              autoComplete="name"
              placeholder="As it should appear on decisions"
              required
            />
          </div>
        ) : null}

        <div className="mb-4">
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
        </div>

        <div>
          <label className="label" htmlFor="password">
            Password
          </label>
          <input
            id="password"
            type="password"
            className="field"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete={signup ? "new-password" : "current-password"}
            aria-describedby={signup ? "password-help" : undefined}
            required
          />
          {signup ? (
            <p
              id="password-help"
              className={`text-[13px] m-0 mt-1.5 ${passwordShort ? "text-amber" : "text-mute"}`}
            >
              At least {MIN_PASSWORD} characters.
            </p>
          ) : null}
        </div>

        {error ? <ErrorNote message={error} /> : null}

        <button
          type="submit"
          className="btn btn-primary w-full mt-5"
          disabled={busy || passwordShort}
        >
          {busy ? "Just a moment…" : signup ? "Create account" : "Sign in"}
        </button>
      </form>

      <p className="text-[14px] text-mute mt-5 text-center">
        {signup ? (
          <>
            Already have an account?{" "}
            <Link href="/login" className="text-teal no-underline hover:underline">
              Sign in
            </Link>
          </>
        ) : (
          <>
            No account yet?{" "}
            <Link href="/signup" className="text-teal no-underline hover:underline">
              Create one
            </Link>
          </>
        )}
      </p>
    </div>
  );
}
