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


class AuthError(AppError):
    """鉴权相关错误基类"""

    def __init__(self, message: str, code: str = "AUTH_ERROR"):
        super().__init__(message, code=code)


class InvalidCredentialsError(AuthError):
    """账号或密码错误（统一消息，防止账号枚举）"""

    def __init__(self, message: str = "账号或密码错误"):
        super().__init__(message, code="INVALID_CREDENTIALS")


class TokenError(AuthError):
    """令牌无效或已过期"""

    def __init__(self, message: str = "令牌无效或已过期"):
        super().__init__(message, code="TOKEN_ERROR")


class UserExistsError(AuthError):
    """账号已注册"""

    def __init__(self, message: str = "该账号已注册"):
        super().__init__(message, code="USER_EXISTS")
