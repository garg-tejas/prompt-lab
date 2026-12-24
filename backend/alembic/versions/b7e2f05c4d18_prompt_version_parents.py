"""link each prompt version to the one it was based on

Revision ID: b7e2f05c4d18
Revises: a1d4c7e92b35
Create Date: 2026-12-24 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7e2f05c4d18'
down_revision: Union[str, None] = 'a1d4c7e92b35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('prompt_versions', sa.Column('parent_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'fk_prompt_versions_parent', 'prompt_versions', 'prompt_versions', ['parent_id'], ['id']
    )
    # History was linear until now, so the previous version is the parent.
    op.execute("""
        UPDATE prompt_versions SET parent_id = ordered.previous FROM (
            SELECT id, lag(id) OVER (PARTITION BY prompt_id ORDER BY created_at, id) AS previous
            FROM prompt_versions
        ) ordered WHERE ordered.id = prompt_versions.id
    """)


def downgrade() -> None:
    op.drop_constraint('fk_prompt_versions_parent', 'prompt_versions', type_='foreignkey')
    op.drop_column('prompt_versions', 'parent_id')
