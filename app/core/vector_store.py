"""向量存储抽象层

提供：
- VectorStore ABC: upsert / search / delete / count
- InMemoryVectorStore: 内存 dict + 线性 cosine 扫描（fallback）
- MilvusVectorStore: pymilvus 实现，三个 collection（policy/enterprise/individual）
- get_vector_store(): 工厂
"""

from __future__ import annotations

import logging
import math
import time
from abc import ABC, abstractmethod
from typing import Any, Optional

from app.config import settings

logger = logging.getLogger(__name__)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """计算余弦相似度"""
    if len(a) != len(b):
        # 维度不一致时，截取较短长度
        min_len = min(len(a), len(b))
        a, b = a[:min_len], b[:min_len]
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


class VectorRecord:
    """向量记录"""

    __slots__ = ("id", "vector", "metadata")

    def __init__(
        self,
        id: str,
        vector: list[float],
        metadata: Optional[dict[str, Any]] = None,
    ):
        self.id = id
        self.vector = vector
        self.metadata = metadata or {}


class VectorStore(ABC):
    """向量存储抽象基类"""

    backend_name: str = "abstract"

    @abstractmethod
    async def upsert(
        self,
        collection: str,
        id: str,
        vector: list[float],
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """插入或更新向量"""
        ...

    @abstractmethod
    async def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_expr: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        """搜索最相似向量

        Args:
            collection: 集合名
            query_vector: 查询向量
            top_k: 返回数量
            filter_expr: 元数据过滤条件 (key=value)

        Returns:
            [{"id": ..., "score": ..., "metadata": {...}}, ...]
        """
        ...

    @abstractmethod
    async def delete(self, collection: str, id: str) -> None:
        """删除向量"""
        ...

    @abstractmethod
    async def count(self, collection: str) -> int:
        """集合中向量数量"""
        ...

    @abstractmethod
    async def get_all_ids(self, collection: str) -> list[str]:
        """获取集合中所有 ID"""
        ...


class InMemoryVectorStore(VectorStore):
    """内存向量存储

    数据结构: {collection: {id: VectorRecord}}
    搜索: 线性扫描 + cosine 相似度排序
    """

    backend_name = "in_memory"

    def __init__(self) -> None:
        # collection -> {id -> VectorRecord}
        self._data: dict[str, dict[str, VectorRecord]] = {}
        logger.info("InMemoryVectorStore 已初始化")

    async def upsert(
        self,
        collection: str,
        id: str,
        vector: list[float],
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        if collection not in self._data:
            self._data[collection] = {}
        self._data[collection][id] = VectorRecord(id, vector, metadata)

    async def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_expr: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        records = self._data.get(collection, {})

        # 元数据过滤
        candidates = []
        for rec_id, record in records.items():
            if filter_expr:
                matched = True
                for k, v in filter_expr.items():
                    if record.metadata.get(k) != v:
                        matched = False
                        break
                if not matched:
                    continue
            candidates.append(record)

        # 计算相似度并排序
        scored = []
        for record in candidates:
            score = cosine_similarity(query_vector, record.vector)
            scored.append((score, record))

        scored.sort(key=lambda x: x[0], reverse=True)

        return [
            {
                "id": rec.id,
                "score": score,
                "metadata": rec.metadata,
            }
            for score, rec in scored[:top_k]
        ]

    async def delete(self, collection: str, id: str) -> None:
        if collection in self._data:
            self._data[collection].pop(id, None)

    async def count(self, collection: str) -> int:
        return len(self._data.get(collection, {}))

    async def get_all_ids(self, collection: str) -> list[str]:
        return list(self._data.get(collection, {}).keys())


class MilvusVectorStore(VectorStore):
    """Milvus 向量存储（pymilvus）

    三个 collection（命名规则: <prefix><entity>）:
        - policy_assistant_policy
        - policy_assistant_enterprise
        - policy_assistant_individual

    schema:
        - pk_id (INT64, auto_primary)
        - entity_id (VARCHAR 64, 强一致性 dedup 用)
        - vector (FLOAT_VECTOR, dim=EMBEDDING_DIM)
        - + 各 collection 的业务 metadata 字段

    索引: HNSW + COSINE
    """

    backend_name = "milvus"

    # 业务 metadata 字段（按 collection）
    COLLECTION_SCHEMAS: dict[str, dict[str, str]] = {
        "policy": {
            "title": "VARCHAR(500)",
            "region_code": "VARCHAR(10)",
            "target_audience": "VARCHAR(20)",
        },
        "enterprise": {
            "user_id": "VARCHAR(64)",
            "industry_code": "VARCHAR(20)",
            "region_code": "VARCHAR(10)",
        },
        "individual": {
            "user_id": "VARCHAR(64)",
            "region_code": "VARCHAR(10)",
            "employment_status": "VARCHAR(20)",
        },
    }

    def __init__(self) -> None:
        try:
            from pymilvus import (
                Collection,
                CollectionSchema,
                DataType,
                FieldSchema,
                connections,
                utility,
            )
        except ImportError as e:
            raise ImportError(
                "未安装 pymilvus，请运行: pip install pymilvus"
            ) from e

        self._DataType = DataType
        self._Collection = Collection
        self._CollectionSchema = CollectionSchema
        self._connections = connections
        self._utility = utility

        # 连接 alias 全局唯一
        self._alias = "policy_assistant"
        self._connected = False
        self._collections: dict[str, Any] = {}

        self._connect()
        self._ensure_collections()
        logger.info(
            "MilvusVectorStore 已初始化: %s:%d, dim=%d",
            settings.MILVUS_HOST,
            settings.MILVUS_PORT,
            settings.EMBEDDING_DIM,
        )

    # ---- 连接 ----
    def _connect(self) -> None:
        """连接 Milvus，带可配置重试 + 退避。

        docker compose 同时拉起 app 与 Milvus 时，app 可能先于 Milvus 就绪；
        若一次失败即降级 InMemory，整个进程的向量召回会恒为 0（且单例不再重连）。
        故在启动窗口内重试几次，避免瞬时竞态导致永久降级。
        注意：本重试只覆盖「启动时的短暂不可用」；运行中已降级到 InMemory 的进程
        仍需重启才能自愈（数据本就在 Milvus，重启后会重新连上）。
        """
        attempts = max(1, settings.MILVUS_CONNECT_RETRIES)
        last_err: Optional[Exception] = None
        for attempt in range(1, attempts + 1):
            try:
                self._connections.connect(
                    alias=self._alias,
                    host=settings.MILVUS_HOST,
                    port=str(settings.MILVUS_PORT),
                )
                self._connected = True
                return
            except Exception as e:
                last_err = e
                logger.warning(
                    "Milvus 连接失败(第 %d/%d 次) %s:%d: %s",
                    attempt,
                    attempts,
                    settings.MILVUS_HOST,
                    settings.MILVUS_PORT,
                    e,
                )
                if attempt < attempts:
                    time.sleep(settings.MILVUS_CONNECT_RETRY_INTERVAL)
        raise RuntimeError(
            f"Milvus 连接失败 {settings.MILVUS_HOST}:{settings.MILVUS_PORT}"
            f"(重试 {attempts} 次仍不可用): {last_err}"
        ) from last_err

    # ---- schema 创建 ----
    def _ensure_collections(self) -> None:
        prefix = settings.MILVUS_COLLECTION_PREFIX
        for entity, fields_spec in self.COLLECTION_SCHEMAS.items():
            name = f"{prefix}{entity}"
            if self._utility.has_collection(name, using=self._alias):
                self._collections[entity] = self._Collection(
                    name, using=self._alias
                )
                self._collections[entity].load()
                continue

            fields = [
                self._Field("pk_id", self._DataType.INT64, is_primary=True, auto_id=True),
                self._Field("entity_id", self._DataType.VARCHAR, max_length=64),
                self._Field(
                    "vector",
                    self._DataType.FLOAT_VECTOR,
                    dim=settings.EMBEDDING_DIM,
                ),
            ]
            for fname, ftype in fields_spec.items():
                fields.append(self._parse_field(fname, ftype))

            schema = self._CollectionSchema(fields, description=f"policy_assistant {entity}")
            col = self._Collection(
                name, schema=schema, using=self._alias, consistency_level="Strong"
            )
            # HNSW + COSINE 索引
            col.create_index(
                field_name="vector",
                index_params={
                    "index_type": "HNSW",
                    "metric_type": "COSINE",
                    "params": {"M": 16, "efConstruction": 200},
                },
            )
            col.load()
            self._collections[entity] = col
            logger.info("Milvus collection 已创建: %s", name)

    def _Field(self, *args, **kwargs):
        from pymilvus import FieldSchema

        return FieldSchema(*args, **kwargs)

    def _parse_field(self, name: str, spec: str):
        """解析 'VARCHAR(500)' 这种字符串为 FieldSchema"""
        spec = spec.strip()
        if spec.startswith("VARCHAR("):
            max_len = int(spec[len("VARCHAR("):-1])
            return self._Field(name, self._DataType.VARCHAR, max_length=max_len)
        if spec == "VARCHAR":
            return self._Field(name, self._DataType.VARCHAR, max_length=256)
        if spec == "INT64":
            return self._Field(name, self._DataType.INT64)
        if spec == "DOUBLE":
            return self._Field(name, self._DataType.DOUBLE)
        # 默认 VARCHAR(256)
        return self._Field(name, self._DataType.VARCHAR, max_length=256)

    def _field_default(self, spec: str):
        """metadata 字段缺失时的类型感知默认值（避免 Milvus 非空字段插 None）"""
        spec = spec.strip()
        if spec == "INT64":
            return 0
        if spec == "DOUBLE":
            return 0.0
        return ""

    def _resolve_entity(self, collection: str) -> str:
        """collection 名 → entity 短名（'policy'/'enterprise'/'individual'）

        兼容三种命名（app 逻辑层统一用 ``*_vectors``，见 ProfileVectorizer）:
        - 逻辑名: 'policy_vectors' / 'enterprise_vectors' / 'individual_vectors'
        - 物理名: '<prefix>policy' / '<prefix>enterprise' / '<prefix>individual'
        - 短名:   'policy' / 'enterprise' / 'individual'
        """
        prefix = settings.MILVUS_COLLECTION_PREFIX
        # 1. app 逻辑名（profile_vectorizer 全栈统一用这套）
        for entity in self.COLLECTION_SCHEMAS:
            if collection == f"{entity}_vectors":
                return entity
        # 2. 物理名（Milvus 里实际创建的 <prefix><entity>）
        if collection.startswith(prefix):
            candidate = collection[len(prefix):]
            if candidate in self.COLLECTION_SCHEMAS:
                return candidate
        # 3. 短名
        if collection in self.COLLECTION_SCHEMAS:
            return collection
        raise KeyError(f"未知 collection: {collection}")

    # ---- 接口实现 ----
    async def upsert(
        self,
        collection: str,
        id: str,
        vector: list[float],
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        entity = self._resolve_entity(collection)
        col = self._collections[entity]

        # 先删同 entity_id（pymilvus upsert 通过 delete+insert 模拟）
        await self.delete(collection, id)

        # 组装行数据：业务 metadata 字段缺失时填类型感知默认值
        # （Milvus 2.4 VARCHAR 默认非空，None 会报错）
        schema_fields = self.COLLECTION_SCHEMAS[entity]
        md = metadata or {}
        row = [
            [id],          # entity_id
            [vector],      # vector
        ]
        for fname, fspec in schema_fields.items():
            val = md.get(fname)
            if val is None:
                val = self._field_default(fspec)
            row.append([val])
        col.insert(row)
        col.flush()

    async def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filter_expr: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        entity = self._resolve_entity(collection)
        col = self._collections[entity]
        col.load()

        expr = ""
        if filter_expr:
            parts = []
            for k, v in filter_expr.items():
                if isinstance(v, str):
                    parts.append(f'{k} == "{v}"')
                else:
                    parts.append(f"{k} == {v}")
            expr = " and ".join(parts)

        output_fields = ["entity_id"] + list(self.COLLECTION_SCHEMAS[entity].keys())
        results = col.search(
            data=[query_vector],
            anns_field="vector",
            param={"metric_type": "COSINE", "params": {"ef": 64}},
            limit=top_k,
            expr=expr or None,
            output_fields=output_fields,
        )

        out: list[dict[str, Any]] = []
        if not results:
            return out
        for hit in results[0]:
            entity_id = hit.entity.get("entity_id") if hit.entity else None
            md = {k: hit.entity.get(k) for k in self.COLLECTION_SCHEMAS[entity].keys()} if hit.entity else {}
            out.append({
                "id": entity_id,
                "score": float(hit.score),
                "metadata": md,
            })
        return out

    async def delete(self, collection: str, id: str) -> None:
        entity = self._resolve_entity(collection)
        col = self._collections[entity]
        col.load()
        try:
            col.delete(expr=f'entity_id == "{id}"')
            col.flush()
        except Exception as e:
            logger.debug("Milvus delete(%s, %s) 跳过: %s", collection, id, e)

    async def count(self, collection: str) -> int:
        entity = self._resolve_entity(collection)
        col = self._collections[entity]
        col.flush()
        return col.num_entities

    async def get_all_ids(self, collection: str) -> list[str]:
        entity = self._resolve_entity(collection)
        col = self._collections[entity]
        col.load()
        output_fields = ["entity_id"]
        try:
            res = col.query(expr='entity_id != ""', output_fields=output_fields, limit=16384)
            return [r.get("entity_id") for r in res if r.get("entity_id")]
        except Exception as e:
            logger.warning("Milvus get_all_ids(%s) 失败: %s", collection, e)
            return []


# ---- 工厂 ----
_vector_store_instance: Optional[VectorStore] = None


def get_vector_store() -> VectorStore:
    """获取向量存储单例"""
    global _vector_store_instance
    if _vector_store_instance is not None:
        return _vector_store_instance

    backend = settings.VECTOR_STORE_BACKEND.lower()
    if backend == "milvus":
        try:
            _vector_store_instance = MilvusVectorStore()
        except Exception as e:
            logger.warning("Milvus 初始化失败，降级 InMemory: %s", e)
            _vector_store_instance = InMemoryVectorStore()
    else:
        _vector_store_instance = InMemoryVectorStore()

    return _vector_store_instance


def reset_vector_store() -> None:
    """重置单例（测试用）"""
    global _vector_store_instance
    _vector_store_instance = None
