"""What a fact is about (a login path, a session scheme...), so agents reuse it by kind.

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa

from app.db.ensure import drop_column_if_exists, ensure_column

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ensure_column(
        "mission_fact",
        sa.Column("kind", sa.String(12), nullable=False, server_default="other"),
    )


def downgrade() -> None:
    drop_column_if_exists("mission_fact", "kind")
