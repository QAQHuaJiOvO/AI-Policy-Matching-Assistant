"""add-fts-and-trgm-index

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-23

为 policies 表添加全文搜索能力：
- tsv_content tsvector 列（simple 配置，支持中文）
- GIN trigram 索引（支持相似度搜索）
- BEFORE INSERT OR UPDATE 触发器自动更新 tsv_content
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # 1. 添加 tsv_content 列（tsvector 类型，DDL 用 postgresql_ddl 创建）
    conn.execute(sa.DDL("ALTER TABLE policies ADD COLUMN tsv_content tsvector"))

    # 2. 为已有数据填充 tsv_content（simple 配置按空格分词，对中文按字符）
    conn.execute(sa.text(
        "UPDATE policies SET tsv_content = to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(content_text, ''))"
    ))

    # 3. 在原始文本列上创建 GIN trigram 索引（支持中文相似度搜索）
    op.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS idx_policies_content_trgm ON policies USING gin(content_text gin_trgm_ops)"
    ))
    op.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS idx_policies_title_trgm ON policies USING gin(title gin_trgm_ops)"
    ))

    # 4. 创建 GIN 索引（标准 tsvector 查询加速，需显式 ops）
    op.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS idx_policies_tsv ON policies USING gin(tsv_content tsvector_ops)"
    ))

    # 5. 创建触发器：插入或更新时自动更新 tsv_content
    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION policies_tsv_trigger_fn() RETURNS trigger AS $$
        BEGIN
            NEW.tsv_content := to_tsvector('simple', coalesce(NEW.title, '') || ' ' || coalesce(NEW.content_text, ''));
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
    """))
    op.execute(sa.text("""
        DROP TRIGGER IF EXISTS policies_tsv_trigger ON policies
    """))
    op.execute(sa.text("""
        CREATE TRIGGER policies_tsv_trigger
            BEFORE INSERT OR UPDATE ON policies
            FOR EACH ROW
            EXECUTE FUNCTION policies_tsv_trigger_fn()
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS policies_tsv_trigger ON policies"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS policies_tsv_trigger_fn()"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_policies_tsv_trgm"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_policies_tsv"))
    op.drop_column("policies", "tsv_content")
