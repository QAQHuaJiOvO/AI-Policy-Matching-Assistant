"""ORM 基类与公共 Mixin

SQLAlchemy 2.0 风格（Mapped / mapped_column）。
JSONB 在 SQLite 上退化为 JSON（通过 TypeDecorator 兼容）。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, JSON, TypeDecorator, types
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class JSONB(TypeDecorator):
    """跨数据库 JSON 类型

    - PostgreSQL: 原生 JSONB
    - SQLite/其他: 退化为 JSON（文本存储）
    """

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        # 尝试用 JSONB（PG），否则退化为 JSON
        try:
            from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB

            if dialect.name == "postgresql":
                return dialect.type_descriptor(PG_JSONB())
        except ImportError:
            pass
        return dialect.type_descriptor(JSON())


class StringArray(TypeDecorator):
    """字符串数组类型

    - PostgreSQL: VARCHAR[]
    - SQLite: 退化为 JSON 存储
    """

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import ARRAY

            return dialect.type_descriptor(ARRAY(types.String))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return value
        # SQLite: 存为 JSON
        return list(value) if isinstance(value, (list, tuple)) else None

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, list):
            return value
        # 有时 SQLite 返回字符串
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                return []
        return []


class Base(DeclarativeBase):
    """所有 ORM 模型的基类"""

    pass


class TimestampMixin:
    """创建/更新时间戳 Mixin"""

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
