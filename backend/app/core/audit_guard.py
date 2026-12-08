"""Making the audit trail append-only in the database itself.

Until now "rows are only ever added" was a comment. Nothing stopped an UPDATE
or a DELETE — not a bug in the code, but in an audit product the claim is the
product, and a claim the database does not enforce is only a promise.

These triggers refuse both. Application code never updates or deletes an audit
row, so nothing legitimate is affected; what changes is that nothing illegitimate
can either, including a mistaken script or a direct connection to the database.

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
        ]

    if dialect == "sqlite":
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
        statements.append(f"DROP FUNCTION IF EXISTS {TABLE}_append_only()")
    return statements
