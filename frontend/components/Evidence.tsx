"use client";

import { absMoney, moment, money, plainNumber } from "@/lib/format";
import { DEAL_TYPE, SOURCE, pillClass } from "@/lib/status";
import { Confidence, Quote, Tag } from "@/components/Bits";
import type { BreakdownStep, Deal } from "@/lib/types";

/** What this deal takes off the order, in words. */
function dealValue(deal: Deal): string {
  if (deal.deal_type === "credit") return absMoney(deal.amount);
  if (deal.deal_type === "percent_discount") return `${plainNumber(deal.percent)}%`;
  return `${deal.delivered_quantity} delivered`;
}

export function DealCard({ deal }: { deal: Deal }) {
  return (
    <li className={`card mb-3 ${deal.applicable ? "" : "bg-surface"}`}>
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <Tag tone={deal.applicable ? "green" : "mute"}>
          {deal.applicable ? "Counted" : "Not counted"}
        </Tag>
        <span className="font-semibold">{DEAL_TYPE[deal.deal_type]}</span>
        <span className="nums text-mute">{dealValue(deal)}</span>
        <span className="ml-auto text-[13px] text-mute">{SOURCE[deal.source]}</span>
      </div>

      <div className="mt-3">
        <Quote by={`${deal.supplier_speaker}, ${moment(deal.meeting_at)}`}>{deal.quote}</Quote>
      </div>

      {deal.buyer_quote ? (
        <div className="mt-2.5">
          <p className="text-[13px] text-mute m-0 mb-1">The buyer answered:</p>
          <Quote>{deal.buyer_quote}</Quote>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 mt-3 text-[13px]">
        <span className={deal.supplier_firm ? "text-green" : "text-amber"}>
          {deal.supplier_firm ? "✓ Firm offer" : "✗ Hedged, not firm"}
        </span>
        <span className={deal.buyer_accepted ? "text-green" : "text-amber"}>
          {deal.buyer_accepted ? "✓ Buyer accepted" : "✗ Buyer never accepted"}
        </span>
        <Confidence value={deal.confidence} />
        {deal.deduction && deal.applicable ? (
          <span className="nums text-ink font-medium ml-auto">
            −{absMoney(deal.deduction)} off the order
          </span>
        ) : null}
      </div>

      <p className="text-[13px] text-mute m-0 mt-2.5">{deal.reason}</p>
    </li>
  );
}

const ROW_STYLE: Record<BreakdownStep["kind"], string> = {
  base: "font-medium",
  deduction: "text-mute",
  expected: "border-t border-rule font-medium",
  billed: "",
  variance: "border-t-2 border-ink font-semibold",
  note: "",
};

/** The arithmetic behind the status, step by step. */
export function Breakdown({ steps }: { steps: BreakdownStep[] }) {
  return (
    <table className="ledger">
      <tbody>
        {steps.map((step, index) => (
          <tr key={`${step.kind}-${index}`} className="hover:bg-transparent">
            <td className={`!border-b-0 ${ROW_STYLE[step.kind]}`}>
              {step.label}
              {step.note && step.kind === "deduction" ? (
                <div className="mt-1">
                  <Quote>{step.note}</Quote>
                </div>
              ) : null}
              {step.note && step.kind !== "deduction" ? (
                <div className="text-[13px] text-mute mt-0.5 font-normal">{step.note}</div>
              ) : null}
            </td>
            <td
              className={`!border-b-0 nums text-right whitespace-nowrap align-top ${
                ROW_STYLE[step.kind]
              } ${
                step.kind === "variance"
                  ? Number(step.amount ?? 0) > 0
                    ? "text-red"
                    : Number(step.amount ?? 0) < 0
                      ? "text-amber"
                      : "text-green"
                  : ""
              }`}
            >
              {step.amount === null ? "" : money(step.amount)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function SourceTag({ source }: { source: Deal["source"] }) {
  return <span className={pillClass.mute}>{SOURCE[source]}</span>;
}
