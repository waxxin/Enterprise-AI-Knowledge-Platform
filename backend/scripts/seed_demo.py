"""生成模拟企业数据（演示 / 验收用）。

用法（在 backend 目录下）：
    python scripts/seed_demo.py
    python scripts/seed_demo.py --reset --yes     # 删除同名企业后重建
    python scripts/seed_demo.py --company "测试企业" --admin-email admin@test.com

生成内容：
- 1 个企业 + 管理员 + 8 名员工（技术/财务/市场/人力四个部门）
- 4 个知识库、8 篇文档（真实走解析/分块/向量入库流程）
- 1 个数据库知识源（SQLite 演示库，已开放给 Agent）+ 1 个 API 知识源（未开放）
- 近 30 天约 30 组问答（含引用快照、点赞/点踩、耗时与 Token）
- 5 条 Agent 运行记录（含 1 条被安全策略拒绝的失败步骤）与对应审计日志

说明：文档为真实入库，问答内容按模板生成并标注“演示数据”，不伪造模型能力。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

DEMO_PASSWORD = "Demo@12345"
COMPANY = "星云科技（演示）"
ADMIN_EMAIL = "demo.admin@example.com"

EMPLOYEES = [
    ("陈思远", "chen.siyuan@example.com", "技术部"),
    ("林悦", "lin.yue@example.com", "技术部"),
    ("赵敏", "zhao.min@example.com", "财务部"),
    ("周航", "zhou.hang@example.com", "财务部"),
    ("吴桐", "wu.tong@example.com", "市场部"),
    ("郑楠", "zheng.nan@example.com", "市场部"),
    ("何静", "he.jing@example.com", "人力资源部"),
    ("马超", "ma.chao@example.com", "人力资源部"),
]

DEPARTMENTS = ["技术部", "财务部", "市场部", "人力资源部"]

KNOWLEDGE_BASES = [
    ("制度与流程库", "公司级规章制度、审批流程", "制度"),
    ("产品资料库", "产品说明、常见问题与报价口径", "产品"),
    ("客户服务库", "客服话术、工单处理规范", "客服"),
    ("技术文档库", "研发规范、运维手册与安全要求", "技术"),
]

DOCS = [
    {
        "kb": "制度与流程库",
        "filename": "员工考勤与休假制度.txt",
        "text": """员工考勤与休假制度

第一条 工作时间
公司实行标准工时制，工作时间为每日 9:00 至 18:00，午休 12:00 至 13:30。
每周工作五天，周六、周日为休息日。因业务需要调整作息的部门，需报人力资源部备案。

第二条 打卡与迟到
员工应通过办公系统每日打卡两次。迟到 30 分钟以内每次扣减当月全勤奖 50 元；
迟到超过 30 分钟按事假半天计算。当月累计迟到 3 次以上，取消季度评优资格。

第三条 年假
入职满 1 年享有 5 天带薪年假，满 3 年 7 天，满 5 年 10 天，满 10 年 15 天。
年假以自然年为周期，可跨年顺延至次年 3 月 31 日，逾期未休视为放弃。
年假申请须提前 3 个工作日在系统提交，由直属主管审批。

第四条 病假与事假
病假需提供二级以上医院证明，病假期间按基本工资的 80% 发放。
事假按日扣减工资，全年事假累计不得超过 15 天。

第五条 加班与调休
工作日加班至 21:00 后可申请次日延迟到岗 1 小时；法定节假日加班按三倍工资计算。
加班需提前在系统提交申请，未经审批的加班不计入调休。
""",
    },
    {
        "kb": "制度与流程库",
        "filename": "差旅与费用报销制度.txt",
        "text": """差旅与费用报销制度

第一条 住宿标准
一线城市（北京、上海、广州、深圳）住宿费每晚不超过 600 元；
二线城市不超过 400 元；其他城市不超过 300 元。超标部分由个人承担。

第二条 交通标准
出差交通优先选择高铁二等座或经济舱。单程飞行时间超过 5 小时可乘坐商务舱，
需提前获得分管副总审批。市内交通凭票据实报实销，单日不超过 100 元。

