"use client";

import {
  ClosingCta,
  MarketingFooter,
  MarketingNav,
  PageHero,
  Section,
} from "@/components/Marketing";

const STAGES = [
  {
    n: "01",
    title: "Documents come in",
    body: "Invoices, purchase orders and call transcripts arrive from a connector or an upload. Each one is stored exactly as received — the original is never edited, only read.",
  },
  {
    n: "02",
    title: "Promises are found in the transcript",
    body: "Credits, shortfalls and percentage discounts are picked out of what the supplier said. A promise is only recorded when the quote appears word for word in the file, and when the supplier was the one who said it.",
  },
  {
    n: "03",
    title: "The invoice is checked",
    body: "Line by line against its purchase order, then against every promise that applies. The expected figure is built from the evidence, not estimated.",
  },
  {
    n: "04",
    title: "A verdict, with its reasons",
    body: "Verified, overbilled, or pending review. Each verdict carries the invoice line, the order line and the supplier's own words that produced it.",
  },
  {
    n: "05",
    title: "A person decides what happens",
    body: "Anything not clearly correct goes to a named reviewer. Nothing is approved, paid or disputed by the system.",
  },
  {
    n: "06",
    title: "The decision is recorded for good",
    body: "Every step above is written to an append-only trail the database itself refuses to alter. Months later, the whole chain can be replayed.",
  },
];

const VERDICTS = [
  {
    tone: "pill-green",
    label: "Verified",
    body: "Matches the order and every promise that applies. No action needed.",
  },
  {
    tone: "pill-red",
    label: "Overbilled",
    body: "Asks for more than the order and the agreed deals allow. The difference is shown in money.",
  },
  {
    tone: "pill-amber",
    label: "Pending review",
    body: "Something could not be settled by the rules alone — a figure that does not add up, or a promise read with too little confidence.",
  },
  {
    tone: "pill-teal",
    label: "Resolved",
    body: "A reviewer has decided. The decision is final and attributed.",
  },
];

export default function HowItWorksPage() {
  return (
    <div className="pb-16">
      <MarketingNav />

      <PageHero
        eyebrow="How it works"
        title="Six steps, and a person at the end of them."
        lede="Nothing here is a black box. Every verdict can be traced back to a line in a document you supplied."
      />

      <Section title="The path an invoice takes">
        <ol className="list-none p-0 m-0 grid gap-3 max-w-[760px]">
          {STAGES.map((stage) => (
            <li key={stage.n} className="card flex gap-4">
              <span className="text-teal font-semibold text-[13px] nums pt-0.5">
                {stage.n}
              </span>
              <div>
                <h3 className="text-[16px] m-0">{stage.title}</h3>
                <p className="m-0 mt-1.5 text-[14px] text-mute leading-relaxed">
                  {stage.body}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </Section>

      <Section
        title="The four verdicts"
        lede="There is no fifth. An invoice is always in one of these."
      >
        <div className="grid gap-4 sm:grid-cols-2 max-w-[860px]">
          {VERDICTS.map((verdict) => (
            <div key={verdict.label} className="card">
              <span className={`pill ${verdict.tone}`}>{verdict.label}</span>
              <p className="m-0 mt-3 text-[14px] text-mute leading-relaxed">
                {verdict.body}
              </p>
            </div>
          ))}
        </div>
      </Section>

      <Section
        title="Where the line is drawn"
        lede="The rule that decides whether a machine may settle an invoice, or whether a person must."
      >
        <div className="card bg-tealbg border-0 max-w-[700px]">
          <p className="m-0 text-[15px] leading-relaxed">
            A promise read from a transcript carries a confidence score. Below{" "}
            <strong>90%</strong> it cannot be applied automatically, whatever
            the figures say — the invoice goes to a person instead.
          </p>
          <p className="m-0 mt-3 text-[15px] leading-relaxed">
            When a language model reads the transcript, its findings are capped{" "}
            <em>below</em> that threshold by design. A model may propose a
            promise. It can never be the reason an invoice is approved.
          </p>
        </div>
      </Section>

      <Section
        title="What it will not do"
        lede="Worth stating plainly, because most tools in this space do the opposite."
      >
        <ul className="list-none p-0 m-0 grid gap-2 max-w-[640px] text-[15px]">
          {[
            "Pay an invoice, or release a payment.",
            "Email or dispute with your supplier on your behalf.",
            "Approve anything without a named person.",
            "Change a figure in your accounting system.",
            "Delete or amend a record once it is written.",
          ].map((line) => (
            <li key={line} className="flex gap-2.5">
              <span className="text-red font-semibold">✕</span>
              {line}
            </li>
          ))}
        </ul>
      </Section>

      <ClosingCta />
      <MarketingFooter />
    </div>
  );
}
