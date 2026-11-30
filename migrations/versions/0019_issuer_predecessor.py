"""Enforce one issuer successor per action hash.

Revision ID: 0019_issuer_predecessor
Revises: 0018_retire_issuer_metadata
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0019_issuer_predecessor"
down_revision = "0018_retire_issuer_metadata"
branch_labels = None
depends_on = None

PREDICATE = (
    "actor = 'issuer' AND action_hash IS NOT NULL AND action ? 'prev_action_hash'"
)


def upgrade() -> None:
    connection = op.get_bind()
    # Earlier revisions in the same Alembic transaction can write audit rows.
    # PostgreSQL requires deferred trigger events to finish before index DDL.
    connection.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    # Keep the historical exceptions and the index in the same write snapshot.
    connection.execute(sa.text("LOCK TABLE actions IN SHARE MODE"))
    historical_duplicates = connection.scalars(
        sa.text(f"""
        SELECT audit_sequence FROM (
            SELECT audit_sequence, row_number() OVER (
                PARTITION BY asset_uuid, action ->> 'prev_action_hash' ORDER BY audit_sequence
            ) AS successor_number FROM actions WHERE {PREDICATE}
        ) siblings WHERE successor_number > 1 ORDER BY audit_sequence
    """)
    ).all()
    predicate = PREDICATE
    if historical_duplicates:
        # Audit sequences are globally unique. Keep the first successor indexed
        # so every historical parent stays reserved for future writes.
        sequences = ", ".join(str(int(seq)) for seq in historical_duplicates)
        predicate += f" AND audit_sequence NOT IN ({sequences})"
        logging.getLogger("alembic.runtime.migration").warning(
            "Preserved existing issuer forks at audit sequences %s", sequences
        )
    op.create_index(
        "actions_issuer_predecessor_uidx",
        "actions",
        ["asset_uuid", sa.text("(action ->> 'prev_action_hash')")],
        unique=True,
        postgresql_where=sa.text(predicate),
    )


def downgrade() -> None:
    op.drop_index("actions_issuer_predecessor_uidx", table_name="actions")
