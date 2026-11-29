"""CVE enrichment: a cache of NVD, KEV and EPSS data, the feeds' validators, the CVEs of a finding
and the NVD API key.

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

from app.db.ensure import drop_table_if_exists, ensure_index, ensure_table

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

_NOW = sa.func.now()
_EMPTY_LIST = sa.text("'[]'::jsonb")


def upgrade() -> None:
    ensure_table(
        "cve_record",
        sa.Column("cve_id", sa.String(20), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("cvss_score", sa.Numeric(3, 1), nullable=True),
        sa.Column("cvss_vector", sa.String(200), nullable=True),
        sa.Column("cvss_version", sa.String(4), nullable=True),
        sa.Column("severity", sa.String(8), nullable=True),
        sa.Column("published", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "cpes", sa.dialects.postgresql.JSONB(), server_default=_EMPTY_LIST, nullable=False
        ),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.PrimaryKeyConstraint("cve_id", name=op.f("pk_cve_record")),
    )
    ensure_table(
        "cve_kev",
        sa.Column("cve_id", sa.String(20), nullable=False),
        sa.Column("vendor", sa.String(300), server_default="", nullable=False),
        sa.Column("product", sa.String(300), server_default="", nullable=False),
        sa.Column("name", sa.String(500), server_default="", nullable=False),
        sa.Column("added", sa.Date(), nullable=True),
        sa.Column("due", sa.Date(), nullable=True),
        sa.Column("ransomware", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("action", sa.Text(), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("cve_id", name=op.f("pk_cve_kev")),
    )
    ensure_table(
        "cve_epss",
        sa.Column("cve_id", sa.String(20), nullable=False),
        sa.Column("epss", sa.Numeric(7, 5), nullable=False),
        sa.Column("percentile", sa.Numeric(7, 5), nullable=False),
        sa.Column("score_date", sa.Date(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.PrimaryKeyConstraint("cve_id", name=op.f("pk_cve_epss")),
    )
    ensure_table(
        "cve_feed",
        sa.Column("name", sa.String(8), nullable=False),
        sa.Column("etag", sa.String(300), nullable=True),
        sa.Column("last_modified", sa.String(100), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(200), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_cve_feed")),
    )
    ensure_table(
        "finding_cve",
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("cve_id", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["finding.id"],
            name=op.f("fk_finding_cve_finding_id_finding"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("finding_id", "cve_id", name=op.f("pk_finding_cve")),
    )
    ensure_index("ix_finding_cve_cve_id", "finding_cve", ["cve_id"])
    ensure_table(
        "cve_setting",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nvd_api_key", sa.Text(), nullable=True),
        sa.Column("key_last4", sa.String(4), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_cve_setting_single")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cve_setting")),
    )


def downgrade() -> None:
    for name in ("cve_setting", "finding_cve", "cve_feed", "cve_epss", "cve_kev", "cve_record"):
        drop_table_if_exists(name)
