"""政策源配置加载器

从 YAML 读取 sources 列表，构造 PolicySource 对象。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import yaml

from app.config import settings
from app.services.crawler.base import PolicySource

logger = logging.getLogger(__name__)


def _resolve_path(path_str: str) -> Path:
    """解析相对路径（相对当前工作目录）"""
    p = Path(path_str)
    if not p.is_absolute():
        # 项目根目录（app/ 的上两级）
        p = Path(__file__).resolve().parents[3] / p
    return p


def load_sources(sources_file: Optional[str] = None) -> list[PolicySource]:
    """读取 YAML 配置，返回 PolicySource 列表

    YAML 缺失或解析失败时返回空列表（不抛异常，避免阻塞 app 启动）。
    """
    file_path = _resolve_path(sources_file or settings.CRAWLER_SOURCES_FILE)
    if not file_path.exists():
        logger.warning("政策源配置不存在: %s", file_path)
        return []

    try:
        with file_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        logger.error("政策源配置解析失败 %s: %s", file_path, e)
        return []

    raw_sources = data.get("sources") or []
    if not isinstance(raw_sources, list):
        return []

    result: list[PolicySource] = []
    for idx, item in enumerate(raw_sources):
        if not isinstance(item, dict):
            continue
        # enabled=false 的源直接跳过（保留 YAML 占位但不进入运行时）
        if not item.get("enabled", True):
            logger.debug("源 %d enabled=false，跳过", idx)
            continue
        try:
            src = PolicySource(
                name=item.get("name") or f"source-{idx}",
                target_audience=item.get("target_audience") or "enterprise",
                level=item.get("level") or "",
                region_code=item.get("region_code") or "",
                region_name=item.get("region_name") or "",
                base_url=item.get("base_url") or "",
                list_url=item.get("list_url") or "",
                requires_js=bool(item.get("requires_js", False)),
                enabled=bool(item.get("enabled", True)),
                selectors=item.get("selectors") or {},
            )
        except Exception as e:
            logger.warning("源配置 %d 构造失败: %s", idx, e)
            continue
        result.append(src)
    return result
