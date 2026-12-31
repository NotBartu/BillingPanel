"""account alerts and currency rates

Revision ID: 0007_account_alerts_and_rates
Revises: 0006_server_next_charge
Create Date: 2026-12-31 00:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_account_alerts_and_rates"
down_revision: Union[str, None] = "0006_server_next_charge"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "sync_fail_streak",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "accounts",
        sa.Column("sync_alert_sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "accounts",
        sa.Column("alert_balance_rub", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "accounts",
        sa.Column("alert_days_left", sa.Numeric(5, 2), nullable=True),
    )
    op.create_table(
        "currency_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("rate_to_rub", sa.Numeric(20, 8), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.UniqueConstraint("date", "code", name="uq_currency_rates_date_code"),
    )


def downgrade() -> None:
    op.drop_table("currency_rates")
    op.drop_column("accounts", "alert_days_left")
    op.drop_column("accounts", "alert_balance_rub")
    op.drop_column("accounts", "sync_alert_sent_at")
    op.drop_column("accounts", "sync_fail_streak")
