"""add server next charge date

Revision ID: 0006_server_next_charge
Revises: 0005_server_external
Create Date: 2026-12-31 00:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_server_next_charge"
down_revision: Union[str, None] = "0005_server_external"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "servers",
        sa.Column("next_charge_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "servers",
        sa.Column("reminded_charge_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("servers", "reminded_charge_at")
    op.drop_column("servers", "next_charge_at")
