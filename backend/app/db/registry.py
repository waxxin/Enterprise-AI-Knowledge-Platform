"""模型导入注册：Alembic env 与 create_all 均需先导入本模块，
确保所有模型注册到 Base.metadata。"""

from app.models.system_setting import SystemSetting  # noqa: F401
from app.models.tenant import Tenant  # noqa: F401
from app.models.user import User  # noqa: F401
from app.models.membership import Membership  # noqa: F401
from app.models.department import Department  # noqa: F401
from app.models.role import (  # noqa: F401
    Permission,
    Role,
    RolePermission,
    UserDepartment,
    UserRole,
)
from app.models.invitation import Invitation, PasswordResetToken  # noqa: F401
from app.models.kb import (  # noqa: F401
    Chunk,
    Document,
    DocumentVersion,
    KBMember,
    KnowledgeBase,
)
from app.models.chat import Conversation, Message  # noqa: F401
from app.models.datasource import DataSource, DataSourceRun  # noqa: F401
from app.models.agent import AgentRun, AuditLog  # noqa: F401
