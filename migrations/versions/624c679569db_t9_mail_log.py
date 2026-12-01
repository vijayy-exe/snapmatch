"""T9: mail_log table

docs/14 "Email as an optional extra": a record of every email actually sent,
used both for the daily send cap (count rows from the last 24h) and to avoid
re-sending the "gallery closes soon" reminder more than once per guest.

Revision ID: 624c679569db
Revises: 57cd67bc2f55
Create Date: 2026-12-02 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '624c679569db'
down_revision: Union[str, Sequence[str], None] = '57cd67bc2f55'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mail_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id"), nullable=False),
        sa.Column("guest_id", sa.Integer(), sa.ForeignKey("guests.id"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),  # confirm | new_photos | reminder | test
        sa.Column("to_email", sa.String(255), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_mail_log_event_id", "mail_log", ["event_id"])
    op.create_index("ix_mail_log_guest_id", "mail_log", ["guest_id"])
    op.create_index("ix_mail_log_sent_at", "mail_log", ["sent_at"])


def downgrade() -> None:
    op.drop_index("ix_mail_log_sent_at", table_name="mail_log")
    op.drop_index("ix_mail_log_guest_id", table_name="mail_log")
    op.drop_index("ix_mail_log_event_id", table_name="mail_log")
    op.drop_table("mail_log")
