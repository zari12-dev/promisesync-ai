"""Making the audit trail append-only in the database itself.

Until now "rows are only ever added" was a comment. Nothing stopped an UPDATE
or a DELETE — not a bug in the code, but in an audit product the claim is the
product, and a claim the database does not enforce is only a promise.

These triggers refuse both. Application code never updates or deletes an audit
row, so nothing legitimate is affected; what changes is that nothing illegitimate
can either, including a mistaken script or a direct connection to the database.

TRUNCATE is refused too, and separately, because a row-level trigger never sees
it — it empties the table without deleting a single row as far as the trigger is
concerned. That is not a theoretical hole: `TRUNCATE some_other_table CASCADE`
reaches every table pointing at it, so the trail could be emptied by someone who
never mentioned it. Postgres only allows a statement-level trigger for this.

None of this stops someone who can DROP the triggers; a database superuser can
always undo a database rule. It stops the accident and the casual edit, which is
what actually happens.

The statements live here, in one place, so the migration (Postgres) and the test
fixtures (SQLite) enforce exactly the same rule and cannot drift apart.
"""

TABLE = "audit_events"
MESSAGE = "audit_events is append-only: rows may be added but never changed or removed"

_POSTGRES_FUNCTION = f"""
CREATE OR REPLACE FUNCTION {TABLE}_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '{MESSAGE} (attempted %)', TG_OP;
END;
$$ LANGUAGE plpgsql
"""


def create_statements(dialect: str) -> list[str]:
    """The DDL that makes the audit table append-only on this database."""
    if dialect == "postgresql":
        return [
            _POSTGRES_FUNCTION,
            f"CREATE TRIGGER {TABLE}_no_update BEFORE UPDATE ON {TABLE} "
            f"FOR EACH ROW EXECUTE FUNCTION {TABLE}_append_only()",
            f"CREATE TRIGGER {TABLE}_no_delete BEFORE DELETE ON {TABLE} "
            f"FOR EACH ROW EXECUTE FUNCTION {TABLE}_append_only()",
            # Statement-level: TRUNCATE deletes no rows as far as a row-level
            # trigger is concerned, so only this catches it
            f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {TABLE}_append_only()",
        ]

    if dialect == "sqlite":
        # SQLite has no TRUNCATE; "DELETE FROM table" is the equivalent and the
        # delete trigger below already refuses it.
        return [
            f"CREATE TRIGGER {TABLE}_no_update BEFORE UPDATE ON {TABLE} "
            f"BEGIN SELECT RAISE(ABORT, '{MESSAGE}'); END",
            f"CREATE TRIGGER {TABLE}_no_delete BEFORE DELETE ON {TABLE} "
            f"BEGIN SELECT RAISE(ABORT, '{MESSAGE}'); END",
        ]

    return []


def drop_statements(dialect: str) -> list[str]:
    """Undo, for a migration rollback."""
    statements = [
        f"DROP TRIGGER IF EXISTS {TABLE}_no_update ON {TABLE}"
        if dialect == "postgresql"
        else f"DROP TRIGGER IF EXISTS {TABLE}_no_update",
        f"DROP TRIGGER IF EXISTS {TABLE}_no_delete ON {TABLE}"
        if dialect == "postgresql"
        else f"DROP TRIGGER IF EXISTS {TABLE}_no_delete",
    ]
    if dialect == "postgresql":
        statements.insert(
            2, f"DROP TRIGGER IF EXISTS {TABLE}_no_truncate ON {TABLE}"
        )
        statements.append(f"DROP FUNCTION IF EXISTS {TABLE}_append_only()")
    return statements
