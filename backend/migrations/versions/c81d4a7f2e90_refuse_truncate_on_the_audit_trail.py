"""refuse truncate on the audit trail

The append-only triggers caught UPDATE and DELETE, but a row-level trigger
never sees TRUNCATE — it empties the table without deleting a row as far as the
trigger is concerned. Worse, `TRUNCATE other_table CASCADE` reaches every table
with a foreign key to it, so the trail could have been emptied by someone who
never named it.

Postgres only allows a statement-level trigger for this, which is why it could
not simply be added to the existing pair.

Revision ID: c81d4a7f2e90
Revises: fdec6b66186b
"""

from alembic import op

revision = "c81d4a7f2e90"
down_revision = "fdec6b66186b"
branch_labels = None
depends_on = None

TABLE = "audit_events"


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return  # SQLite has no TRUNCATE; its DELETE trigger already refuses

    op.execute(
        f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {TABLE}_append_only()"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return

    op.execute(f"DROP TRIGGER IF EXISTS {TABLE}_no_truncate ON {TABLE}")
