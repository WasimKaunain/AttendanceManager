"""add_sync_idempotency_columns

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-12 17:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable unique device_attendance_id columns for checkout, face_logs, and geofence_logs."""
    op.add_column(
        "attendance_records",
        sa.Column("check_out_device_attendance_id", sa.String(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_attendance_records_check_out_device_attendance_id",
        "attendance_records",
        ["check_out_device_attendance_id"],
    )

    op.add_column(
        "face_logs",
        sa.Column("device_attendance_id", sa.String(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_face_logs_device_attendance_id",
        "face_logs",
        ["device_attendance_id"],
    )

    op.add_column(
        "geofence_logs",
        sa.Column("device_attendance_id", sa.String(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_geofence_logs_device_attendance_id",
        "geofence_logs",
        ["device_attendance_id"],
    )


def downgrade() -> None:
    """Remove sync idempotency columns."""
    op.drop_constraint("uq_geofence_logs_device_attendance_id", "geofence_logs", type_="unique")
    op.drop_column("geofence_logs", "device_attendance_id")

    op.drop_constraint("uq_face_logs_device_attendance_id", "face_logs", type_="unique")
    op.drop_column("face_logs", "device_attendance_id")

    op.drop_constraint(
        "uq_attendance_records_check_out_device_attendance_id",
        "attendance_records",
        type_="unique",
    )
    op.drop_column("attendance_records", "check_out_device_attendance_id")
