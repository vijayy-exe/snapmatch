"""Tables for the always-on edge (docs/20-edge.md): held events, job ledger, outbox,
uploads and per-guest sync state. New tables only, so the code from before still opens a
database upgraded by this revision.

Revision ID: f3a9c2d81e07
Revises: e2b7a90c41d3
Create Date: 2026-12-24 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f3a9c2d81e07'
down_revision: Union[str, Sequence[str], None] = 'e2b7a90c41d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _exists("edge_events"):
        op.create_table("edge_events",
                        sa.Column("event_id", sa.Integer(), primary_key=True),
                        sa.Column("owner_code", sa.String(64), nullable=False),
                        sa.Column("held", sa.Boolean(), nullable=False, server_default=sa.false()),
                        sa.Column("last_error", sa.String(200), nullable=False, server_default=""),
                        sa.Column("info_hash", sa.String(64), nullable=False, server_default=""),
                        sa.Column("claimed_at", sa.DateTime(), nullable=True))
    if not _exists("edge_jobs"):
        op.create_table("edge_jobs",
                        sa.Column("job_id", sa.String(64), primary_key=True),
                        sa.Column("event_id", sa.Integer(), nullable=False, index=True),
                        sa.Column("guest_id", sa.Integer(), nullable=True),
                        sa.Column("state", sa.String(20), nullable=False),
                        sa.Column("created_at", sa.DateTime(), nullable=False))
    if not _exists("edge_outbox"):
        op.create_table("edge_outbox",
                        sa.Column("id", sa.Integer(), primary_key=True),
                        sa.Column("event_id", sa.Integer(), nullable=False, index=True),
                        sa.Column("kind", sa.String(20), nullable=False),
                        sa.Column("payload", sa.Text(), nullable=False),
                        sa.Column("created_at", sa.DateTime(), nullable=False),
                        sa.Column("sent_at", sa.DateTime(), nullable=True, index=True),
                        sa.Column("tries", sa.Integer(), nullable=False, server_default="0"),
                        sa.Column("last_error", sa.String(200), nullable=False, server_default=""))
    if not _exists("edge_uploads"):
        op.create_table("edge_uploads",
                        sa.Column("photo_id", sa.Integer(), primary_key=True),
                        sa.Column("variant", sa.String(10), primary_key=True),
                        sa.Column("event_id", sa.Integer(), nullable=False, index=True),
                        sa.Column("sent_at", sa.DateTime(), nullable=False))
    if not _exists("edge_guest_sync"):
        op.create_table("edge_guest_sync",
                        sa.Column("guest_id", sa.Integer(), primary_key=True),
                        sa.Column("event_id", sa.Integer(), nullable=False, index=True),
                        sa.Column("list_hash", sa.String(64), nullable=False, server_default=""),
                        sa.Column("token_sent", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    for name in ("edge_guest_sync", "edge_uploads", "edge_outbox", "edge_jobs", "edge_events"):
        op.drop_table(name)
