"""create company_users membership table

Revision ID: 20251104_company_users
Revises: 20251104_add_owner_fk
Create Date: 2025-11-04 05:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '20251104_company_users'
down_revision: Union[str, Sequence[str], None] = '20251104_add_owner_fk'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'company_users',
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
    )
    op.create_index('ix_company_users_company_id', 'company_users', ['company_id'], unique=False)
    op.create_index('ix_company_users_user_id', 'company_users', ['user_id'], unique=False)
    # SQLite doesn't support ALTER TABLE ADD CONSTRAINT; use unique index instead
    op.create_index('uq_company_users_company_user', 'company_users', ['company_id', 'user_id'], unique=True)


def downgrade() -> None:
    op.drop_index('uq_company_users_company_user', table_name='company_users')
    op.drop_index('ix_company_users_user_id', table_name='company_users')
    op.drop_index('ix_company_users_company_id', table_name='company_users')
    op.drop_table('company_users')
