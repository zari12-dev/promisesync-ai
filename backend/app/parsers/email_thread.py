"""Reads an email thread (.eml) into the same shape as a call transcript.

The README has always said deals come from "emails and meetings", and
`SourceType` has had `email` in it since the schemas were written, but only
Teams and Zoom transcripts could be read. This closes that.

The trick is to produce a `Transcript`, so `app/extraction/deals.py` finds
credits, shortfalls and discounts in an email exactly as it does in a call —
one extractor, one set of rules, however the words arrived.

**Which side is which.** A transcript names the buyer and the supplier in its
NOTE line; an email thread does not. The sender's domain decides instead:
anyone writing from the reviewing organisation's own domain is the buyer, and
everyone else is the supplier. That is why `parse_email_thread` takes the
organisation's domain — without it there is no way to tell who promised what.
"""

import re
from datetime import datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime

from app.parsers.transcript import Transcript, TranscriptLine
from app.schemas.common import SourceType

PO_NUMBER = re.compile(r"(?<![A-Za-z0-9])PO-\d+")

# Lines that are quoted history or a signature rather than something newly said
QUOTED = re.compile(r"^\s*(>|On .+ wrote:|-{2,}\s*Original Message)", re.IGNORECASE)
SIGNATURE = re.compile(r"^\s*(--\s*$|Sent from my )", re.IGNORECASE)


def domain_of(address: str) -> str:
    _, _, domain = (address or "").partition("@")
    return domain.strip().lower()


def body_text(message: EmailMessage) -> str:
    """The plain-text body, preferring text/plain over HTML."""
    if message.is_multipart():
        part = message.get_body(preferencelist=("plain",))
        if part is None:
            return ""
        payload = part.get_content()
    else:
        try:
            payload = message.get_content()
        except (LookupError, ValueError):
            payload = message.get_payload(decode=True) or b""
            if isinstance(payload, bytes):
                payload = payload.decode("utf-8", errors="replace")
    return payload if isinstance(payload, str) else ""


def new_lines_only(text: str) -> list[str]:
    """Drop quoted history and signatures.

    Without this the same promise is found again in every reply that quotes it.
    """
    kept: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or QUOTED.match(line):
            continue
        if SIGNATURE.match(line):
            break
        kept.append(line)
    return kept


def parse_email_thread(
    content: bytes, source_file: str, org_domain: str = ""
) -> Transcript:
    """One .eml file as a Transcript, so the deal extractor can read it."""
    result = Transcript(source_file=source_file)

    try:
        message = message_from_bytes(content, policy=policy.default)
    except Exception:
        result.errors.append("This file is not a readable email")
        return result

    sender = next(
        (addr for _, addr in getaddresses([message.get("From", "")]) if addr), ""
    )
    if not sender:
        result.errors.append("The email has no From address")
        return result

    recipients = [
        addr
        for _, addr in getaddresses(
            [message.get("To", ""), message.get("Cc", "")]
        )
        if addr
    ]

    result.source = SourceType.EMAIL
    try:
        result.meeting_at = parsedate_to_datetime(message.get("Date", "")).replace(
            tzinfo=None
        )
    except (TypeError, ValueError):
        result.meeting_at = datetime.now()

    buyer_domain = (org_domain or "").strip().lower().lstrip("@")
    sender_domain = domain_of(sender)

    # The supplier is whoever is not us. With no domain to compare against, the
    # sender is assumed to be the supplier: an inbound promise is the usual case.
    sender_is_buyer = bool(buyer_domain) and sender_domain == buyer_domain

    result.buyer = sender if sender_is_buyer else (recipients[0] if recipients else "us")
    result.supplier = recipients[0] if sender_is_buyer else sender

    speaker = message.get("From", sender)
    text = body_text(message)

    for index, line in enumerate(new_lines_only(text)):
        result.lines.append(
            TranscriptLine(
                start=f"{index:08d}",
                speaker=str(speaker),
                side="buyer" if sender_is_buyer else "supplier",
                text=line,
            )
        )

    if not result.lines:
        result.errors.append("The email has no readable text")
        return result

    subject = message.get("Subject", "")
    found = PO_NUMBER.search(subject) or PO_NUMBER.search(text) or PO_NUMBER.search(source_file)
    result.po_number = found.group(0) if found else None
    return result
