"""Guest uploads with approval (docs/09, docs/13 G9 and O7)

Every column has a server default, so a database upgraded by this revision still opens
with the code from before it.

Revision ID: e2b7a90c41d3
Revises: cdb7c88d0e10
Create Date: 2026-12-23 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e2b7a90c41d3'
down_revision: Union[str, Sequence[str], None] = 'cdb7c88d0e10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("events", sa.Column("guest_uploads", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("photos", sa.Column("approval", sa.String(20), nullable=False, server_default="approved"))
    op.add_column("photos", sa.Column("uploader_guest_id", sa.Integer(), nullable=True))
    op.create_index("ix_photos_approval", "photos", ["approval"])
    op.create_index("ix_photos_uploader_guest_id", "photos", ["uploader_guest_id"])


def downgrade() -> None:
    op.drop_index("ix_photos_uploader_guest_id", "photos")
    op.drop_index("ix_photos_approval", "photos")
    op.drop_column("photos", "uploader_guest_id")
    op.drop_column("photos", "approval")
    op.drop_column("events", "guest_uploads")
