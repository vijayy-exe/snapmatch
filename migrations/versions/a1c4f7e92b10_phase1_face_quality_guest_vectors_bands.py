"""Phase 1 upgrade part 1: face quality columns, guest_vectors, match bands

CHANGES_PHASE1_UPGRADE.md part 1. Three related changes:

- `faces` gains height_px/det_score/sharpness so matching can ignore faces too
  small, blurry or weakly detected to carry a reliable identity. Existing rows
  get 0 (= not measured); `python -m app.tools.rescan_faces` fills them in
  without re-detecting or duplicating faces.
- `guest_vectors` replaces the single `guests.embedding` as the source of truth
  for who a guest looks like: their selfie, plus faces they confirmed as
  themselves, plus faces they rejected. Each guest's current embedding is copied
  in here as their `selfie` row. `guests.embedding` is deliberately *left in
  place* -- dropping a column in SQLite means a full table rebuild, and keeping
  it costs nothing and keeps this migration reversible.
- `matches` gains band/confirmed, and `events` gains maybe_threshold, so a face
  that is close but not conclusive can be held as an "Is this you?" candidate
  instead of being either shown or thrown away.

Revision ID: a1c4f7e92b10
Revises: 624c679569db
Create Date: 2026-12-04 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c4f7e92b10'
down_revision: Union[str, Sequence[str], None] = '624c679569db'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("faces", sa.Column("height_px", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("faces", sa.Column("det_score", sa.Float(), nullable=False, server_default="0"))
    op.add_column("faces", sa.Column("sharpness", sa.Float(), nullable=False, server_default="0"))

    op.add_column("matches", sa.Column("band", sa.String(20), nullable=False, server_default="strong"))
    op.add_column("matches", sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_matches_band", "matches", ["band"])

    # Existing events keep their chosen match_threshold and get a maybe line just
    # above it. Computed per row rather than with one constant so an organiser who
    # already loosened or tightened strictness keeps that relationship.
    op.add_column("events", sa.Column("maybe_threshold", sa.Float(), nullable=False, server_default="0.60"))
    op.execute("UPDATE events SET maybe_threshold = match_threshold + 0.05")

    op.create_table(
        "guest_vectors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("guest_id", sa.Integer(), sa.ForeignKey("guests.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),  # selfie | confirmed | negative
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("source_face_id", sa.Integer(),
                  sa.ForeignKey("faces.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_guest_vectors_guest_id", "guest_vectors", ["guest_id"])
    op.create_index("ix_guest_vectors_kind", "guest_vectors", ["kind"])

    # Move every existing guest's selfie vector in, so matching has something to
    # work with immediately after this migration rather than after their next visit.
    op.execute(
        "INSERT INTO guest_vectors (guest_id, kind, vector, source_face_id, created_at) "
        "SELECT id, 'selfie', embedding, NULL, COALESCE(created_at, CURRENT_TIMESTAMP) "
        "FROM guests WHERE embedding IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_guest_vectors_kind", table_name="guest_vectors")
    op.drop_index("ix_guest_vectors_guest_id", table_name="guest_vectors")
    op.drop_table("guest_vectors")

    op.drop_column("events", "maybe_threshold")

    op.drop_index("ix_matches_band", table_name="matches")
    op.drop_column("matches", "confirmed")
    op.drop_column("matches", "band")

    op.drop_column("faces", "sharpness")
    op.drop_column("faces", "det_score")
    op.drop_column("faces", "height_px")
