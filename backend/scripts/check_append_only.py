"""Prove the audit trail cannot be rewritten, against the real database.

The app says "nothing here is edited or removed". This tries to do exactly that
— change a row, delete a row, empty the table — and reports whether the
database refused. Nothing is changed when the guards are working, which is the
point; if any attempt succeeds the script says so loudly.

    python scripts/check_append_only.py
"""

import pathlib
import sys

# Run from anywhere: the backend folder holds the app package
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.core.database import get_engine  # noqa: E402

ATTEMPTS = [
    ("UPDATE a row", "update audit_events set actor = 'Someone Else' where id = {id}"),
    ("DELETE a row", "delete from audit_events where id = {id}"),
    ("TRUNCATE the table", "truncate audit_events"),
    ("TRUNCATE ... CASCADE", "truncate audit_events cascade"),
]


def main() -> int:
    engine = get_engine()

    with engine.connect() as connection:
        before = connection.execute(text("select count(*) from audit_events")).scalar()
        newest = connection.execute(
            text("select id from audit_events order by id desc limit 1")
        ).scalar()

    if not newest:
        print("The audit trail is empty — upload something first.")
        return 1

    print(f"audit rows before: {before}\n")
    broken = []

    for label, template in ATTEMPTS:
        statement = template.format(id=newest)
        try:
            with engine.begin() as write:
                write.execute(text(statement))
        except Exception as error:  # noqa: BLE001 — any refusal is a pass
            reason = str(error.__cause__ or error).splitlines()[0]
            print(f"  REFUSED   {label}")
            print(f"            {reason[:100]}")
        else:
            print(f"  SUCCEEDED {label}  <-- THE TRAIL IS NOT PROTECTED")
            broken.append(label)

    with engine.connect() as connection:
        after = connection.execute(text("select count(*) from audit_events")).scalar()

    print(f"\naudit rows after: {after}")

    if broken or after != before:
        print("\nFAILED — the audit trail can be altered: " + ", ".join(broken))
        return 1

    print("\nAll attempts refused by the database, and nothing changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
