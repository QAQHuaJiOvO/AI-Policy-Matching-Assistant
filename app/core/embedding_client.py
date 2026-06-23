"""Embedding 客户端抽象层

提供：
- EmbeddingClient ABC
- OpenAICompatibleEmbedding: 调用 DashScope text-embedding-v2 / BGE-M3
- MockEmbeddingClient: 确定性伪向量（hash + 词汇特征）
- get_embedding_client(): 工厂
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)


class EmbeddingClient(ABC):
    """Embedding 客户端抽象基类"""

    backend_name: str = "abstract"

    @property
    @abstractmethod
    def dimension(self) -> int:
        """向量维度"""
        ...

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """生成单条文本的向量"""
        ...

    @abstractmethod
    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """批量生成向量"""
        ...


class OpenAICompatibleEmbedding(EmbeddingClient):
    """OpenAI 兼容 embedding 客户端"""

    backend_name = "openai_compatible"

    def __init__(self) -> None:
        try:
            from openai import AsyncOpenAI
        except ImportError as e:
            raise ImportError("未安装 openai 包") from e

        if not settings.embedding_available:
            raise ValueError("EMBEDDING_API_KEY 未配置")

        self.client = AsyncOpenAI(
            api_key=settings.EMBEDDING_API_KEY,
            base_url=settings.EMBEDDING_BASE_URL,
        )
        self.model = settings.EMBEDDING_MODEL
        # 由配置驱动（DashScope text-embedding-v3 = 1024）
        self._dimension = settings.EMBEDDING_DIM

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed(self, text: str) -> list[float]:
        result = await self.embed_batch([text])
        return result[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """批量 embedding

        OpenAI 兼容 API 通常限制单次最多 25 条输入。
        每条返回的向量长度断言等于 EMBEDDING_DIM（不一致时降级为零向量并告警）。
        """
        all_embeddings: list[list[float]] = []
        batch_size = 25

        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            try:
                response = await self.client.embeddings.create(
                    model=self.model,
                    input=batch,
                )
                for item in response.data:
                    vec = item.embedding
                    if len(vec) != self._dimension:
                        logger.warning(
                            "Embedding 维度不匹配: 配置=%d, 实际=%d，降级为零向量",
                            self._dimension,
                            len(vec),
                        )
                        all_embeddings.append([0.0] * self._dimension)
                    else:
                        all_embeddings.append(vec)
            except Exception as e:
                logger.error("Embedding 调用失败: %s，降级为零向量", e)
                # 失败时用零向量填充，不中断流程
                for _ in batch:
                    all_embeddings.append([0.0] * self._dimension)

        return all_embeddings


class MockEmbeddingClient(EmbeddingClient):
    """Mock Embedding 客户端

    基于 hash + 词汇特征构造确定性伪向量。
    同一段文本永远得到同一个向量，cosine 相似度能反映词汇重合度。
    """

    backend_name = "mock"

    # 关键词词典（中文政策/画像常见词）
    KEYWORD_LEXICON = [
        "新能源", "电池", "锂电池", "动力电池", "储能",
        "高新技术", "科技", "研发", "创新", "专利",
        "专精特新", "小巨人",
        "制造", "工业", "产业", "数字化",
        "毕业生", "应届", "就业", "创业",
        "租房", "住房", "公租房", "补贴",
        "退役军人", "残疾人", "低保",
        "人才", "落户", "安家费",
        "本科", "硕士", "博士", "学历",
        "福建", "福州", "厦门", "宁德",
        "企业", "公司", "个体", "个人",
        "税收", "减免", "加计扣除",
        "资金", "补贴", "奖励", "资助",
        "软件", "信息技术", "互联网",
        "农业", "医疗", "教育",
    ]

    def __init__(self, dimension: Optional[int] = None) -> None:
        # 默认跟配置走（与 OpenAICompatible 维度一致），避免维度不匹配
        self._dimension = dimension if dimension is not None else settings.EMBEDDING_DIM
        logger.warning("使用 MockEmbeddingClient（%d维伪向量）", self._dimension)

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed(self, text: str) -> list[float]:
        return self._compute_vector(text)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self._compute_vector(t) for t in texts]

    def _compute_vector(self, text: str) -> list[float]:
        """计算确定性伪向量

        策略：
        1. 基于 hash 确定基础位置
        2. 词汇特征叠加（关键词命中 +1）
        3. L2 归一化（保证 cosine 可用）
        """
        vec = [0.0] * self._dimension

        if not text:
            return vec

        # 1. 全局 hash 分布到前半段
        h = int(hashlib.md5(text.encode("utf-8")).hexdigest(), 16)
        for i in range(min(self._dimension // 2, 64)):
            shift = (i * 7) % 32
            val = ((h >> shift) & 0xFF) / 255.0
            vec[i] = val

        # 2. 词汇特征
        text_lower = text.lower()
        for idx, keyword in enumerate(self.KEYWORD_LEXICON):
            if keyword.lower() in text_lower:
                # 每个关键词映射到后半段的固定位置
                pos = (self._dimension // 2) + (idx % (self._dimension // 2))
                vec[pos % self._dimension] += 1.0

        # 3. 字符频率特征（捕获更多文本差异）
        char_counts: dict[str, int] = {}
        for ch in text:
            char_counts[ch] = char_counts.get(ch, 0) + 1
        for ch, count in char_counts.items():
            pos = ord(ch) % self._dimension
            vec[pos] += min(count * 0.1, 2.0)

        # 4. L2 归一化
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]

        return vec


# ---- 工厂 ----
_embedding_client_instance: Optional[EmbeddingClient] = None


def get_embedding_client() -> EmbeddingClient:
    """获取 Embedding 客户端单例"""
    global _embedding_client_instance
    if _embedding_client_instance is not None:
        return _embedding_client_instance

    if settings.use_mock_embedding:
        _embedding_client_instance = MockEmbeddingClient()
    else:
        try:
            _embedding_client_instance = OpenAICompatibleEmbedding()
            logger.info(
                "Embedding 使用 OpenAICompatibleEmbedding (model=%s, dim=%d)",
                settings.EMBEDDING_MODEL,
                settings.EMBEDDING_DIM,
            )
        except Exception as e:
            logger.warning("Embedding 初始化失败，降级 Mock: %s", e)
            _embedding_client_instance = MockEmbeddingClient()

    return _embedding_client_instance


def reset_embedding_client() -> None:
    """重置单例（测试用）"""
    global _embedding_client_instance
    _embedding_client_instance = None
