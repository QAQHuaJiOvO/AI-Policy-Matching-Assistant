"""add-user-auth-columns

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-27

为 users 表添加鉴权字段：
- email（可选，登录账号之一）
- password_hash（可选，bcrypt；NULL=从未设密码，不可登录）
- phone / email 的部分唯一索引（非空时唯一，允许存量/匿名 NULL 共存）

注意：测试走 Base.metadata.create_all（不走 alembic），唯一索引已在 ORM __table_args__
（sqlite_where/postgresql_where 双标注）中表达；本迁移为生产 PG / 手动 alembic upgrade 路径服务。
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. 新增列（nullable，兼容存量数据）
    op.add_column("users", sa.Column("email", sa.String(255), nullable=True))
    op.add_column(
        "users", sa.Column("password_hash", sa.String(255), nullable=True)
    )

    # 2. 部分唯一索引：仅对非 NULL 行唯一。
    #    用裸 SQL 而非 op.create_index——后者对 sqlite_where/postgresql_where 的跨库
    #    支持与 batch 模式渲染不一致；裸 SQL 在 PG 与 SQLite 3.8+ 语法完全相同，
    #    且 op.execute 不受 render_as_batch 的表重建包裹影响。
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_phone_unique "
            "ON users (phone) WHERE phone IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email_unique "
            "ON users (email) WHERE email IS NOT NULL"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_users_email_unique"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_users_phone_unique"))
    op.drop_column("users", "password_hash")
    op.drop_column("users", "email")
