"""Prove that email really sends, before trusting it with a customer.

Reads the same settings the app reads, sends one real message, and says
plainly what happened. Run it after switching EMAIL_BACKEND off console:

    .venv\\Scripts\\python.exe scripts\\check_email.py you@yourdomain.com

A password reset link nobody receives is the same as no password reset at
all, and the failure is silent — the endpoint answers 202 either way, by
design. This is the way to find out.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings  # noqa: E402
from app.core.logging import configure as configure_logging  # noqa: E402
from app.services.email import EmailError, Message, send  # noqa: E402


def masked(value: str | None) -> str:
    if not value:
        return "(not set)"
    return value[:6] + "..." + value[-2:] if len(value) > 10 else "(set)"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("to", help="where to send the test message")
    args = parser.parse_args()

    configure_logging()
    backend = (settings.email_backend or "console").strip().lower()

    print(f"backend  : {backend}")
    print(f"from     : {settings.email_from or '(not set)'}")
    if backend == "resend":
        print(f"api key  : {masked(settings.resend_api_key)}")
    elif backend == "smtp":
        print(f"host     : {settings.smtp_host or '(not set)'}:{settings.smtp_port}")
        print(f"username : {settings.smtp_username or '(not set)'}")
    print(f"to       : {args.to}")
    print()

    if backend == "console":
        print("EMAIL_BACKEND is console, so nothing will leave this machine.")
        print("The message will be printed below instead. To send for real,")
        print("set EMAIL_BACKEND=resend (or smtp) and run this again.")
        print()

    if not settings.email_from and backend != "console":
        print("EMAIL_FROM is not set. Most providers refuse a message without it.")
        return 1

    try:
        used = send(
            Message(
                to=args.to,
                subject="PromiseSync email check",
                body=(
                    "This is a test from PromiseSync.\n\n"
                    "If you are reading it in a mailbox, sending works and "
                    "password resets, email verification and access approvals "
                    "will reach people.\n"
                ),
            )
        )
    except EmailError as error:
        print(f"FAILED: {error}")
        print()
        if backend == "resend":
            print("Most often this is one of:")
            print("  - the API key is wrong, or was revoked")
            print("  - EMAIL_FROM uses a domain not verified with Resend")
            print("  - the domain is verified but its DNS records are not live yet")
        elif backend == "smtp":
            print("Most often this is one of:")
            print("  - the host or port is wrong")
            print("  - the password is your account password, not an app password")
            print("  - the host blocks outbound SMTP (most free tiers do)")
        return 1

    if used == "console":
        print("Printed above. Nothing was sent.")
        return 0

    print(f"Handed to {used}. Check the mailbox.")
    print()
    print("If it never arrives, look in the provider's own dashboard — a message")
    print("they accepted and then bounced will not show up as an error here.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