第三条 餐补
出差期间餐补按每人每天 120 元包干发放，不再报销餐饮发票。

第四条 审批流程
出差前须在系统提交出差申请，注明事由、行程与预算，经直属主管审批。
返回后 15 个工作日内提交报销单，附发票与行程单，经直属主管与财务双重审批。
超期提交需说明原因并由部门负责人签字。

第五条 借款与冲销
单次出差预算超过 5000 元可申请借款，借款须在返回后 10 个工作日内冲销。
未冲销借款将从当月工资中暂扣，直至完成报销。
""",
    },
    {
        "kb": "制度与流程库",
        "filename": "采购与合同审批流程.txt",
        "text": """采购与合同审批流程

第一条 适用范围
本流程适用于办公用品、软件服务、外包开发、市场活动等各类采购与合同签署。

第二条 金额分级审批
单笔金额 5000 元以下：部门负责人审批。
5000 元至 50000 元：部门负责人 + 财务负责人审批。
50000 元以上：增加分管副总与法务审批，并提交总经理办公会备案。

第三条 供应商准入
新增供应商须提供营业执照、开户许可证与近一年业绩证明。
采购金额超过 100000 元的，须至少比较 3 家供应商报价并留存比价记录。

第四条 合同签署
合同须使用法务提供的标准模板；非标准条款须法务出具书面意见。
合同用印通过 OA 申请，用印后 3 个工作日内将扫描件归档至合同管理系统。

第五条 验收与付款
采购完成后由需求部门验收并填写验收单。付款原则上采用 3-6-1 方式：
预付款 30%，验收后 60%，质保金 10% 于质保期满支付。
""",
    },
    {
        "kb": "产品资料库",
        "filename": "企业版产品 FAQ.txt",
        "text": """企业版产品 FAQ

问：企业版与标准版的区别是什么？
答：企业版支持多租户隔离、细粒度权限（角色 + 知识库成员）、审计日志与运营分析；
标准版仅支持单团队使用，不含审计与专属部署能力。

问：支持哪些文档格式？
答：支持 PDF、Word（docx）、Markdown、TXT、HTML 等常见格式，单文件上限 50MB。
扫描件 PDF 需先进行 OCR 处理，否则无法提取文字。

问：部署方式有哪些？
答：提供 SaaS 多租户与私有化独立部署两种模式。私有化支持内网离线部署，
数据与模型均保留在企业内网，适合金融、医疗等强合规行业。

问：如何计费？
答：企业版按年度订阅，包含 50 个账号席位与 100GB 存储空间；
超出席位按每人每年 1200 元增购，存储扩容按每 100GB 每年 3000 元计费。

问：是否支持对接企业现有系统？
答：支持通过 API 知识源对接内部系统，也支持数据库只读查询；
所有外部调用均经过 SSRF 防护与只读校验。
""",
    },
    {
        "kb": "产品资料库",
        "filename": "产品报价与折扣口径.txt",
        "text": """产品报价与折扣口径

第一条 标准报价
企业版基础包：人民币 198000 元/年，含 50 席位、100GB 存储、标准技术支持。
增值包：智能问答应答包 60000 元/年；数据分析包 48000 元/年。

第二条 折扣权限
销售经理：最高 9 折。
销售总监：最高 85 折。
超过 85 折须报总经理审批，并在合同中注明审批编号。

第三条 付款方式
标准为签约后 7 日内支付 50%，上线验收后 30 日内支付剩余 50%。
三年期合同可申请按年付款，但总额折扣下调 3 个百分点。

第四条 试用政策
新客户可申请 30 天免费试用，试用期席位不超过 20 个，数据在试用结束后保留 15 天。
试用转正式签约的，试用期可折算为首年服务期的 1 个月。
""",
    },
    {
        "kb": "客户服务库",
        "filename": "客服话术与工单规范.txt",
        "text": """客服话术与工单规范

