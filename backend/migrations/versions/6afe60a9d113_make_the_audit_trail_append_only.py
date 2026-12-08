"""make the audit trail append only

Revision ID: 6afe60a9d113
Revises: a3ea361e3b6a
Create Date: 2026-12-03 03:12:21.030919

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.core import audit_guard


# revision identifiers, used by Alembic.
revision: str = '6afe60a9d113'
down_revision: Union[str, Sequence[str], None] = 'a3ea361e3b6a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Refuse UPDATE and DELETE on the audit trail.

    The application never does either; this stops anything else from doing it,
    including a direct connection to the database.
    """
    dialect = op.get_bind().dialect.name
    for statement in audit_guard.create_statements(dialect):
        op.execute(statement)


def downgrade() -> None:
    """Allow the audit trail to be changed again."""
    dialect = op.get_bind().dialect.name
    for statement in audit_guard.drop_statements(dialect):
        op.execute(statement)
