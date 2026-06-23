"""自定义异常体系"""

from __future__ import annotations


class AppError(Exception):
    """所有应用异常的基类"""

    def __init__(self, message: str, code: str = "APP_ERROR"):
        super().__init__(message)
        self.message = message
        self.code = code


class EnterpriseNotFoundError(AppError):
    """企业未找到（工商 API 查询无结果）"""

    def __init__(self, query: str):
        super().__init__(
            f"未找到企业: {query}（工商数据库无匹配记录）",
            code="ENTERPRISE_NOT_FOUND",
        )
        self.query = query


class MatchError(AppError):
    """匹配引擎错误"""

    def __init__(self, message: str):
        super().__init__(message, code="MATCH_ERROR")


class LLMError(AppError):
    """LLM 调用错误"""

    def __init__(self, message: str):
        super().__init__(message, code="LLM_ERROR")


class ProfileError(AppError):
    """画像服务错误"""

    def __init__(self, message: str):
        super().__init__(message, code="PROFILE_ERROR")


class NotFoundError(AppError):
    """通用未找到"""

    def __init__(self, resource: str, identifier: str):
        super().__init__(
            f"{resource}不存在: {identifier}",
            code="NOT_FOUND",
        )
        self.resource = resource
        self.identifier = identifier
