"""用户 Schema"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class UserRegisterRequest(BaseModel):
    """用户注册请求"""

    name: Optional[str] = Field(None, description="用户名/企业名")
    phone: Optional[str] = Field(None, description="手机号")
    region_code: Optional[str] = Field(None, description="地域码")
    user_type: str = Field(..., description="enterprise / individual")


class UserResponse(BaseModel):
    """用户信息响应"""

    id: str
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    region_code: Optional[str] = None
    user_type: str
    profile_completeness: int = 0
    profile_remind_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}
