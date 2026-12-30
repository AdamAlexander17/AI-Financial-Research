"""add country to companies

Revision ID: fe5a2ba0a38c
Revises: e3959b721109
Create Date: 2026-12-30 16:32:47.384861

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fe5a2ba0a38c'
down_revision: Union[str, Sequence[str], None] = 'e3959b721109'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # the country of the company as the market data states it ("India"); empty for a
    # company that was saved before this column existed, until it is fetched again
    op.add_column('companies', sa.Column('country', sa.String(length=100), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('companies', 'country')
