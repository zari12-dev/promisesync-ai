"use client";

import {
  ClosingCta,
  MarketingFooter,
  MarketingNav,
  PageHero,
  Section,
} from "@/components/Marketing";

const CONTROLS = [
  {
    title: "The audit trail cannot be rewritten",
    body: "Append-only is enforced by database triggers that refuse UPDATE, DELETE and TRUNCATE on the trail. Not a policy, not application code that could be bypassed — the database itself declines.",
  },
  {
    title: "One organisation cannot see another",
    body: "Every record carries the organisation it belongs to, and every query is scoped to the signed-in user's organisation. Separation is in the data model, not in a filter somebody might forget.",
  },
  {
    title: "Passwords are hashed with Argon2id",
    body: "The memory-hard algorithm recommended for new systems. Sessions are httpOnly cookies, 14 days, revocable. Reset tokens are stored only as SHA-256 hashes.",
  },
  {
    title: "Supplier credentials are encrypted at rest",
    body: "Connector tokens and client secrets are encrypted before they reach the database, with a key the database never holds.",
  },
  {
    title: "A forgotten-password form reveals nothing",
    body: "It answers identically whether or not an address has an account. An attacker cannot use it to learn who your staff are.",
  },
  {
    title: "Sign-in is rate limited",
    body: "Repeated attempts are slowed and recorded, so a stolen password list cannot simply be replayed against you.",
  },
];

const DATA = [
  {
    q: "What leaves your systems?",
    a: "Invoices, purchase orders and transcripts you connect or upload. Nothing else is read, and nothing is written back to your accounting system.",
  },
  {
    q: "What does a language model see?",
    a: "Only the transcript text, and only when you have switched a model on. Never invoices, purchase orders, amounts, supplier names or the audit trail. With no model configured, none of your data reaches a third party at all.",
  },
  {
    q: "Can we delete our data?",
    a: "An organisation can be closed and its working data removed. The audit trail is the exception: it is append-only by design, which is the whole reason it is worth anything to an auditor.",
  },
  {
    q: "Who can see an invoice?",
    a: "Only signed-in members of the organisation that uploaded it. An exported audit proof is a self-contained file you choose to share.",
  },
];

export default function SecurityPage() {
  return (
    <div className="pb-16">
      <MarketingNav />

      <PageHero
        eyebrow="Security"
        title="A record worth showing an auditor."
        lede="This software tells a finance team their supplier overcharged them. If the record behind that claim could be quietly edited, it would be worth nothing."
      />

      <Section title="How it is built">
        <div className="grid gap-4 sm:grid-cols-2 max-w-[900px]">
          {CONTROLS.map((control) => (
            <div key={control.title} className="card">
              <h3 className="text-[15px] m-0">{control.title}</h3>
              <p className="m-0 mt-2 text-[14px] text-mute leading-relaxed">
                {control.body}
              </p>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Your data">
        <div className="grid gap-3 max-w-[760px]">
          {DATA.map((item) => (
            <div key={item.q} className="card">
              <h3 className="text-[15px] m-0">{item.q}</h3>
              <p className="m-0 mt-1.5 text-[14px] text-mute leading-relaxed">
                {item.a}
              </p>
            </div>
          ))}
        </div>
      </Section>

      <Section title="What we have not done yet">
        <div className="card bg-amberbg border-0 max-w-[700px]">
          <p className="m-0 text-[15px] leading-relaxed">
            PromiseSync is early, and we would rather say so than imply
            otherwise. We hold <strong>no third-party certification</strong> —
            no SOC 2, no ISO 27001, no independent penetration test. The
            controls above are real and you can ask us to demonstrate any of
            them, but they have not been audited by anyone else.
          </p>
          <p className="m-0 mt-3 text-[15px] leading-relaxed">
            If your procurement process requires a certification, tell us
            early. We would rather lose the deal than pretend.
          </p>
        </div>
      </Section>

      <ClosingCta />
      <MarketingFooter />
    </div>
  );
}
