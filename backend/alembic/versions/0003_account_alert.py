"""add account alert timestamp

Revision ID: 0003_account_alert
Revises: 0002_sync_status
Create Date: 2026-12-31 00:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_account_alert"
down_revision: Union[str, None] = "0002_sync_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("last_alert_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("accounts", "last_alert_sent_at")
