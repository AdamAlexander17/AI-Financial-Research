"""add shares all classes to companies

Revision ID: 329aed53ba95
Revises: 4694af149394
Create Date: 2026-12-29 16:11:41.144679

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '329aed53ba95'
down_revision: Union[str, Sequence[str], None] = '4694af149394'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('companies', sa.Column('shares_all_classes', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('companies', 'shares_all_classes')
