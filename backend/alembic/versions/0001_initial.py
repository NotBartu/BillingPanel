"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-31 00:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    provider_kind = sa.Enum("balance", "cycle", "unknown", name="provider_kind")
    server_cycle = sa.Enum(
        "balance",
        "monthly",
        "quarterly",
        "semiannual",
        "annual",
        "once",
        name="server_cycle",
    )
    transaction_kind = sa.Enum("topup", "charge", name="transaction_kind")
    transaction_source = sa.Enum("manual", "api", "email", name="transaction_source")
    snapshot_source = sa.Enum("manual", "api", "email", name="snapshot_source")

    op.create_table(
        "providers",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("kind", provider_kind, nullable=False, server_default="unknown"),
    )

    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "provider_id",
            sa.Integer(),
            sa.ForeignKey("providers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "currency", sa.String(length=3), nullable=False, server_default="RUB"
        ),
        sa.Column("creds_encrypted", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "archived",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.create_table(
        "servers",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("plan", sa.String(length=255), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column(
            "currency", sa.String(length=3), nullable=False, server_default="RUB"
        ),
        sa.Column("cycle", server_cycle, nullable=False, server_default="balance"),
        sa.Column("discount_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "archived",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "server_id",
            sa.Integer(),
            sa.ForeignKey("servers.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("kind", transaction_kind, nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), nullable=False, server_default="RUB"
        ),
        sa.Column(
            "happened_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "source",
            transaction_source,
            nullable=False,
            server_default="manual",
        ),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "account_id", "external_id", name="uq_transactions_account_external_id"
        ),
    )

    op.create_table(
        "balance_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("value", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), nullable=False, server_default="RUB"
        ),
        sa.Column(
            "taken_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "source",
            snapshot_source,
            nullable=False,
            server_default="manual",
        ),
    )

    providers_table = sa.table(
        "providers",
        sa.column("slug", sa.String),
        sa.column("name", sa.String),
        sa.column("kind", provider_kind),
    )
    op.bulk_insert(
        providers_table,
        [
            {"slug": "selectel", "name": "Selectel", "kind": "balance"},
            {"slug": "cloudru", "name": "Cloud.ru", "kind": "balance"},
            {"slug": "firstvds", "name": "FirstVDS", "kind": "balance"},
            {"slug": "other", "name": "Other", "kind": "unknown"},
        ],
    )


def downgrade() -> None:
    op.drop_table("balance_snapshots")
    op.drop_table("transactions")
    op.drop_table("servers")
    op.drop_table("accounts")
    op.drop_table("providers")

    for enum_name in (
        "snapshot_source",
        "transaction_source",
        "transaction_kind",
        "server_cycle",
        "provider_kind",
    ):
        op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))
