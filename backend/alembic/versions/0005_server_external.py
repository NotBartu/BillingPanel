"""add server external id

Revision ID: 0005_server_external
Revises: 0003_account_alert
Create Date: 2026-12-31 00:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_server_external"
down_revision: Union[str, None] = "0003_account_alert"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "servers",
        sa.Column("external_id", sa.String(length=255), nullable=True),
    )
    op.create_unique_constraint(
        "uq_servers_account_external_id",
        "servers",
        ["account_id", "external_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_servers_account_external_id", "servers", type_="unique")
    op.drop_column("servers", "external_id")
