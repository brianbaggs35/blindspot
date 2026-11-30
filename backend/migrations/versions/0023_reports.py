"""Reports and their generated versions.

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.db.ensure import drop_table_if_exists, ensure_index, ensure_table

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

_NOW = sa.func.now()
_JSONB = postgresql.JSONB(astext_type=sa.Text())
_REPORT_ID = "report.id"


def upgrade() -> None:
    ensure_table(
        "report",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("pentest_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("template", sa.String(16), server_default="standard", nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "template IN ('standard', 'executive')", name=op.f("ck_report_template")
        ),
        sa.ForeignKeyConstraint(
            ["pentest_id"],
            ["pentest.id"],
            name=op.f("fk_report_pentest_id_pentest"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report")),
    )
    ensure_index("ix_report_pentest_id", "report", ["pentest_id"])
    ensure_table(
        "report_version",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("content", _JSONB, nullable=False),
        sa.Column("generated_by", sa.Uuid(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"],
            [_REPORT_ID],
            name=op.f("fk_report_version_report_id_report"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_version")),
        sa.UniqueConstraint("report_id", "number", name=op.f("uq_report_version_report_id")),
    )
    ensure_index("ix_report_version_report_id", "report_version", ["report_id"])


def downgrade() -> None:
    drop_table_if_exists("report_version")
    drop_table_if_exists("report")
