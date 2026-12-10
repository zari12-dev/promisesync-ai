"""Ask a real model to read a real transcript, and show what survives.

    .venv\\Scripts\\python.exe scripts\\check_ai.py tests/fixtures/transcript_teams_PO-104.vtt

Prints what the rules found, what the model proposed, what was dropped and
why, and what the two together produce. Use it to see whether a model and a
prompt are worth paying for before pointing customers at them.

This spends money — one API call per run.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings  # noqa: E402
from app.core.logging import configure as configure_logging  # noqa: E402
from app.extraction import ai, find_deals  # noqa: E402
from app.extraction.deals import extract_deals  # noqa: E402
from app.parsers.transcript import parse_transcript  # noqa: E402
from app.rules.matching import MIN_CONFIDENCE, deal_is_applicable  # noqa: E402


def show(deal) -> str:
    value = (
        f"${deal.amount}" if deal.amount is not None
        else f"{deal.percent}%" if deal.percent is not None
        else f"{deal.delivered_quantity} units"
    )
    flags = []
    if not deal.supplier_firm:
        flags.append("hedged")
    if not deal.buyer_accepted:
        flags.append("not accepted")
    counts = "COUNTS" if deal_is_applicable(deal) else "needs review"
    return (
        f"    {deal.deal_type.value:<17} {value:<12} "
        f"confidence {deal.confidence:<5} {counts}"
        + (f"  [{', '.join(flags)}]" if flags else "")
        + f"\n      {deal.quote[:90]}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", help="a .vtt file to read")
    args = parser.parse_args()

    configure_logging()

    path = Path(args.transcript)
    if not path.exists():
        print(f"No such file: {path}")
        return 1

    content = path.read_bytes()
    raw_text = content.decode("utf-8", errors="replace")
    transcript = parse_transcript(content, path.name)

    print(f"file     : {path.name}")
    print(f"PO       : {transcript.po_number or '(none found)'}")
    print(f"lines    : {len(transcript.lines)}")
    print(f"backend  : {ai.backend_name()}")
    if ai.backend_name() == "gemini":
        print(f"model    : {settings.gemini_model}")
    elif ai.backend_name() == "anthropic":
        print(f"model    : {settings.anthropic_model}")
    print()

    if not transcript.ok:
        print("The transcript did not parse:")
        for error in transcript.errors:
            print(f"  - {error}")
        return 1

    by_rules = extract_deals(transcript, raw_text)
    print(f"--- the rules found {len(by_rules)} ---")
    for deal in by_rules:
        print(show(deal))
    if not by_rules:
        print("    (nothing)")
    print()

    if not ai.is_enabled():
        print("AI_BACKEND is none, so no model was asked.")
        print("Set AI_BACKEND=gemini (and GEMINI_API_KEY) to compare.")
        return 0

    try:
        proposed = ai.propose_deals(transcript, raw_text)
    except ai.AIError as error:
        print(f"FAILED: {error}")
        return 1

    known = {(d.quote, d.deal_type.value) for d in by_rules}
    new = [d for d in proposed if (d.quote, d.deal_type.value) not in known]

    print(f"--- the model kept {len(proposed)}, of which {len(new)} are new ---")
    for deal in new:
        print(show(deal))
    if not new:
        print("    (nothing the rules had not already found)")
    print()

    total = find_deals(transcript, raw_text)
    counting = [d for d in total if deal_is_applicable(d)]
    print(f"--- together: {len(total)} found, {len(counting)} count ---")
    print(
        f"A deal counts at confidence {MIN_CONFIDENCE} or above, firm and accepted. "
        f"Everything a model finds is capped at {settings.ai_confidence_ceiling}, "
        "so it reaches a person first."
    )
    print()
    print("Proposals the model made that were dropped do not appear above —")
    print("run with the log level shown and look for 'dropped a proposal'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
