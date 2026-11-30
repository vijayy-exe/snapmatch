"""v2 foundations: organiser, public_id, branding, settings

Implements the data model changes in docs/11-product-v2.md "Data model changes":
drops the photographer signup model for one local organiser profile, renames
events.code to events.public_id, adds status/branding/delivery fields to events,
makes guests.email nullable (drops the per-event unique email rule), adds
last_seen_at/email_opt_in to guests, seq/source/sha1 to photos, seq to matches, and
a new settings key-value table.

Revision ID: 66568b001753
Revises: 87d9d1243168
Create Date: 2026-11-30 20:26:05.570426

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '66568b001753'
down_revision: Union[str, Sequence[str], None] = '87d9d1243168'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # One organiser profile, named after the first photographer account if one exists
    # (an old database may have several; the rest are dropped along with the table --
    # there is no concept of multiple accounts in v2).
    op.create_table(
        "organiser",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    first_photographer = bind.execute(sa.text(
        "SELECT name, password_hash, created_at FROM photographers ORDER BY id LIMIT 1"
    )).first()
    if first_photographer:
        bind.execute(
            sa.text("INSERT INTO organiser (id, name, password_hash, created_at) "
                   "VALUES (1, :name, :password_hash, :created_at)"),
            {"name": first_photographer.name, "password_hash": first_photographer.password_hash,
             "created_at": first_photographer.created_at},
        )

    with op.batch_alter_table("events", recreate="always") as batch_op:
        batch_op.alter_column("code", new_column_name="public_id", existing_type=sa.String(40))
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="draft"))
        batch_op.add_column(sa.Column("subtitle", sa.String(300), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("accent_color", sa.String(20), nullable=False, server_default="#7A4E2D"))
        batch_op.add_column(sa.Column("cover_photo", sa.String(300), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("logo", sa.String(300), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("welcome_line", sa.Text(), nullable=False,
                                      server_default="Take a selfie to see every photo you are in."))
        batch_op.add_column(sa.Column("tamil_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("show_branding_footer", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column("delivery_email", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("guest_zip_size", sa.String(20), nullable=False, server_default="web"))
        batch_op.add_column(sa.Column("guest_view_until", sa.String(20), nullable=False, server_default=""))
        batch_op.drop_column("owner_id")

    op.drop_table("photographers")

    with op.batch_alter_table("guests", recreate="always") as batch_op:
        batch_op.alter_column("email", existing_type=sa.String(255), nullable=True)
        batch_op.add_column(sa.Column("email_opt_in", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("last_seen_at", sa.DateTime(), nullable=True))
        batch_op.drop_constraint("uq_guests_event_id_email", type_="unique")

    with op.batch_alter_table("photos") as batch_op:
        batch_op.add_column(sa.Column("sha1", sa.String(40), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("source", sa.String(20), nullable=False, server_default="photographer"))
        batch_op.add_column(sa.Column("seq", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_photos_sha1", "photos", ["sha1"])
    op.create_index("ix_photos_seq", "photos", ["seq"])

    with op.batch_alter_table("matches") as batch_op:
        batch_op.add_column(sa.Column("seq", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_matches_seq", "matches", ["seq"])

    op.create_table(
        "settings",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("settings")

    with op.batch_alter_table("matches") as batch_op:
        batch_op.drop_index("ix_matches_seq")
        batch_op.drop_column("seq")

    with op.batch_alter_table("photos") as batch_op:
        batch_op.drop_index("ix_photos_seq")
        batch_op.drop_index("ix_photos_sha1")
        batch_op.drop_column("seq")
        batch_op.drop_column("source")
        batch_op.drop_column("sha1")

    with op.batch_alter_table("guests", recreate="always") as batch_op:
        batch_op.create_unique_constraint("uq_guests_event_id_email", ["event_id", "email"])
        batch_op.drop_column("last_seen_at")
        batch_op.drop_column("email_opt_in")
        batch_op.alter_column("email", existing_type=sa.String(255), nullable=False)

    op.create_table(
        "photographers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    bind = op.get_bind()
    organiser = bind.execute(sa.text("SELECT name, password_hash, created_at FROM organiser WHERE id = 1")).first()
    if organiser and organiser.password_hash:
        bind.execute(
            sa.text("INSERT INTO photographers (id, email, name, password_hash, created_at) "
                   "VALUES (1, 'organiser@local', :name, :password_hash, :created_at)"),
            {"name": organiser.name, "password_hash": organiser.password_hash, "created_at": organiser.created_at},
        )

    with op.batch_alter_table("events", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.Integer(), sa.ForeignKey("photographers.id"),
                                      nullable=False, server_default="1"))
        batch_op.drop_column("guest_view_until")
        batch_op.drop_column("guest_zip_size")
        batch_op.drop_column("delivery_email")
        batch_op.drop_column("show_branding_footer")
        batch_op.drop_column("tamil_enabled")
        batch_op.drop_column("welcome_line")
        batch_op.drop_column("logo")
        batch_op.drop_column("cover_photo")
        batch_op.drop_column("accent_color")
        batch_op.drop_column("subtitle")
        batch_op.drop_column("status")
        batch_op.alter_column("public_id", new_column_name="code", existing_type=sa.String(40))

    op.drop_table("organiser")
