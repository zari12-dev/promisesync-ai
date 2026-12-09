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
  const [orgName, setOrgName] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [joining, setJoining] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const passwordShort = signup && password.length > 0 && password.length < MIN_PASSWORD;
  const orgMissing = signup && (joining ? !inviteCode.trim() : !orgName.trim());

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const user = signup
        ? await api.signup({
            email,
            full_name: fullName,
            password,
            // One or the other: a new workspace, or a colleague's existing one
            ...(joining
              ? { invite_code: inviteCode.trim() }
              : { organisation_name: orgName.trim() }),
          })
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

        {signup ? (
          <div className="mb-4">
            <div className="flex items-center justify-between gap-3 mb-1.5">
              <span className="label !mb-0">
                {joining ? "Invite code" : "Organisation"}
              </span>
              <button
                type="button"
                className="text-[13px] text-teal bg-transparent border-0 p-0 cursor-pointer hover:underline"
                onClick={() => setJoining((value) => !value)}
              >
                {joining ? "Start a new one instead" : "I have an invite code"}
              </button>
            </div>

            {joining ? (
              <>
                <input
                  id="invite-code"
                  className="field"
                  value={inviteCode}
                  onChange={(event) => setInviteCode(event.target.value)}
                  placeholder="Paste the code a colleague sent you"
                  required
                />
                <p className="text-[13px] text-mute m-0 mt-1.5">
                  You will join their workspace and see the same invoices.
                </p>
              </>
            ) : (
              <>
                <input
                  id="organisation-name"
                  className="field"
                  value={orgName}
                  onChange={(event) => setOrgName(event.target.value)}
                  placeholder="Your company name"
                  autoComplete="organization"
                  required
                />
                <p className="text-[13px] text-mute m-0 mt-1.5">
                  A new, empty workspace. Only people you invite can see it.
                </p>
              </>
            )}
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
          {!signup ? (
            <p className="text-[13px] m-0 mt-1.5">
              <Link href="/forgot-password" className="text-teal no-underline hover:underline">
                Forgotten your password?
              </Link>
            </p>
          ) : null}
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
          disabled={busy || passwordShort || orgMissing}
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
            Have an invite code?{" "}
            <Link href="/signup" className="text-teal no-underline hover:underline">
              Create an account
            </Link>
          </>
        )}
      </p>

      {/* Without this, a company with no colleague to ask has no way in at
          all: an invite code is the only door, and nobody to get one from. */}
      {signup ? null : (
        <p className="text-[14px] text-mute mt-2 text-center">
          New company?{" "}
          <Link
            href="/request-access"
            className="text-teal no-underline hover:underline"
          >
            Request access
          </Link>
        </p>
      )}
    </div>
  );
}
