"""T6: watch-folder path on events, hidden flag on photos

O5 "Watch a folder" (docs/13): a server-side folder the organiser points at once;
the worker re-scans it every 10s and imports new files. Empty string means off.

O5's bulk "hide" action hides a photo from every guest entirely (organiser side),
distinct from a guest's own per-match "Not me" (matches.hidden, already existed).

Revision ID: 57cd67bc2f55
Revises: 66568b001753
Create Date: 2026-12-01 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '57cd67bc2f55'
down_revision: Union[str, Sequence[str], None] = '66568b001753'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch_op:
        batch_op.add_column(sa.Column("watch_folder", sa.String(1000), nullable=False, server_default=""))
    with op.batch_alter_table("photos") as batch_op:
        batch_op.add_column(sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("photos") as batch_op:
        batch_op.drop_column("hidden")
    with op.batch_alter_table("events") as batch_op:
        batch_op.drop_column("watch_folder")
