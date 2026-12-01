"""统一业务异常定义。业务层只抛出这些异常，由全局处理器转成统一 JSON。"""
from typing import Any


class AppError(Exception):
    """业务异常基类。"""

    code: str = "INTERNAL_ERROR"
    http_status: int = 500
    message: str = "服务内部错误"

    def __init__(self, message: str | None = None, *, details: Any = None):
        self.details = details
        if message:
            self.message = message
        super().__init__(self.message)


class ValidationError(AppError):
    code = "VALIDATION_ERROR"
    http_status = 422
    message = "请求参数不合法"


class AuthError(AppError):
    code = "UNAUTHORIZED"
    http_status = 401
    message = "未认证或凭证已失效"


class PermissionDeniedError(AppError):
    code = "FORBIDDEN"
    http_status = 403
    message = "没有执行该操作的权限"


class NotFoundError(AppError):
    code = "NOT_FOUND"
    http_status = 404
    message = "资源不存在"


class ConflictError(AppError):
    code = "CONFLICT"
    http_status = 409
    message = "资源状态冲突"


class RateLimitError(AppError):
    code = "RATE_LIMITED"
    http_status = 429
    message = "请求过于频繁，请稍后重试"
