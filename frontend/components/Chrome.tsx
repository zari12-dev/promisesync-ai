"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useReviewer } from "@/lib/hooks";

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/invoices", label: "Invoices" },
  { href: "/upload", label: "Upload" },
  { href: "/audit", label: "Audit trail" },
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

export function Chrome({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { reviewer, setReviewer, ready } = useReviewer();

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

          <label className="ml-auto flex items-center gap-2 text-[13px] text-mute">
            <span className="whitespace-nowrap">Reviewer</span>
            <input
              value={ready ? reviewer : ""}
              onChange={(event) => setReviewer(event.target.value)}
              placeholder="your name"
              aria-label="Your name, recorded on every decision"
              className="field !min-h-9 !py-1.5 !px-2.5 !text-[14px] max-w-[150px]"
            />
          </label>
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-[1240px] px-[max(5vw,16px)] py-8">
        {children}
      </main>

      <footer className="border-t border-rule mt-8">
        <div className="mx-auto w-full max-w-[1240px] px-[max(5vw,16px)] py-5 text-[13px] text-mute">
          Every invoice is checked against its purchase order and the deals agreed on
          calls. Decisions are final and recorded in the audit trail.
        </div>
      </footer>
    </div>
  );
}