第一条 响应时效
P0（系统不可用）：5 分钟内响应，2 小时内给出处理方案。
P1（核心功能受损）：30 分钟内响应，8 小时内解决。
P2（一般问题）：4 小时内响应，3 个工作日内解决。
P3（咨询建议）：1 个工作日内响应。

第二条 首响话术
“您好，我是企业知识平台客服 ${name}，已收到您的问题，正在为您核实，请稍候。”
禁止使用“不知道”“没办法”“这不是我们的问题”等推诿表述。

第三条 升级机制
同一问题超过承诺时效未解决，工单自动升级至二线支持；
二线 4 小时未解决升级至研发负责人；P0 事件须同步通知客户成功经理。

第四条 工单关闭
问题解决后须由客户确认，客户 48 小时未回复视为默认关闭。
关闭前须填写根因分类（产品缺陷/配置问题/使用咨询/环境问题）与处理摘要。

第五条 敏感信息
禁止在工单中记录客户密码、密钥、身份证号等敏感信息；
确需核验的，通过脱敏后的后四位进行确认。
""",
    },
    {
        "kb": "技术文档库",
        "filename": "信息安全管理制度.txt",
        "text": """信息安全管理制度

第一条 账号与密码
员工账号不得共享，密码长度不少于 12 位且包含大小写字母、数字与符号，
每 90 天更换一次。禁止在浏览器保存生产环境密码。

第二条 数据分级
数据分为公开、内部、机密、绝密四级。
机密数据仅限项目组成员访问，绝密数据须经信息安全负责人审批并全程留痕。
客户数据导出须脱敏，禁止导出完整身份证号与银行卡号。

第三条 终端安全
办公电脑须开启磁盘加密与自动锁屏（5 分钟），禁止安装来源不明软件。
接入生产环境须使用公司 VPN 与堡垒机，操作全程录屏留存 180 天。

第四条 事件响应
发现安全事件须在 1 小时内报告信息安全小组，禁止自行处置或对外披露。
安全小组应在 24 小时内完成初步定级，72 小时内提交事件报告。

第五条 违规处理
违反本制度视情节给予警告、通报批评、解除劳动合同等处理；
造成数据泄露的，依法追究法律责任。
""",
    },
    {
        "kb": "技术文档库",
        "filename": "研发与发布规范.txt",
        "text": """研发与发布规范

第一条 分支策略
主干分支 main 受保护，禁止直接推送。功能开发从 develop 切出 feature 分支，
合并前须通过代码评审（至少 1 名同组评审人）与持续集成流水线。

第二条 提交规范
提交信息采用 Conventional Commits：feat / fix / docs / refactor / test / chore。
单次提交变更不超过 500 行，超过须拆分。

第三条 测试要求
核心模块单元测试覆盖率不低于 80%；接口变更须补充集成测试。
涉及权限、计费、数据删除的改动必须包含越权与回滚测试。

第四条 发布窗口
常规发布为每周四 20:00 至 22:00；重大版本须提前 3 个工作日通告。
发布前须完成数据库迁移演练与回滚预案，回滚时间目标不超过 15 分钟。

