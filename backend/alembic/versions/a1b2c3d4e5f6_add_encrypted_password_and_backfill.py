"""add_encrypted_password_and_backfill

Revision ID: a1b2c3d4e5f6
Revises: 2867a9506cf8
Create Date: 2026-12-10 01:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from app.core.password_encryption import backfill_site_incharge_passwords


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "2867a9506cf8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add encrypted_password column and backfill existing non-null plain_password rows."""
    op.add_column("users", sa.Column("encrypted_password", sa.String(), nullable=True))
    connection = op.get_bind()
    backfill_site_incharge_passwords(connection)


def downgrade() -> None:
    """Remove encrypted_password column."""
    op.drop_column("users", "encrypted_password")
