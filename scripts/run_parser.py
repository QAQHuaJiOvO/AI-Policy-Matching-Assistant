"""政策拆解 CLI 脚本

对应文档验证步骤: python scripts/run_parser.py
处理 parse_status='pending_parse' 的政策，写入 parse_result 并向量化。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

# Windows 控制台 UTF-8 支持
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select
from app.core.database import async_session_factory, engine, init_db
from app.core.embedding_client import get_embedding_client
from app.core.llm_client import get_llm_client
from app.core.vector_store import get_vector_store
from app.models.policy import Policy
from app.services.parser import ParsePipeline


def print_header(title: str):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")


async def main(limit: int = 20):
    print_header("AI+政策助手 - 政策拆解 (Parser)")

    await init_db()

    llm = get_llm_client()
    emb = get_embedding_client()
    vs = get_vector_store()
    print(f"\n后端配置:")
    print(f"  LLM:        {llm.backend_name}  (use_mock={'是' if llm.backend_name == 'mock' else '否'})")
    print(f"  Embedding:  {emb.backend_name} (dim={emb.dimension})")
    print(f"  VectorStore: {vs.backend_name}")

    print_header(f"开始拆解（limit={limit}）")

    async with async_session_factory() as db:
        # 先看看有多少待处理
        result = await db.execute(
            select(Policy).where(Policy.parse_status == "pending_parse").limit(1)
        )
        if not result.scalars().first():
            print("\n⚠ 无 parse_status='pending_parse' 政策。")
            print("  请先运行 `python scripts/run_crawler.py` 采集新政策。")
            return

        pipeline = ParsePipeline(db)
        result = await pipeline.run(limit=limit)
        await db.commit()

        print(
            f"\n处理 {result['total']} 条: "
            f"parsed={result['parsed']}, needs_review={result['needs_review']}, "
            f"failed={result['failed']} (backend={result['used_backend']})"
        )

        # 展示第一条拆解结果（任意状态）
        sample_id = result.get("sample_policy_id")
        if sample_id:
            pol = await db.get(Policy, sample_id)
            if pol and pol.parse_result:
                print_header(f"样本: {pol.title}")
                print(f"policy_id:    {pol.policy_id}")
                print(f"target:       {pol.target_audience}")
                print(f"policy_types: {pol.policy_types}")
                print(f"confidence:   {pol.parse_confidence}")
                print(f"parse_status: {pol.parse_status}")
                preview = json.dumps(pol.parse_result, ensure_ascii=False, indent=2)
                print(f"\nparse_result (前 500 字):\n{preview[:500]}")

    print_header("拆解完成")
    print("✓ 已写入 parse_result 并向量化入 policy_vectors 集合")
    print("\n下一步: 运行 `python scripts/run_demo.py` 看到新政策参与匹配")

    await engine.dispose()


if __name__ == "__main__":
    n = 20
    if len(sys.argv) > 1:
        try:
            n = int(sys.argv[1])
        except ValueError:
            pass
    asyncio.run(main(limit=n))
