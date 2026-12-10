"use client";

import Link from "next/link";
import {
  Availability,
  ClosingCta,
  MarketingFooter,
  MarketingNav,
  PageHero,
  Section,
} from "@/components/Marketing";

type Row = {
  name: string;
  kind: string;
  state: "live" | "building";
  body: string;
  note?: string;
};

// What each connector is for, in the order a finance team meets them.
const INVOICES: Row[] = [
  {
    name: "QuickBooks Online",
    kind: "Purchase orders and invoices",
    state: "building",
    body: "Reads purchase orders and bills so the figures being checked are the ones already in your books.",
  },
  {
    name: "Oracle NetSuite",
    kind: "Purchase orders and invoices",
    state: "building",
    body: "Connects with an integration record created inside your own NetSuite account, so your data never passes through a shared app.",
    note: "Needs no approval from us or from Oracle — you create the credentials.",
  },
];

const CALLS: Row[] = [
  {
    name: "Zoom",
    kind: "Call transcripts",
    state: "building",
    body: "Pulls transcripts of supplier calls so a credit agreed out loud is not lost.",
  },
  {
    name: "Microsoft Teams",
    kind: "Call transcripts",
    state: "building",
    body: "Authorised once by your Microsoft administrator, because reading a meeting transcript is not a permission an individual can grant.",
  },
  {
    name: "Google Meet",
    kind: "Call transcripts",
    state: "building",
    body: "Reads transcripts from Meet recordings held in your Workspace.",
  },
];

const FORMATS = [
  "Invoice PDFs",
  "Purchase order CSV exports",
  "Zoom, Teams and Meet transcripts (.vtt)",
  "Plain-text and email threads",
];

function ConnectorCard({ row }: { row: Row }) {
  return (
    <div className="card">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[16px] m-0">{row.name}</h3>
          <p className="text-[12px] text-mute m-0 mt-0.5 uppercase tracking-[0.05em]">
            {row.kind}
          </p>
        </div>
        <Availability state={row.state} />
      </div>
      <p className="m-0 mt-3 text-[14px] text-mute leading-relaxed">
        {row.body}
      </p>
      {row.note ? (
        <p className="m-0 mt-2 text-[13px] text-teal leading-relaxed">
          {row.note}
        </p>
      ) : null}
    </div>
  );
}

export default function IntegrationsPage() {
  return (
    <div className="pb-16">
      <MarketingNav />

      <PageHero
        eyebrow="Integrations"
        title="Your ledger stays where it is."
        lede="PromiseSync reads from the systems you already run — the ones holding your orders, and the ones holding the calls where the deals were made. It writes nothing back."
      />

      <div className="card bg-tealbg border-0">
        <p className="m-0 text-[15px] leading-relaxed">
          <strong>Nothing is connected by default.</strong> Each connection is
          made by someone in your team, can be revoked at any time, and reads
          only what a check needs. No connector can post, pay or change
          anything in your accounting system.
        </p>
      </div>

      <Section
        title="Where the figures come from"
        lede="The invoice and the purchase order it should match."
      >
        <div className="grid gap-4 sm:grid-cols-2 max-w-[860px]">
          {INVOICES.map((row) => (
            <ConnectorCard key={row.name} row={row} />
          ))}
        </div>
      </Section>

      <Section
        title="Where the promises come from"
        lede="The part no purchase order records: what your supplier actually agreed to."
      >
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 max-w-[1000px]">
          {CALLS.map((row) => (
            <ConnectorCard key={row.name} row={row} />
          ))}
        </div>
      </Section>

      <Section
        title="Or no connector at all"
        lede="Every check runs the same way on files you upload by hand. You do not need a single integration to start."
      >
        <div className="card max-w-[560px]">
          <ul className="list-none p-0 m-0 grid gap-2">
            {FORMATS.map((format) => (
              <li key={format} className="text-[14px] flex gap-2">
                <span className="text-teal">•</span>
                {format}
              </li>
            ))}
          </ul>
          <Link
            href="/request-access"
            className="btn btn-sm mt-4 no-underline"
          >
            Start this way
          </Link>
        </div>
      </Section>

      <Section title="Don't see yours?">
        <p className="text-[15px] text-mute m-0 max-w-[600px]">
          Tell us which system holds your purchase orders when you request
          access. The connectors above share one internal interface, so another
          one is a known quantity rather than a research project.
        </p>
      </Section>

      <ClosingCta />
      <MarketingFooter />
    </div>
  );
}
