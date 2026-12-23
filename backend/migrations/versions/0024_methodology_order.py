"""The order an administrator set for the agents to work through a methodology.

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.db.ensure import drop_table_if_exists, ensure_table

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ensure_table(
        "methodology_order",
        sa.Column("methodology_id", sa.String(32), nullable=False),
        sa.Column("sequence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["methodology_id"],
            ["methodology.id"],
            name=op.f("fk_methodology_order_methodology_id_methodology"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("methodology_id", name=op.f("pk_methodology_order")),
    )


def downgrade() -> None:
    drop_table_if_exists("methodology_order")
