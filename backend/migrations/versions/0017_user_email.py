"""An email address for each account, asked for at setup and used to register the HTTPS certificate.

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa

from app.db.ensure import drop_column_if_exists, ensure_column

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ensure_column("app_user", sa.Column("email", sa.String(254), nullable=True))


def downgrade() -> None:
    drop_column_if_exists("app_user", "email")
