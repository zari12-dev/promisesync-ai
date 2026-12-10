"use client";

/**
 * The shell every page before sign-in shares.
 *
 * Marketing pages make no API calls — a visitor who has never heard of this
 * should be able to read all of it with the backend switched off.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Mark } from "@/components/Chrome";

const NAV = [
  { href: "/how-it-works", label: "How it works" },
  { href: "/integrations", label: "Integrations" },
  { href: "/security", label: "Security" },
  { href: "/about", label: "About" },
  { href: "/welcome#pricing", label: "Pricing" },
];

export function MarketingNav() {
  const pathname = usePathname();
  return (
    <header className="flex items-center justify-between gap-4 flex-wrap py-5">
      <Link
        href="/welcome"
        className="flex items-center gap-2.5 font-semibold text-teal no-underline"
      >
        <Mark className="w-[26px] h-[26px]" />
        PromiseSync AI
      </Link>

      <nav className="flex items-center gap-1 flex-wrap">
        {NAV.map((item) => {
          const here = pathname === item.href.split("#")[0];
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={here ? "page" : undefined}
              className={
                "text-[14px] no-underline px-2.5 py-1.5 rounded hover:text-ink " +
                (here ? "text-ink font-medium" : "text-mute")
              }
            >
              {item.label}
            </Link>
          );
        })}
        <Link href="/login" className="btn btn-sm ml-1">
          Sign in
        </Link>
        <Link href="/request-access" className="btn btn-sm btn-primary">
          Request access
        </Link>
      </nav>
    </header>
  );
}

export function MarketingFooter() {
  return (
    <footer className="pt-10 mt-16 border-t border-rule">
      <div className="flex justify-between gap-8 flex-wrap">
        <div className="max-w-[300px]">
          <span className="flex items-center gap-2 font-semibold text-teal">
            <Mark className="w-[20px] h-[20px]" />
            PromiseSync AI
          </span>
          <p className="text-[13px] text-mute mt-2 mb-0 leading-relaxed">
            Supplier invoices, checked against the order and against what was
            agreed on the call.
          </p>
        </div>

        <div className="flex gap-10 flex-wrap text-[13px]">
          <FooterColumn
            title="Product"
            links={[
              { href: "/how-it-works", label: "How it works" },
              { href: "/integrations", label: "Integrations" },
              { href: "/security", label: "Security" },
              { href: "/welcome#pricing", label: "Pricing" },
            ]}
          />
          <FooterColumn
            title="Company"
            links={[
              { href: "/about", label: "About" },
              { href: "/request-access", label: "Request access" },
              { href: "/login", label: "Sign in" },
            ]}
          />
        </div>
      </div>

      <p className="text-[12px] text-mute mt-10 mb-0">
        © {new Date().getFullYear()} PromiseSync AI
      </p>
    </footer>
  );
}

function FooterColumn({
  title,
  links,
}: {
  title: string;
  links: { href: string; label: string }[];
}) {
  return (
    <div>
      <p className="m-0 mb-2.5 font-semibold text-[11px] tracking-[0.07em] uppercase text-mute">
        {title}
      </p>
      <ul className="list-none p-0 m-0 grid gap-1.5">
        {links.map((link) => (
          <li key={link.href}>
            <Link
              href={link.href}
              className="text-mute no-underline hover:text-ink"
            >
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The page title block every marketing page opens with. */
export function PageHero({
  eyebrow,
  title,
  lede,
}: {
  eyebrow: string;
  title: React.ReactNode;
  lede: string;
}) {
  return (
    <section className="pt-10 pb-10 max-w-[720px]">
      <p className="text-teal text-[13px] font-medium tracking-[0.08em] uppercase m-0">
        {eyebrow}
      </p>
      <h1 className="text-[clamp(28px,4.2vw,46px)] leading-[1.1] mt-3 mb-0">
        {title}
      </h1>
      <p className="text-mute text-[16px] leading-relaxed mt-4 mb-0">{lede}</p>
    </section>
  );
}

export function Section({
  title,
  lede,
  children,
}: {
  title: string;
  lede?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="pt-14">
      <h2 className="text-[clamp(21px,2.6vw,28px)] m-0">{title}</h2>
      {lede ? (
        <p className="text-mute mt-2 mb-0 max-w-[620px] text-[15px]">{lede}</p>
      ) : null}
      <div className="mt-6">{children}</div>
    </section>
  );
}

/** The closing call to action, identical on every page on purpose. */
export function ClosingCta() {
  return (
    <section className="pt-14">
      <div className="card bg-tealbg border-0 text-center">
        <h2 className="text-[clamp(20px,2.5vw,27px)] m-0">
          Find out what you have already been overbilled
        </h2>
        <p className="text-mute mt-2.5 mb-0 max-w-[480px] mx-auto text-[15px]">
          Nothing is created until we approve the request.
        </p>
        <div className="flex gap-3 mt-6 justify-center flex-wrap">
          <Link href="/request-access" className="btn btn-primary">
            Request access
          </Link>
          <Link href="/login" className="btn">
            Sign in
          </Link>
        </div>
      </div>
    </section>
  );
}

/** A status chip for something that is built but not yet switched on. */
export function Availability({ state }: { state: "live" | "building" }) {
  return state === "live" ? (
    <span className="pill pill-green">Available</span>
  ) : (
    <span className="pill pill-amber">In development</span>
  );
}
