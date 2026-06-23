"""初始化数据库

策略：
1. 优先 `alembic upgrade head`（PG 推荐）
2. 失败/fallback 到 `Base.metadata.create_all`（SQLite）

对应文档验证步骤: python scripts/init_db.py
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

# Windows 控制台 UTF-8 支持
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

# 确保项目根目录在 sys.path 中
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import settings
from app.core.database import engine, init_db


def try_alembic_upgrade() -> bool:
    """尝试 alembic upgrade head

    Returns: True 表示成功
    """
    if not settings.is_postgres:
        # SQLite 走 metadata.create_all 更稳定（render_as_batch 在 SQLite 才开）
        print("[init_db] 非 PG，跳过 alembic，使用 metadata.create_all")
        return False

    try:
        result = subprocess.run(
            ["alembic", "upgrade", "head"],
            cwd=Path(__file__).parent.parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if result.returncode == 0:
            print("[init_db] alembic upgrade head 成功")
            if result.stdout:
                print(result.stdout)
            return True
        print(f"[init_db] alembic 失败，fallback metadata.create_all:\n{result.stderr}")
        return False
    except FileNotFoundError:
        print("[init_db] 未安装 alembic，fallback metadata.create_all")
        return False
    except Exception as e:
        print(f"[init_db] alembic 异常，fallback metadata.create_all: {e}")
        return False


async def main():
    """建表"""
    print("=" * 60)
    print(f"初始化数据库... ({settings.DATABASE_URL.split('://')[0]})")
    print("=" * 60)

    # 1. 先尝试 alembic（仅 PG）
    alembic_ok = try_alembic_upgrade()

    # 2. fallback / 补建：metadata.create_all
    await init_db()

    # 验证表数
    from app.models import Base

    table_count = len(Base.metadata.tables)
    print(f"\n✓ 已就绪 {table_count} 张表:")
    for table_name in sorted(Base.metadata.tables.keys()):
        print(f"  - {table_name}")
    if alembic_ok:
        print("\n✓ alembic 已应用到 head（后续 schema 变更请走 alembic revision）")

    # 关闭引擎
    await engine.dispose()
    print("\n✓ 数据库初始化完成")


if __name__ == "__main__":
    asyncio.run(main())
