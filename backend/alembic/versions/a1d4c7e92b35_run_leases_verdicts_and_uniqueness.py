"""run leases, claim verdicts, one result per row, one production version

Revision ID: a1d4c7e92b35
Revises: e7c3a1b90f44
Create Date: 2026-12-24 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1d4c7e92b35'
down_revision: Union[str, None] = 'e7c3a1b90f44'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('eval_runs', sa.Column('lease_token', sa.UUID(), nullable=True))
    op.add_column('eval_runs', sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('eval_runs', sa.Column('recoveries', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('eval_results', sa.Column('judge_cost', sa.Float(), nullable=True))
    op.add_column('metric_scores', sa.Column('verdicts', sa.JSON(), nullable=True))
    op.add_column('ab_tests', sa.Column('primary_metric', sa.String(), nullable=True))

    # Duplicate deliveries used to store a row twice: keep the earliest result.
    duplicates = """
        SELECT id FROM (
            SELECT id, row_number() OVER (
                PARTITION BY eval_run_id, dataset_row_id ORDER BY created_at, id
            ) AS position FROM eval_results
        ) ranked WHERE position > 1
    """
    op.execute(f"DELETE FROM metric_scores WHERE eval_result_id IN ({duplicates})")
    op.execute(f"DELETE FROM eval_results WHERE id IN ({duplicates})")
    op.create_unique_constraint(
        'uq_eval_results_run_row', 'eval_results', ['eval_run_id', 'dataset_row_id']
    )

    # Racing promotions could leave several production versions: keep the newest.
    op.execute("""
        UPDATE prompt_versions SET tag = NULL WHERE id IN (
            SELECT id FROM (
                SELECT id, row_number() OVER (
                    PARTITION BY prompt_id ORDER BY created_at DESC, id
                ) AS position FROM prompt_versions WHERE tag = 'production'
            ) ranked WHERE position > 1
        )
    """)
    op.create_index(
        'uq_prompt_versions_production',
        'prompt_versions',
        ['prompt_id'],
        unique=True,
        postgresql_where=sa.text("tag = 'production'"),
    )

    op.execute("UPDATE traces SET inputs = '{}' WHERE inputs IS NULL")
    op.alter_column('traces', 'inputs', existing_type=sa.JSON(), nullable=False)
    op.execute("UPDATE webhooks SET events = '[]' WHERE events IS NULL")
    op.alter_column('webhooks', 'events', existing_type=sa.JSON(), nullable=False)


def downgrade() -> None:
    op.alter_column('webhooks', 'events', existing_type=sa.JSON(), nullable=True)
    op.alter_column('traces', 'inputs', existing_type=sa.JSON(), nullable=True)
    op.drop_index('uq_prompt_versions_production', table_name='prompt_versions')
    op.drop_constraint('uq_eval_results_run_row', 'eval_results', type_='unique')
    op.drop_column('ab_tests', 'primary_metric')
    op.drop_column('metric_scores', 'verdicts')
    op.drop_column('eval_results', 'judge_cost')
    op.drop_column('eval_runs', 'recoveries')
    op.drop_column('eval_runs', 'heartbeat_at')
    op.drop_column('eval_runs', 'lease_token')
