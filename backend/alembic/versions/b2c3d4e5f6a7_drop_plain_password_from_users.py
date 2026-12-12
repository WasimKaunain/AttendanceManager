"""drop_plain_password_from_users

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-10 01:12:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Normalize empty legacy values, verify backfill completeness, and drop plain_password."""
    connection = op.get_bind()
    connection.execute(
        text("UPDATE users SET plain_password = NULL WHERE plain_password = ''")
    )
    remaining = connection.execute(
        text(
            "SELECT COUNT(*) FROM users "
            "WHERE plain_password IS NOT NULL AND encrypted_password IS NULL"
        )
    ).scalar()
    if remaining and int(remaining) > 0:
        raise RuntimeError(
            f"Cannot drop plain_password: {remaining} row(s) have not been backfilled to encrypted_password."
        )
    op.drop_column("users", "plain_password")


def downgrade() -> None:
    """Re-add nullable plain_password column."""
    op.add_column("users", sa.Column("plain_password", sa.String(), nullable=True))
