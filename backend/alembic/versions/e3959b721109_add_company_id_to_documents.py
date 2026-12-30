"""add company id to documents

Revision ID: e3959b721109
Revises: 329aed53ba95
Create Date: 2026-12-29 17:02:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e3959b721109'
down_revision: Union[str, Sequence[str], None] = '329aed53ba95'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# The documents we already know: numbers were read from them for a company (table
# annual_report_values), and the pages were proven for it. A document with numbers of
# two companies is left empty: nobody can tell which company it is about.
FILL_FROM_VALUES = """
    UPDATE documents
    SET company_id = known.company_id
    FROM (
        SELECT document_id, organization_id, MIN(company_id) AS company_id
        FROM annual_report_values
        GROUP BY document_id, organization_id
        HAVING COUNT(DISTINCT company_id) = 1
    ) AS known
    WHERE documents.id = known.document_id
      AND documents.organization_id = known.organization_id
"""


def upgrade() -> None:
    """Upgrade schema."""
    # 1. the new column: the company a document is about. Empty means "not said yet".
    op.add_column('documents', sa.Column('company_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_documents_company_id'), 'documents', ['company_id'], unique=False)
    op.create_foreign_key(
        'fk_documents_company_id_companies', 'documents', 'companies', ['company_id'], ['id']
    )

    # 2. fill it for the documents we already know (see FILL_FROM_VALUES above)
    op.execute(FILL_FROM_VALUES)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_documents_company_id_companies', 'documents', type_='foreignkey')
    op.drop_index(op.f('ix_documents_company_id'), table_name='documents')
    op.drop_column('documents', 'company_id')
