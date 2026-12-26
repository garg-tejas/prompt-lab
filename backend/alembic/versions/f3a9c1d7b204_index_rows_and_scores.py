"""index the foreign keys that pages and exports filter on

Revision ID: f3a9c1d7b204
Revises: b7e2f05c4d18
"""
from alembic import op

revision = "f3a9c1d7b204"
down_revision = "b7e2f05c4d18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # CONCURRENTLY, so a deployed database keeps taking writes while the indexes build.
    with op.get_context().autocommit_block():
        for name, table, columns in (
            ("ix_metric_scores_eval_result_id", "metric_scores", ["eval_result_id"]),
            ("ix_dataset_rows_dataset_id_created_at", "dataset_rows", ["dataset_id", "created_at"]),
        ):
            # A concurrent build that failed leaves an invalid index behind; clear it first.
            op.drop_index(name, if_exists=True, postgresql_concurrently=True)
            op.create_index(name, table, columns, postgresql_concurrently=True)


def downgrade() -> None:
    op.drop_index("ix_dataset_rows_dataset_id_created_at", table_name="dataset_rows")
    op.drop_index("ix_metric_scores_eval_result_id", table_name="metric_scores")
