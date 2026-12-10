"use client";

import {
  ClosingCta,
  MarketingFooter,
  MarketingNav,
  PageHero,
  Section,
} from "@/components/Marketing";

const BELIEFS = [
  {
    title: "The agreement is not only in the paperwork",
    body: "Finance software has always treated the purchase order as the agreement. Anyone who has sat on a supplier call knows it is not. Half of what gets agreed is said out loud and written down nowhere.",
  },
  {
    title: "A tool that accuses should have to prove it",
    body: "Telling a company their supplier overbilled them is a serious claim. Every verdict here carries the lines and the quotes that produced it, so the claim can be checked by anyone — including the supplier.",
  },
  {
    title: "The machine finds. The person decides.",
    body: "Automating the judgement would be easy and wrong. Finding a discrepancy across thousands of invoices is work no person should do by hand; deciding what to do about one is work no system should take away.",
  },
  {
    title: "A record you can edit is not a record",
    body: "The audit trail refuses to be changed, by us as much as by you. That constraint cost us some convenience, and it is the reason the trail is worth keeping at all.",
  },
];

export default function AboutPage() {
  return (
    <div className="pb-16">
      <MarketingNav />

      <PageHero
        eyebrow="About"
        title="Built around one overlooked fact."
        lede="A supplier's promise and a supplier's invoice are two different documents, and almost nobody checks them against each other."
      />

      <Section title="Why this exists">
        <div className="max-w-[680px] grid gap-4 text-[15px] leading-relaxed">
          <p className="m-0">
            A delivery slips. On the call, the supplier offers 10% off the next
            order, or a $150 credit to make up for it. Everyone agrees, the
            call ends, and the concession is never written into the purchase
            order — because purchase orders are written before the problem
            happens, not after.
          </p>
          <p className="m-0">
            Four weeks later the invoice arrives at full price. The person
            approving it was not on the call. There is no document to check it
            against. It gets paid.
          </p>
          <p className="m-0">
            That is not fraud and it usually is not even deliberate. It is a
            gap between two systems that never speak: the one holding your
            orders, and the one holding your conversations. PromiseSync exists
            to close it.
          </p>
        </div>
      </Section>

      <Section title="What we believe">
        <div className="grid gap-4 sm:grid-cols-2 max-w-[900px]">
          {BELIEFS.map((belief) => (
            <div key={belief.title} className="card">
              <h3 className="text-[15px] m-0">{belief.title}</h3>
              <p className="m-0 mt-2 text-[14px] text-mute leading-relaxed">
                {belief.body}
              </p>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Where we are">
        <div className="card max-w-[700px]">
          <p className="m-0 text-[15px] leading-relaxed">
            PromiseSync is early and invite-only. The checking engine, the
            audit trail and the review queue are built and working. The
            connectors to QuickBooks, NetSuite, Zoom, Teams and Meet are
            written and are being taken through each provider&apos;s approval
            process — until then, everything runs on files you upload.
          </p>
          <p className="m-0 mt-3 text-[15px] leading-relaxed">
            We are looking for a small number of finance teams who handle
            enough supplier invoices to feel this problem, and who would rather
            shape the thing than wait for it.
          </p>
        </div>
      </Section>

      <ClosingCta />
      <MarketingFooter />
    </div>
  );
}
