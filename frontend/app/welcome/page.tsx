"use client";

/**
 * The page somebody sees before they have an account.
 *
 * Public, no API calls, nothing to load — a visitor who has never heard of
 * this should understand what it does and what it costs without a single
 * request going to the backend.
 */

import Link from "next/link";
import {
  ClosingCta,
  MarketingFooter,
  MarketingNav,
} from "@/components/Marketing";

const STEPS = [
  {
    n: "1",
    title: "Connect or upload",
    body: "QuickBooks, Zoom and Google Meet, recordings from your own computer — or upload by hand.",
  },
  {
    n: "2",
    title: "Every promise is found",
    body: "Credits, shortfalls and discounts, quoted word for word.",
  },
  {
    n: "3",
    title: "Each invoice is checked",
    body: "Against its order and what was agreed. Anything else stops.",
  },
  {
    n: "4",
    title: "A person decides",
    body: "A reviewer decides. The decision is recorded permanently.",
  },
];

const FEATURES = [
  {
    title: "Checked against the call, not just the order",
    body: "The $150 credit promised on a Tuesday call is in no purchase order. That is exactly the money that goes missing.",
  },
  {
    title: "An audit trail that cannot be rewritten",
    body: "Append-only, enforced by the database. Rows cannot be edited or deleted, by us or by you.",
  },
  {
    title: "Evidence, not a score",
    body: "Every verdict shows the invoice line, the order line, and the supplier's own words.",
  },
  {
    title: "Nothing is approved without a person",
    body: "The system flags and explains. A named reviewer makes every decision.",
  },
];

// Both plans are the whole product. The only difference is how many
// invoices a month it will carry — so the feature lists are deliberately
// identical rather than padded to look different.
const INCLUDED = [
  "Every invoice checked against its purchase order",
  "Promises read from call transcripts and email",
  "QuickBooks, Zoom and Google Meet connected",
  "Append-only audit trail, exportable as proof",
  "Human review queue with recorded decisions",
];

const PLANS = [
  {
    name: "Starter",
    price: "$805",
    per: "per month",
    volume: "Up to 2,500 invoices a month",
    line: "For a finance team that wants the leaks closed.",
    badge: null,
    highlight: false,
  },
  {
    name: "Scale",
    price: "$1,105",
    per: "per month",
    volume: "Up to 5,000 invoices a month",
    line: "For twice the volume, at well under twice the price.",
    badge: "Double the volume",
    highlight: true,
  },
];

const QUESTIONS = [
  {
    q: "Does it pay invoices or contact suppliers?",
    a: "No. It reviews and records. Paying and disputing stay with your team.",
  },
  {
    q: "What happens when it is not sure?",
    a: "It says so, and sends the invoice to a person. A wrong 'verified' costs more than a question.",
  },
  {
    q: "Can anything be deleted from the audit trail?",
    a: "No, and neither can we. The database refuses it.",
  },
];

