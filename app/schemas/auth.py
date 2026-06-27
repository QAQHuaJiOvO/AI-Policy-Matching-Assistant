"""鉴权 Schema（注册/登录/刷新/Token 响应）"""

from __future__ import annotations

import re
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import settings
from app.schemas.chat import ChatMessageItem
from app.schemas.user import UserResponse

# 手机号：1 开头 + 第二位 3-9 + 共 11 位
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
# 邮箱：宽松校验（@ 前后非空，含点号）
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def is_phone(account: str) -> bool:
    """判断 account 是否为手机号格式（否则视为邮箱）"""
    return bool(_PHONE_RE.match(account))


class RegisterRequest(BaseModel):
    """注册请求：account（手机号或邮箱）+ 密码"""

    account: str = Field(..., description="手机号或邮箱（登录账号）")
    password: str = Field(..., description="密码")
    name: Optional[str] = Field(None, description="用户名/企业名")
    region_code: Optional[str] = Field(None, description="地域码")
    user_type: str = Field("individual", description="enterprise / individual")

    @field_validator("account")
    @classmethod
    def _validate_account(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("账号不能为空")
        if not (_PHONE_RE.match(v) or _EMAIL_RE.match(v)):
            raise ValueError("账号须为合法手机号或邮箱")
        return v

    @model_validator(mode="after")
    def _validate_password(self):
        if len(self.password or "") < settings.PASSWORD_MIN_LENGTH:
            raise ValueError(f"密码至少 {settings.PASSWORD_MIN_LENGTH} 位")
        return self


class LoginRequest(BaseModel):
    """登录请求"""

    account: str = Field(..., description="手机号或邮箱")
    password: str = Field(..., description="密码")

    @field_validator("account")
    @classmethod
    def _validate_account(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("账号不能为空")
        return v


class RefreshRequest(BaseModel):
    """刷新/登出请求（refresh_token 可选，登出时用于撤销）"""

    refresh_token: Optional[str] = Field(None, description="refresh token")


class TokenResponse(BaseModel):
    """登录/注册/刷新成功响应"""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse


class AnonymousMatchData(BaseModel):
    """匿名匹配结果（match_realtime 返回结构的子集，用于登录后归档）"""

    user_type: str = Field(..., description="enterprise / individual")
    items: List[dict] = Field(
        default_factory=list, description="match_realtime 返回的 items 列表"
    )


class ImportAnonymousRequest(BaseModel):
    """登录后导入匿名期间产生的数据（前端 sessionStorage 缓存的匿名成果）"""

    match: Optional[AnonymousMatchData] = Field(
        None, description="匿名最新一条匹配结果"
    )
    messages: Optional[List[ChatMessageItem]] = Field(
        None, description="匿名对话消息（将写入当前用户的对话历史）"
    )
