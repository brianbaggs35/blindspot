"""Agent Studio: the versions of what an administrator set for an agent, at each level.

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.db.ensure import drop_table_if_exists, ensure_index, ensure_table

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

_NOW = sa.func.now()


def upgrade() -> None:
    ensure_table(
        "agent_config",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("level", sa.String(12), nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("config", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("note", sa.String(200), server_default="", nullable=False),
        sa.Column("created_by_name", sa.String(64), nullable=True),
        sa.Column("rolled_back_from", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_config")),
        sa.UniqueConstraint("level", "key", "version", name=op.f("uq_agent_config_level")),
    )
    ensure_index("ix_agent_config_level_key", "agent_config", ["level", "key"])


def downgrade() -> None:
    drop_table_if_exists("agent_config")