function Check() {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className="w-4 h-4 shrink-0 mt-[3px] text-teal"
    >
      <path
        d="M3 8.5l3.2 3.2L13 5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export default function WelcomePage() {
  return (
    <div className="pb-20">
      <MarketingNav />

      {/* ---- hero ---- */}
      <section className="pt-12 pb-14 max-w-[760px]">
        <p className="text-teal text-[14px] font-medium tracking-wide uppercase m-0">
          Supplier invoice auditing
        </p>
        <h1 className="text-[clamp(30px,4.6vw,50px)] leading-[1.08] mt-3 mb-0">
          Your supplier agreed to it on the call.{" "}
          <span className="text-teal">Then invoiced you anyway.</span>
        </h1>
        <p className="text-mute text-[16px] leading-relaxed mt-4 mb-0 max-w-[620px]">
          Every invoice checked against its purchase order <em>and</em> against
          what was promised on the call. Overbilled or unclear ones stop and
          wait for a person.
        </p>
        <div className="flex gap-3 mt-8 flex-wrap">
          <Link href="/request-access" className="btn btn-primary">
            Request access
          </Link>
          <Link href="/login" className="btn">
            I already have an account
          </Link>
        </div>
        <p className="text-mute text-[13px] mt-4 mb-0">
          Invite-only while we are getting started.
        </p>
      </section>

      {/* ---- the problem ---- */}
      <section className="card bg-tealbg border-0">
        <p className="m-0 text-[17px] leading-relaxed">
          A purchase order records what you agreed <strong>in writing</strong>.
          It says nothing about the 10% your supplier offered when a delivery
          slipped, or the $150 credit they promised on a Tuesday call.
        </p>
        <p className="m-0 mt-3 text-[17px] leading-relaxed">
          Nobody checks those. So they are quietly never applied — and that is
          the money that goes missing.
        </p>
      </section>

      {/* ---- how it works ---- */}
      <section className="pt-14">
        <h2 className="text-[clamp(21px,2.6vw,28px)] m-0">How it works</h2>
        <div className="grid gap-4 mt-6 [grid-template-columns:repeat(auto-fit,minmax(230px,1fr))]">
          {STEPS.map((step) => (
            <div key={step.n} className="card">
              <div className="w-7 h-7 rounded-full bg-tealbg text-teal font-semibold text-[14px] grid place-items-center">
                {step.n}
              </div>
              <h3 className="text-[16px] mt-3 mb-1.5">{step.title}</h3>
              <p className="m-0 text-[14px] text-mute leading-relaxed">
                {step.body}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* ---- features ---- */}
      <section className="pt-14">
        <h2 className="text-[clamp(21px,2.6vw,28px)] m-0">
          Built to be trusted with the answer
        </h2>
        <p className="text-mute mt-2 mb-0 max-w-[620px]">
          Anything that says an invoice is wrong must show its working.
        </p>
        <div className="grid gap-4 mt-6 sm:grid-cols-2 max-w-[860px]">
          {FEATURES.map((feature) => (
            <div key={feature.title} className="card">
              <h3 className="text-[16px] m-0 mb-2">{feature.title}</h3>
              <p className="m-0 text-[14px] text-mute leading-relaxed">
                {feature.body}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* ---- pricing ---- */}
      <section className="pt-14" id="pricing">
        <h2 className="text-[clamp(21px,2.6vw,28px)] m-0">Pricing</h2>
        <p className="text-mute mt-2 mb-0">
          Both plans are the whole product. Pick the one that fits your volume.
        </p>

        <p className="inline-flex items-center gap-2 bg-greenbg text-[14px] font-medium rounded px-3 py-1.5 mt-4 mb-0">
          <Check />
          $0 setup fee
        </p>

        <div className="grid gap-4 mt-5 [grid-template-columns:repeat(auto-fit,minmax(290px,1fr))] items-start max-w-[760px]">
          {PLANS.map((plan) => (
            <div
              key={plan.name}
              className={
                "card relative" +
                (plan.highlight ? " border-teal border-2" : "")
              }
            >
              {plan.badge ? (
                <span className="absolute -top-2.5 left-5 bg-teal text-oncolor text-[11px] font-semibold tracking-wide uppercase px-2 py-0.5 rounded">
                  {plan.badge}
                </span>
              ) : null}

              <h3 className="text-[18px] m-0">{plan.name}</h3>
              <p className="text-[13px] text-mute m-0 mt-1">{plan.line}</p>

              <p className="m-0 mt-4">
                <span className="text-[32px] font-semibold">{plan.price}</span>
                <span className="text-[13px] text-mute"> {plan.per}</span>
              </p>
              <p className="m-0 mt-1 text-[14px] font-medium text-teal">
                {plan.volume}
              </p>
              <p className="m-0 mt-1 text-[13px] text-mute">
                No setup fee, no onboarding charge.
              </p>

              <ul className="list-none p-0 m-0 mt-4 pt-4 border-t border-rule grid gap-2">
                {INCLUDED.map((feature) => (
                  <li key={feature} className="flex gap-2 text-[14px]">
                    <Check />
                    <span>{feature}</span>
                  </li>
                ))}
              </ul>

              <Link
                href="/request-access"
                className={
                  "btn w-full mt-5 justify-center" +
                  (plan.highlight ? " btn-primary" : "")
                }
              >
                Request access
              </Link>
            </div>
          ))}
        </div>

        <p className="text-[13px] text-mute mt-4 mb-0">
          Prices in USD, billed monthly. An invoice counts once, however many
          times it is checked. Need more than 5,000 a month?{" "}
          <Link
            href="/request-access"
            className="text-teal no-underline hover:underline"
          >
            Tell us your volume
          </Link>
          .
        </p>
      </section>

      {/* ---- questions ---- */}
      <section className="pt-14">
        <h2 className="text-[clamp(21px,2.6vw,28px)] m-0">
          Questions people actually ask
        </h2>
        <div className="grid gap-3 mt-6 max-w-[760px]">
          {QUESTIONS.map((item) => (
            <div key={item.q} className="card">
              <h3 className="text-[15px] m-0 mb-1.5">{item.q}</h3>
              <p className="m-0 text-[14px] text-mute leading-relaxed">
                {item.a}
              </p>
            </div>
          ))}
        </div>
      </section>

      <ClosingCta />
      <MarketingFooter />
    </div>
  );
}
