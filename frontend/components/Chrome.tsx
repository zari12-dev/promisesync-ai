"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { useAuth } from "@/components/AuthProvider";

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/invoices", label: "Invoices" },
  { href: "/purchase-orders", label: "Orders" },
  { href: "/recording", label: "Recording" },
  { href: "/upload", label: "Upload" },
  { href: "/connections", label: "Connections" },
  { href: "/audit", label: "Audit trail" },
];

/** Pages that get no navigation: you are not signed in yet. */
const BARE_PATHS = [
  "/about",
  "/security",
  "/integrations",
  "/how-it-works",
  "/welcome",
  "/login",
  "/signup",
  "/forgot-password",
  "/reset-password",
  "/verify-email",
  "/request-access",
];

export function Mark({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={className}>
      <circle cx="16" cy="16" r="14" fill="none" stroke="currentColor" strokeWidth="2.5" />
      <path
        d="M9 16.5l4.5 4.5L23 11.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}

/** Hands over the code a colleague needs to join this organisation. */
function InviteButton({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      window.prompt("Copy this invite code:", code);
    }
  }

  return (
    <button
      type="button"
      className="btn btn-sm"
      onClick={() => void copy()}
      title="Share this code so a colleague can join your organisation"
    >
      {copied ? "Code copied" : "Invite a colleague"}
    </button>
  );
}

export function Chrome({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, signOut } = useAuth();

  if (BARE_PATHS.includes(pathname)) {
    return (
      <div className="min-h-dvh mx-auto w-full max-w-[1240px] px-[max(5vw,16px)]">
        {children}
      </div>
    );
  }

  return (
    <div className="min-h-dvh flex flex-col">
      <header className="border-b border-rule">
        <div className="mx-auto w-full max-w-[1240px] px-[max(5vw,16px)] py-4 flex flex-wrap items-center gap-x-6 gap-y-3">
          <Link
            href="/"
            className="flex items-center gap-2.5 font-semibold text-teal no-underline shrink-0"
          >
            <Mark className="w-[26px] h-[26px]" />
            PromiseSync AI
          </Link>

          {user ? (
            <span className="text-[14px] text-mute border-l border-rule pl-4 hidden md:block">
              {user.organisation_name}
            </span>
          ) : null}

          <nav className="flex items-center gap-1 flex-wrap" aria-label="Main">
            {NAV.map((item) => {
              const active = isActive(pathname, item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`px-3 py-2 rounded-lg text-[15px] no-underline transition-colors ${
                    active
                      ? "bg-ink text-bg font-medium"
                      : "text-mute hover:text-ink hover:bg-surface"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          {user ? (
            <div className="ml-auto flex items-center gap-3">
              <span
                aria-hidden="true"
                className="w-8 h-8 rounded-full bg-tealbg text-teal grid place-items-center text-[13px] font-semibold shrink-0"
              >
                {initials(user.full_name)}
              </span>
              <Link
                href="/account"
                className="text-[14px] leading-tight hidden sm:block no-underline text-ink"
              >
                <span className="block font-medium">{user.full_name}</span>
                <span className="block text-mute text-[13px]">{user.email}</span>
              </Link>
              <InviteButton code={user.organisation_invite_code} />
              <button type="button" className="btn btn-sm" onClick={() => void signOut()}>
                Sign out
              </button>
            </div>
          ) : null}
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-[1240px] px-[max(5vw,16px)] py-8">
        {children}
      </main>

      <footer className="border-t border-rule mt-8">
        <div className="mx-auto w-full max-w-[1240px] px-[max(5vw,16px)] py-5 text-[13px] text-mute">
          Every invoice is checked against its purchase order and the deals agreed on
          calls. Decisions are final and recorded in the audit trail under your name.
        </div>
      </footer>
    </div>
  );
}
