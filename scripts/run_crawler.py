"""政策采集 CLI 脚本

对应文档验证步骤: python scripts/run_crawler.py
默认走 mock 模式（settings.CRAWLER_BACKEND='httpx' 但无网络/选择器失效时自动 fallback）。
显式指定真实源：编辑 .env 设 CRAWLER_BACKEND=httpx，且 configs/policy_sources.yaml 的 list_url 已校准。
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

from app.core.database import async_session_factory, engine, init_db
from app.services.crawler import CrawlerService, get_crawler_backend, load_sources


def print_header(title: str):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")


async def main(max_per_source: int = 10):
    print_header("AI+政策助手 - 政策采集 (Crawler)")

    await init_db()

    backend = get_crawler_backend()
    sources = load_sources()
    print(f"\n后端: {backend.backend_name}")
    print(f"源配置: {len(sources)} 个")
    for s in sources:
        print(f"  - {s.name} ({s.target_audience}, list_url={'✓' if s.list_url else '✗'})")

    if not sources:
        print("\n⚠ 未配置任何政策源。请在 configs/policy_sources.yaml 添加源。")
        return

    print_header(f"开始采集（单源上限 {max_per_source}）")

    total_new = 0
    total_dup = 0
    total_fail = 0
    sample_titles: list[str] = []

    async with async_session_factory() as db:
        service = CrawlerService(db)
        results = await service.run_all(max_per_source=max_per_source)

        for r in results:
            print(
                f"\n• {r.source_name}: "
                f"fetched={r.total_fetched}, new={r.new_written}, "
                f"dup={r.skipped_duplicate}, fail={r.failed}"
            )
            for item in r.items[:3]:
                if item.status == "new":
                    print(f"    [new]      {item.title}")
                    if len(sample_titles) < 3:
                        sample_titles.append(item.title)
                elif item.status == "skipped":
                    print(f"    [skipped]  {item.title}")
                else:
                    print(f"    [failed]   {item.title} ({item.message})")
            total_new += r.new_written
            total_dup += r.skipped_duplicate
            total_fail += r.failed

        await db.commit()

    print_header("采集完成")
    print(f"  新写入:      {total_new}")
    print(f"  去重跳过:    {total_dup}")
    print(f"  失败:        {total_fail}")
    if sample_titles:
        print("\n新政策预览（前 3 条）:")
        for t in sample_titles:
            print(f"  • {t}")

    if total_new > 0:
        print("\n下一步: 运行 `python scripts/run_parser.py` 拆解政策")
    else:
        print(
            "\n提示: 无新政策写入。若需联调真实源，请现场打开列表页校准 "
            "configs/policy_sources.yaml 的 selectors 后重跑。"
        )

    await engine.dispose()


if __name__ == "__main__":
    # CLI 参数：python scripts/run_crawler.py 20
    n = 10
    if len(sys.argv) > 1:
        try:
            n = int(sys.argv[1])
        except ValueError:
            pass
    asyncio.run(main(max_per_source=n))
