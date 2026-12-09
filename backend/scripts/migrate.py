"""Run the database migrations against a deployment.

On a serverless host there is no moment when the application starts up, so
there is nowhere for `alembic upgrade head` to live. It has to be run
deliberately, from here, against the deployed database — before the code that
needs the new tables goes live.

    # against whatever DATABASE_URL is in backend/.env
    python scripts/migrate.py

    # against production, without putting the URL in a file
    python scripts/migrate.py --url "postgresql://..."

It prints what it is about to do and which database it is pointed at — with the
password masked — and asks before changing anything, because running the wrong
migration against the wrong database is a bad afternoon.
"""

import argparse
import pathlib
import re
import sys

BACKEND = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))


def masked(url: str) -> str:
    """The URL with the password replaced, safe to print or paste."""
    return re.sub(r"(?<=//)([^:/@]+):([^@]*)(?=@)", r"\1:****", url)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Database URL; defaults to DATABASE_URL")
    parser.add_argument(
        "--yes", action="store_true", help="Do not ask for confirmation"
    )
    args = parser.parse_args()

    if args.url:
        import os

        os.environ["DATABASE_URL"] = args.url

    from alembic import command
    from alembic.config import Config

    from app.core.config import settings

    url = settings.sqlalchemy_url
    print(f"database : {masked(url)}")

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.set_main_option("sqlalchemy.url", url)

    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine

    engine = create_engine(url)
    with engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()

    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(config).get_current_head()

    print(f"at       : {current or '(nothing applied yet)'}")
    print(f"target   : {head}")

    if current == head:
        print("\nAlready up to date. Nothing to do.")
        return 0

    if not args.yes:
        answer = input("\nApply the outstanding migrations? [y/N] ").strip().lower()
        if answer != "y":
            print("Nothing was changed.")
            return 1

    command.upgrade(config, "head")
    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
