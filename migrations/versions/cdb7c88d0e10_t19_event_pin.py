"""T19 event PIN

docs/17 "Open risk: someone uses another person's photo" -- phase 2
mitigation: "event PIN printed only on table cards, so only people at the
venue can join." Opt-in per event (default off, same style as
tamil_enabled/delivery_email) -- the PIN itself is a plain 4-digit code, not
a secret worth hashing: it is printed in the open on table cards, and its
only job is to keep a QR photo someone saw on social media from being usable
away from the venue.

Revision ID: cdb7c88d0e10
Revises: 65576a97eadc
Create Date: 2026-12-10 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'cdb7c88d0e10'
down_revision: Union[str, Sequence[str], None] = '65576a97eadc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("events", sa.Column("pin_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("events", sa.Column("guest_pin", sa.String(10), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("events", "guest_pin")
    op.drop_column("events", "pin_enabled")
