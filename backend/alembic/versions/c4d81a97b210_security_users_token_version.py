"""security: users.token_version for JWT invalidation after password reset

Revision ID: c4d81a97b210
Revises: 367760282523
Create Date: 2026-11-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4d81a97b210'
down_revision: Union[str, None] = '367760282523'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 密码重置后使旧 JWT 失效：token_version +1，签发时写入 tv 声明
    op.add_column(
        'users',
        sa.Column('token_version', sa.Integer(), nullable=False, server_default='0'),
    )


def downgrade() -> None:
    op.drop_column('users', 'token_version')
