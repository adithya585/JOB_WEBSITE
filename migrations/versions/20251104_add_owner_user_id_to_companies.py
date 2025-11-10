"""add owner_user_id to companies

Revision ID: 20251104_add_owner_fk
Revises: 6e164da935ad
Create Date: 2025-11-04 05:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

# revision identifiers, used by Alembic.
revision: str = '20251104_add_owner_fk'
down_revision: Union[str, Sequence[str], None] = '6e164da935ad'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    existing_columns = [c['name'] for c in inspector.get_columns('companies')]
    # Add owner_user_id column to companies if missing
    if 'owner_user_id' not in existing_columns:
        op.add_column('companies', sa.Column('owner_user_id', sa.Integer(), nullable=True))
    # Optional index for faster lookups (only if column exists and index missing)
    existing_indexes = {ix['name'] for ix in inspector.get_indexes('companies')}
    if 'ix_companies_owner_user_id' not in existing_indexes:
        op.create_index('ix_companies_owner_user_id', 'companies', ['owner_user_id'], unique=False)
    # Note: On SQLite, altering tables to add foreign keys is not supported.
    # We rely on application-level integrity and can add the FK in a future
    # migration on databases that support it.


def downgrade() -> None:
    op.drop_index('ix_companies_owner_user_id', table_name='companies')
    op.drop_column('companies', 'owner_user_id')
