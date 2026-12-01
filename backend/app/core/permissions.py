"""平台级权限码目录。

权限码由平台定义（全局目录表 permissions），
角色属于租户，角色-权限绑定决定成员能力。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class PermissionDef:
    code: str
    name: str
    group: str


PERMISSION_CATALOG: list[PermissionDef] = [
    # 知识库
    PermissionDef("kb:read", "查看知识库", "知识库"),
    PermissionDef("kb:write", "管理知识库", "知识库"),
    PermissionDef("kb:share", "知识库授权", "知识库"),
    # 文档
    PermissionDef("doc:upload", "上传文档", "知识库"),
    PermissionDef("doc:delete", "删除文档", "知识库"),
    # 问答
    PermissionDef("chat:use", "使用智能问答", "AI 工作区"),
    # Agent
    PermissionDef("agent:use", "使用 Agent", "AI 工作区"),
    PermissionDef("agent:manage", "管理 Agent", "AI 工作区"),
    # 数据源
    PermissionDef("datasource:use", "使用数据源", "知识源"),
    PermissionDef("datasource:manage", "管理数据源", "知识源"),
    # 运营
    PermissionDef("analytics:view", "查看运营分析", "运营"),
    # 企业管理
    PermissionDef("org:manage", "企业管理（成员/部门/角色）", "企业管理"),
    PermissionDef("org:invite", "邀请成员", "企业管理"),
    # 系统
    PermissionDef("system:manage", "系统管理", "系统"),
]

ALL_PERMISSION_CODES = frozenset(p.code for p in PERMISSION_CATALOG)

# 建租户时自动创建的系统角色
DEFAULT_ROLES: list[dict] = [
    {
        "code": "admin",
        "name": "企业管理员",
        "permissions": sorted(ALL_PERMISSION_CODES),
        "is_system": True,
    },
    {
        "code": "member",
        "name": "普通员工",
        "permissions": ["kb:read", "doc:upload", "chat:use", "agent:use"],
        "is_system": True,
    },
]
