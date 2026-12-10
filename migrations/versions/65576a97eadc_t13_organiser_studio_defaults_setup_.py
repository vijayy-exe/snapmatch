"""T13 first run wizard: organiser studio defaults, setup_complete

docs/13 O1 "First run": step 2 collects an optional logo and accent as
"studio defaults" for new events; the wizard itself needs to know, on every
admin app request, whether this install has already finished it or still
needs to resume partway through.

- `organiser.default_accent_color` -- the accent a newly created event
  starts with, before the organiser customises that event's own branding.
  The logo studio default has no column: it is a plain file on disk
  (`app/storage.py` `organiser_logo_path()`), the same convention as per-event
  branding images.
- `organiser.setup_complete` -- false only for a brand-new organiser created
  by the wizard, until it reaches the end. Defaults true for every row that
  already exists (this laptop's live wedding install included): it already
  went through the old single-page setup, so it must never be sent back
  through a wizard it never asked for.

Revision ID: 65576a97eadc
Revises: a1c4f7e92b10
Create Date: 2026-12-10 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '65576a97eadc'
down_revision: Union[str, Sequence[str], None] = 'a1c4f7e92b10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("organiser", sa.Column("default_accent_color", sa.String(20),
                                         nullable=False, server_default="#7A4E2D"))
    op.add_column("organiser", sa.Column("setup_complete", sa.Boolean(),
                                         nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("organiser", "setup_complete")
    op.drop_column("organiser", "default_accent_color")