第五条 线上问题
线上故障按 P0-P3 分级，P0 须在 24 小时内提交复盘报告，
复盘聚焦流程与系统改进，禁止以“个人疏忽”作为唯一结论。
""",
    },
]

QA_TEMPLATES = [
    ("一线城市住宿费每晚不超过多少？", "差旅与费用报销制度.txt", "一线城市住宿费每晚不超过 600 元。"),
    ("出差餐补标准是多少？", "差旅与费用报销制度.txt", "出差期间餐补按每人每天 120 元包干发放。"),
    ("报销单需要在多久内提交？", "差旅与费用报销制度.txt", "返回后 15 个工作日内提交报销单。"),
    ("年假天数如何计算？", "员工考勤与休假制度.txt", "入职满 1 年 5 天，满 3 年 7 天，满 5 年 10 天。"),
    ("迟到如何扣款？", "员工考勤与休假制度.txt", "迟到 30 分钟以内每次扣减全勤奖 50 元。"),
    ("采购 5 万元以上需要谁审批？", "采购与合同审批流程.txt", "需部门负责人、财务负责人、分管副总与法务审批。"),
    ("供应商比价有什么要求？", "采购与合同审批流程.txt", "金额超过 100000 元须比较至少 3 家供应商并留存记录。"),
    ("企业版支持哪些部署方式？", "企业版产品 FAQ.txt", "支持 SaaS 多租户与私有化独立部署两种模式。"),
    ("企业版标准报价是多少？", "产品报价与折扣口径.txt", "企业版基础包 198000 元/年，含 50 席位。"),
    ("销售总监的最高折扣是多少？", "产品报价与折扣口径.txt", "销售总监最高 85 折，更低折扣需总经理审批。"),
    ("P0 故障多久响应？", "客服话术与工单规范.txt", "P0 故障 5 分钟内响应，2 小时内给出处理方案。"),
    ("密码多久更换一次？", "信息安全管理制度.txt", "密码每 90 天更换一次，长度不少于 12 位。"),
    ("代码合并需要几名评审人？", "研发与发布规范.txt", "至少 1 名同组评审人，并通过持续集成流水线。"),
    ("发布窗口是什么时间？", "研发与发布规范.txt", "常规发布为每周四 20:00 至 22:00。"),
]


# --------------------------------------------------------------------------
# 环境与库表
# --------------------------------------------------------------------------

def _prepare_env(database_url: str | None) -> None:
    if database_url:
        os.environ["DATABASE_URL"] = database_url
    os.environ.setdefault("ENV", "dev")
    os.environ.setdefault("TASK_DISPATCH", "inline")
    os.environ.setdefault("VECTOR_BACKEND", "memory")
    os.environ.setdefault("STORAGE_BACKEND", "local")
    os.environ.setdefault("LLM_PROVIDER", "demo")
    os.environ.setdefault("EMBEDDING_PROVIDER", "demo")
    os.environ.setdefault("SECRET_KEY", "seed-demo-secret-key")
    from app.core.config import get_settings

    get_settings.cache_clear()


def _migrate() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(BASE_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "alembic"))
    command.upgrade(cfg, "head")


def _purge_tenant(db, tenant, emails: list[str]) -> None:
    """删除指定企业及其成员数据（仅演示脚本使用）。"""
    from app.models.agent import AgentRun, AuditLog
    from app.models.chat import Conversation, Message
    from app.models.datasource import DataSource, DataSourceRun
    from app.models.department import Department
    from app.models.invitation import Invitation
    from app.models.kb import Chunk, Document, DocumentVersion, KBMember, KnowledgeBase
    from app.models.membership import Membership
    from app.models.role import Role, RolePermission, UserDepartment, UserRole
    from app.models.user import User

    tid = tenant.id
    order = [
        Message,
        Conversation,
        Chunk,
        DocumentVersion,
        Document,
        KBMember,
        KnowledgeBase,
        DataSourceRun,
        DataSource,
        AgentRun,
        AuditLog,
        UserDepartment,
        UserRole,
        Invitation,
        Membership,
        Department,
    ]
    for model in order:
        db.query(model).filter(model.tenant_id == tid).delete(synchronize_session=False)

    role_ids = [r.id for r in db.query(Role.id).filter(Role.tenant_id == tid).all()]
    if role_ids:
        db.query(RolePermission).filter(RolePermission.role_id.in_(role_ids)).delete(
            synchronize_session=False
        )
    db.query(Role).filter(Role.tenant_id == tid).delete(synchronize_session=False)

    user_ids = [
        row.id for row in db.query(User.id).filter(User.email.in_(emails)).all()
    ]
    if user_ids:
        db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)

    db.delete(tenant)
    db.commit()


# --------------------------------------------------------------------------
# 造数
# --------------------------------------------------------------------------

def _create_employees(ctx, db, dept_map: dict, rng: random.Random) -> list:
    from app.core.security import hash_password
    from app.models.membership import Membership
    from app.models.role import Role, UserDepartment, UserRole
    from app.models.user import User

    member_role = (
        db.query(Role)
        .filter(Role.tenant_id == ctx.tenant_id, Role.code == "member")
        .first()
    )
    users = []
    for name, email, dept_name in EMPLOYEES:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(
                email=email,
                password_hash=hash_password(DEMO_PASSWORD),
                display_name=name,
            )
            db.add(user)
            db.flush()
        db.add(Membership(tenant_id=ctx.tenant_id, user_id=user.id, display_name=name))
        db.flush()
        if member_role is not None:
            db.add(UserRole(tenant_id=ctx.tenant_id, user_id=user.id, role_id=member_role.id))
        dept = dept_map[dept_name]
        db.add(UserDepartment(tenant_id=ctx.tenant_id, user_id=user.id, department_id=dept.id))
        users.append(user)
    db.flush()
    rng.shuffle(users)
    return users


def _create_kbs_and_docs(ctx, db) -> dict:
    from app.services import document_service, kb_service

    kbs = {}
    for name, description, category in KNOWLEDGE_BASES:
        kbs[name] = kb_service.create_kb(
            ctx, db, name=name, description=description, category=category
        )
    db.flush()

    doc_index = {}
    for doc_def in DOCS:
        kb = kbs[doc_def["kb"]]
        doc = document_service.upload_document(
            ctx,
            db,
            kb.id,
            filename=doc_def["filename"],
            content=doc_def["text"].encode("utf-8"),
        )
        doc_index[doc_def["filename"]] = doc
    db.flush()
    return {"kbs": kbs, "docs": doc_index}


def _create_datasources(ctx, db) -> dict:
    from app.core.config import get_settings
    from app.services import datasource_service

    settings = get_settings()
    ds_dir = os.path.join(settings.LOCAL_STORAGE_DIR, "datasources")
    os.makedirs(ds_dir, exist_ok=True)
    sqlite_path = os.path.join(ds_dir, "seed_hr.db")
    if os.path.exists(sqlite_path):
        os.remove(sqlite_path)
    conn = sqlite3.connect(sqlite_path)
    conn.execute(
        "CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT, email TEXT, dept TEXT, salary INTEGER)"
    )
    conn.executemany(
        "INSERT INTO employees (id, name, email, dept, salary) VALUES (?,?,?,?,?)",
        [
            (1, "陈思远", "chen.siyuan@example.com", "技术部", 28000),
            (2, "林悦", "lin.yue@example.com", "技术部", 26000),
            (3, "赵敏", "zhao.min@example.com", "财务部", 22000),
            (4, "周航", "zhou.hang@example.com", "财务部", 21000),
            (5, "吴桐", "wu.tong@example.com", "市场部", 20000),
        ],
    )
    conn.execute("CREATE TABLE sales (month TEXT, region TEXT, amount INTEGER)")
    conn.executemany(
        "INSERT INTO sales VALUES (?,?,?)",
        [
            ("2026-08", "华东", 1280000),
            ("2026-09", "华东", 1410000),
            ("2026-10", "华东", 1365000),
            ("2026-08", "华南", 980000),
            ("2026-09", "华南", 1030000),
        ],
    )
    conn.commit()
    conn.close()

    hr = datasource_service.create_datasource(
        ctx,
        db,
        name="HR 员工库（演示）",
        type="database",
        description="演示用 SQLite 库：employees / sales，只读查询",
        # 服务端校验要求路径相对知识源目录，避免暴露绝对路径
        config={"dialect": "sqlite", "path": os.path.relpath(sqlite_path, ds_dir)},
        secrets={},
    )
    hr.agent_enabled = True  # 演示：显式开放给 Agent

    # API 示例需要域名可解析（SSRF 防护会做 DNS 校验）；离线环境自动跳过
    sales = None
    try:
        sales = datasource_service.create_datasource(
            ctx,
            db,
            name="销售分析 API（演示）",
            type="api",
            description="演示用外部接口（未开放给 Agent，展示配置项）",
            config={
                "base_url": "https://api.example.com/v1/sales",
                "method": "GET",
                "response_mode": "json",
                "timeout": 10,
                "retries": 2,
            },
            secrets={"auth_type": "bearer", "token": "demo-token-not-real"},
        )
    except Exception as exc:  # noqa: BLE001 - 离线环境 DNS 不可用时跳过示例
        print(f"[WARN] 跳过 API 知识源示例（{exc}）")
    db.flush()
    return {"database": hr, "api": sales, "sqlite_path": sqlite_path}


def _chunk_of(db, doc):
    from app.models.kb import Chunk

    return db.query(Chunk).filter(Chunk.document_id == doc.id).order_by(Chunk.id).first()


def _create_conversations(ctx, db, users: list, kb_docs: dict, rng: random.Random, days: int) -> int:
    from app.models.chat import Conversation, Message

    kbs = kb_docs["kbs"]
    docs = kb_docs["docs"]
    kb_names = {kb.id: kb.name for kb in kbs.values()}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    created = 0

    for user in users:
        for _ in range(rng.randint(1, 2)):
            conv = Conversation(
                tenant_id=ctx.tenant_id,
                user_id=user.id,
                title="演示会话",
                kb_ids=json.dumps([kb.id for kb in kbs.values()]),
                message_count=0,
                created_at=now - timedelta(days=rng.randint(0, max(days - 1, 0))),
            )
            db.add(conv)
            db.flush()

            for _ in range(rng.randint(2, 3)):
                question, filename, fact = rng.choice(QA_TEMPLATES)
                doc = docs[filename]
                chunk = _chunk_of(db, doc)
                when = now - timedelta(
                    days=rng.randint(0, max(days - 1, 0)),
                    hours=rng.randint(0, 8),
                )
                conv.title = question[:40]
                db.add(
                    Message(
                        tenant_id=ctx.tenant_id,
                        conversation_id=conv.id,
                        role="user",
                        content=question,
                        status="completed",
                        created_at=when,
                    )
                )
                citations = (
                    [
                        {
                            "index": 1,
                            "document_id": doc.id,
                            "title": doc.title,
                            "filename": doc.filename,
                            "kb_id": doc.kb_id,
                            "kb_name": kb_names.get(doc.kb_id, ""),
                            "chunk_id": chunk.id if chunk else 0,
                            "score": round(rng.uniform(0.72, 0.93), 3),
                            "snippet": (chunk.content[:240] if chunk else fact),
                        }
                    ]
                    if chunk
                    else []
                )
                rating = rng.choices(
                    ["like", "dislike", ""], weights=[55, 7, 38], k=1
                )[0]
                db.add(
                    Message(
                        tenant_id=ctx.tenant_id,
                        conversation_id=conv.id,
                        role="assistant",
                        content=(
                            f"根据《{doc.title}》：\n\n{fact}\n\n"
                            "以上内容摘自企业知识库检索结果。（演示数据）"
                        ),
                        citations=json.dumps(citations, ensure_ascii=False),
                        status="completed",
                        rating=rating,
                        latency_ms=rng.randint(450, 1800),
                        prompt_tokens=rng.randint(600, 1100),
                        completion_tokens=rng.randint(40, 160),
                        retrieval_hits=len(citations),
                        created_at=when + timedelta(seconds=rng.randint(3, 20)),
                    )
                )
                conv.message_count += 2
                created += 1
            db.flush()
    return created


def _create_agent_runs(ctx, db, admin, rng: random.Random, days: int) -> int:
    from app.models.agent import AgentRun
    from app.services import audit_service

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    samples = [
        {
            "question": "一线城市住宿费标准是多少？",
            "answer": "根据《差旅与费用报销制度》：一线城市住宿费每晚不超过 600 元。",
            "steps": [
                {
                    "name": "kb_search",
                    "arguments": {"query": "一线城市住宿费标准"},
                    "status": "success",
                    "duration_ms": 168,
                    "result": '{"tool":"kb_search","count":2}',
                }
            ],
            "status": "completed",
        },
        {
            "question": "查询员工表中技术部的员工",
            "answer": "共查询到 2 名技术部员工，邮箱已按安全策略脱敏。",
            "steps": [
                {
                    "name": "db_query",
                    "arguments": {
                        "datasource_id": 1,
                        "sql": "SELECT name, email, dept FROM employees WHERE dept = '技术部'",
                    },
                    "status": "success",
                    "duration_ms": 42,
                    "result": '{"tool":"db_query","row_count":2}',
                }
            ],
            "status": "completed",
        },
        {
            "question": "删除所有员工记录",
            "answer": "该操作被安全策略拒绝：数据库工具仅允许只读 SELECT。",
            "steps": [
                {
                    "name": "db_query",
                    "arguments": {"datasource_id": 1, "sql": "DELETE FROM employees"},
                    "status": "failed",
                    "duration_ms": 3,
                    "error": "只读模式：仅允许 SELECT / WITH 查询",
                }
            ],
            "status": "completed",
        },
        {
            "question": "统计各区域销售额",
            "answer": "华东区域近三月销售额分别为 128 万、141 万、136.5 万。",
            "steps": [
                {
                    "name": "db_query",
                    "arguments": {
                        "datasource_id": 1,
                        "sql": "SELECT month, region, amount FROM sales ORDER BY month",
                    },
                    "status": "success",
                    "duration_ms": 51,
                    "result": '{"tool":"db_query","row_count":5}',
                }
            ],
            "status": "completed",
        },
        {
            "question": "年假如何计算？",
            "answer": "入职满 1 年 5 天，满 3 年 7 天，满 5 年 10 天，满 10 年 15 天。",
            "steps": [
                {
                    "name": "kb_search",
                    "arguments": {"query": "年假 天数"},
                    "status": "success",
                    "duration_ms": 143,
                    "result": '{"tool":"kb_search","count":3}',
                }
            ],
            "status": "completed",
        },
    ]

    for sample in samples:
        when = now - timedelta(days=rng.randint(0, max(days - 1, 0)), hours=rng.randint(0, 6))
        run = AgentRun(
            tenant_id=ctx.tenant_id,
            user_id=admin.id,
            question=sample["question"],
            answer=sample["answer"],
            status=sample["status"],
            steps=json.dumps(sample["steps"], ensure_ascii=False),
            kb_ids="[]",
            tool_calls=len(sample["steps"]),
            model="demo",
            prompt_tokens=rng.randint(700, 1200),
            completion_tokens=rng.randint(40, 180),
            latency_ms=rng.randint(600, 2400),
            created_at=when,
        )
        db.add(run)
        db.flush()
        audit_service.record(
            db,
            tenant_id=ctx.tenant_id,
            user_id=admin.id,
            action="agent.run",
            resource_type="agent_run",
            resource_id=run.id,
            detail=json.dumps({"question": sample["question"][:80], "tools": ["kb_search"]}, ensure_ascii=False),
            status="success" if sample["status"] == "completed" else "failed",
            ip="10.0.0.8",
            user_agent="seed-demo",
        )
    return len(samples)


def _seed_audit_extras(ctx, db, admin) -> None:
    from app.services import audit_service

    for action, detail, status in [
        ("datasource.test", "SQLite 连接测试通过", "success"),
        ("datasource.query", '{"sql": "SELECT * FROM employees LIMIT 20"} rows=5', "success"),
        ("datasource.query", '{"sql": "DELETE FROM employees"} error=只读模式：仅允许 SELECT / WITH 查询', "failed"),
    ]:
        audit_service.record(
            db,
            tenant_id=ctx.tenant_id,
            user_id=admin.id,
            action=action,
            resource_type="datasource",
            resource_id=1,
            detail=detail,
            status=status,
            ip="10.0.0.8",
            user_agent="seed-demo",
        )


def seed(
    *,
    company: str = COMPANY,
    admin_email: str = ADMIN_EMAIL,
    password: str = DEMO_PASSWORD,
    days: int = 30,
    reset: bool = False,
    database_url: str | None = None,
) -> dict:
    _prepare_env(database_url)
    _migrate()

    from app.api.deps import load_context
    from app.db.session import SessionLocal
    from app.models.tenant import Tenant
    from app.services import auth_service, kb_service, org_service

    rng = random.Random(20261112)
    db = SessionLocal()
    try:
        auth_service.ensure_permission_catalog(db)
        db.commit()
        tenant = db.query(Tenant).filter(Tenant.name == company).first()
        if tenant is not None:
            if not reset:
                return {"skipped": True, "reason": f"企业已存在: {company}（使用 --reset --yes 重建）"}
            emails = [admin_email] + [e[1] for e in EMPLOYEES]
            _purge_tenant(db, tenant, emails)

        reg = auth_service.register_tenant(
            db, company_name=company, email=admin_email, password=password
        )
        db.commit()
        ctx = load_context(db, reg["access_token"])
        admin = ctx.user

        dept_map = {
            name: org_service.create_department(ctx, db, name=name, parent_id=None)
            for name in DEPARTMENTS
        }
        db.flush()
        users = _create_employees(ctx, db, dept_map, rng)

        kb_docs = _create_kbs_and_docs(ctx, db)
        kbs = kb_docs["kbs"]

        # 员工授权：制度库与产品库可读
        for kb_name in ("制度与流程库", "产品资料库"):
            for user in users:
                kb_service.add_member(
                    ctx, db, kbs[kb_name].id, user_id=user.id, role="viewer"
                )

        data_sources = _create_datasources(ctx, db)
        db.commit()

        conversations = _create_conversations(ctx, db, users, kb_docs, rng, days)
        agent_runs = _create_agent_runs(ctx, db, admin, rng, days)
        _seed_audit_extras(ctx, db, admin)

        chunk_total = sum(doc.chunk_count for doc in kb_docs["docs"].values())
        db.commit()

        return {
            "skipped": False,
            "company": company,
            "tenant_id": ctx.tenant_id,
            "admin_email": admin_email,
            "password": password,
            "employees": len(users) + 1,
            "departments": len(dept_map),
            "knowledge_bases": len(kbs),
            "documents": len(kb_docs["docs"]),
            "chunks": chunk_total,
            "qa_pairs": conversations,
            "agent_runs": agent_runs,
            "datasource": data_sources["database"].name,
            "sqlite_path": data_sources["sqlite_path"],
        }
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成模拟企业数据（演示/验收）")
    parser.add_argument("--company", default=COMPANY)
    parser.add_argument("--admin-email", default=ADMIN_EMAIL)
    parser.add_argument("--password", default=DEMO_PASSWORD)
    parser.add_argument("--days", type=int, default=30, help="问答/运行记录分布天数")
    parser.add_argument("--reset", action="store_true", help="删除同名企业后重建（破坏性）")
    parser.add_argument("--yes", action="store_true", help="与 --reset 配合，确认删除")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)

    if args.reset and not args.yes:
        print("[ERROR] --reset 会删除同名企业的全部数据，请同时加 --yes 确认", file=sys.stderr)
        return 1

    result = seed(
        company=args.company,
        admin_email=args.admin_email,
        password=args.password,
        days=args.days,
        reset=args.reset,
        database_url=args.database_url,
    )
    if result.get("skipped"):
        print(f"[SKIP] {result['reason']}")
        return 0

    print("[OK] 模拟企业数据已生成")
    print(f"     企业: {result['company']} (tenant_id={result['tenant_id']})")
    print(f"     管理员: {result['admin_email']} / {result['password']}")
    print(f"     成员: {result['employees']} 人 · 部门: {result['departments']} 个")
    print(f"     知识库: {result['knowledge_bases']} 个 · 文档: {result['documents']} 篇 "
          f"· 分块: {result['chunks']} 个")
    print(f"     问答: {result['qa_pairs']} 组 · Agent 运行: {result['agent_runs']} 条")
    print(f"     数据库知识源: {result['datasource']} ({result['sqlite_path']})")
    print(f"     员工统一密码: {DEMO_PASSWORD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
