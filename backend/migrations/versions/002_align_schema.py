"""Align column types with the models and track pending plan changes

Databases reach this point in one of two shapes: built by 001 (VARCHAR + JSONB)
or built by the app's old create_all on startup (native enums holding uppercase
names + JSON). Both end up as VARCHAR with lowercase values + JSONB.

Revision ID: 002_align_schema
Revises: 001_initial
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002_align_schema"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ENUM_COLUMNS = [
    ("users", "role"),
    ("subscriptions", "plan"),
    ("subscriptions", "status"),
    ("conversations", "status"),
    ("messages", "direction"),
    ("messages", "status"),
    ("form_fields", "field_type"),
    ("leads", "stage"),
    ("campaigns", "status"),
]
JSON_COLUMNS = [
    ("tenants", "settings"),
    ("contacts", "tags"),
    ("contacts", "custom_attributes"),
    ("conversations", "metadata"),
    ("messages", "metadata"),
    ("bot_flows", "flow_data"),
    ("faqs", "keywords"),
    ("form_fields", "options"),
    ("form_responses", "answers"),
    ("leads", "custom_attributes"),
    ("campaigns", "template_variables"),
    ("campaigns", "audience_filter"),
]
TABLES = [
    "tenants", "users", "whatsapp_accounts", "contacts", "conversations", "messages", "bot_flows",
    "faqs", "forms", "form_fields", "form_responses", "leads", "campaigns", "subscriptions",
]
NATIVE_ENUMS = [
    "userrole", "subscriptionplan", "subscriptionstatus", "conversationstatus",
    "messagedirection", "messagestatus", "formfieldtype", "leadstage", "campaignstatus",
]
# Created by 001 but never by create_all.
INDEXES = [
    ("ix_messages_conversation_id", "messages", "conversation_id"),
    ("ix_messages_tenant_id_created_at", "messages", "tenant_id, created_at"),
    ("ix_messages_wa_message_id", "messages", "wa_message_id"),
    ("ix_messages_campaign_id", "messages", "campaign_id"),
    ("ix_conversations_tenant_id_last_message", "conversations", "tenant_id, last_message_at"),
    ("ix_leads_tenant_id_stage", "leads", "tenant_id, stage"),
    ("ix_contacts_tenant_id_phone", "contacts", "tenant_id, phone"),
    ("ix_campaigns_tenant_id_status", "campaigns", "tenant_id, status"),
    ("ix_whatsapp_accounts_phone_number_id", "whatsapp_accounts", "phone_number_id"),
]


def upgrade() -> None:
    # Older create_all databases may predate this column.
    op.execute(
        "ALTER TABLE messages ADD COLUMN IF NOT EXISTS campaign_id UUID REFERENCES campaigns(id)"
    )

    for table, column in ENUM_COLUMNS:
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE VARCHAR(20) USING lower({column}::text)"
        )
    for name in NATIVE_ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {name}")
    for table, column in JSON_COLUMNS:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE JSONB USING {column}::jsonb")
    for name, table, columns in INDEXES:
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})")

    # 001 left the timestamps nullable; their server default means none are empty.
    for table in TABLES:
        for column in ("created_at", "updated_at"):
            op.execute(f"UPDATE {table} SET {column} = now() WHERE {column} IS NULL")
            op.alter_column(table, column, nullable=False)

    op.add_column(
        "subscriptions",
        sa.Column("billing_cycle", sa.String(10), nullable=False, server_default="monthly"),
    )
    op.add_column("subscriptions", sa.Column("pending_plan", sa.String(20)))
    op.add_column("subscriptions", sa.Column("pending_billing_cycle", sa.String(10)))
    op.add_column("subscriptions", sa.Column("pending_razorpay_subscription_id", sa.String(255)))


def downgrade() -> None:
    for column in (
        "pending_razorpay_subscription_id", "pending_billing_cycle", "pending_plan", "billing_cycle",
    ):
        op.drop_column("subscriptions", column)
    op.execute("DROP INDEX IF EXISTS ix_whatsapp_accounts_phone_number_id")
