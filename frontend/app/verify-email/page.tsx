"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Mark } from "@/components/Chrome";
import { Loading } from "@/components/Bits";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  const [state, setState] = useState<"working" | "done" | "failed">("working");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!token) {
      setState("failed");
      setMessage("This link is missing its token.");
      return;
    }
    api
      .verifyEmail(token)
      .then(() => setState("done"))
      .catch((caught: unknown) => {
        setState("failed");
        setMessage(
          caught instanceof ApiError ? caught.message : "That link could not be used.",
        );
      });
  }, [token]);

  return (
    <div className="max-w-[420px] mx-auto pt-10 pb-16">
      <div className="flex items-center gap-2.5 font-semibold text-teal mb-7">
        <Mark className="w-[26px] h-[26px]" />
        PromiseSync AI
      </div>

      <h1 className="text-[clamp(26px,3.2vw,34px)]">Confirm your email</h1>

      <div
        className={`card mt-6 ${state === "done" ? "bg-greenbg" : state === "failed" ? "bg-redbg" : ""}`}
      >
        {state === "working" ? <p className="m-0 text-[15px]">Checking the link…</p> : null}
        {state === "done" ? (
          <p className="m-0 text-[15px]">
            Confirmed. Decisions recorded under your name can now be traced to a mailbox
            you control.
          </p>
        ) : null}
        {state === "failed" ? <p className="m-0 text-[15px]">{message}</p> : null}
      </div>

      <p className="text-[14px] text-mute mt-5 text-center">
        <Link href="/" className="text-teal no-underline hover:underline">
          Go to the app
        </Link>
      </p>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Verify />
    </Suspense>
  );
}
