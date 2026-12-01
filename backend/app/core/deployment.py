"""部署模式上下文。

SaaS / Private 两种部署模式的全部差异收敛于此模块。
业务代码通过 DeploymentContext 的策略属性做分支，
禁止在业务代码中直接读取 DEPLOYMENT_MODE 环境变量。
"""
from dataclasses import dataclass
from functools import lru_cache

from app.core.config import get_settings


@dataclass(frozen=True)
class DeploymentContext:
    """实例级部署上下文，进程启动后不可变。"""

    mode: str  # "saas" | "private"

    @property
    def is_saas(self) -> bool:
        return self.mode == "saas"

    @property
    def is_private(self) -> bool:
        return self.mode == "private"

    # ---- 策略：是否开放公开企业注册 ----
    @property
    def allow_public_registration(self) -> bool:
        return self.is_saas

    # ---- 策略：是否需要私有化初始化向导（默认租户+管理员） ----
    @property
    def requires_init_wizard(self) -> bool:
        return self.is_private

    # ---- 策略：是否启用平台管理后台（租户列表/平台用量） ----
    @property
    def platform_admin_enabled(self) -> bool:
        return self.is_saas

    # ---- 策略：系统管理入口名称（前端展示用） ----
    @property
    def admin_entry_label(self) -> str:
        return "平台管理" if self.is_saas else "系统管理"


@lru_cache
def get_deployment_context() -> DeploymentContext:
    """启动时加载并缓存，进程生命周期内不变。"""
    settings = get_settings()
    return DeploymentContext(mode=settings.DEPLOYMENT_MODE)
