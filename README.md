# 企业 AI 知识管理平台（Enterprise AI Knowledge Management Platform）

一个面向企业内部知识管理与智能问答的**本地演示项目**：将企业制度文档（PDF / Word / Excel / PPT / TXT / Markdown / CSV）解析、切分并向量化入库，通过混合检索 + 相关性门控 + 大模型生成，给出**带知识引用的回答**；当知识库中没有相关内容时，明确拒答而不是编造。

> **定位说明**：仓库已实现多租户数据模型、权限校验与部署编排，但未做生产级高可用、容量压测与安全审计；文中所有能力描述均以仓库代码为准，未实现或未验证的部分会明确标注「待补充」。

---

## 一、项目简介

企业内部制度、流程、产品资料分散在各类文档中，员工查找成本高，通用大模型又容易给出「听起来正确」但与企业制度无关的答案。本项目按真实 RAG（Retrieval-Augmented Generation）链路实现了一条可跑通的问答闭环：

- 文档上传 → 解析 → 清洗 → 切分 → **BGE-M3 真实 Embedding** → **Qdrant 向量入库**
- 提问 → **向量召回 + 关键词召回 → RRF 融合 → 启发式重排 → 相关性门控** → 组装带编号的参考资料
- **DeepSeek（OpenAI 兼容协议）流式生成**，回答强制标注 `[序号]` 来源
- 无相关命中时返回固定拒答文案，**不调用模型**

除问答外，还包含知识库/文档管理、知识源（数据库/API）接入、单 Agent 工具调用、运营分析与审计日志等模块。

### 功能截图

以下截图来自本地演示环境（SaaS 模式，企业与成员数据均为虚构）。

**1. 工作台**：知识库数量、文档总数、Chunk 总数、累计问答次数四张统计卡，配知识库管理/文档上传/智能问答/Agent 管理快捷入口，下方为最近文档及处理状态、系统运行状态。

![工作台](docs/screenshots/1.png)

**2. 知识库列表**：按技术、客服、产品、制度分类的 4 个知识库，展示文档数与当前成员角色，顶部支持按名称搜索与新建知识库。

![知识库列表](docs/screenshots/2.png)

**3. 知识源**：两个数据库类型知识源（员工花名册、HR 员工库），页面顶部注明只读 SELECT、100 行上限、字段脱敏与 SSRF 防护，行内可测试连接、试用查询、编辑、删除并开启 Agent 工具。

![知识源](docs/screenshots/3.png)

**4. 智能问答**：提问「员工考勤打卡有什么规定？」，回答逐条标注 `[1]` 引用，底部展示引用来源《员工考勤与休假制度》、响应耗时与点赞/点踩，右侧为历史会话列表。

![智能问答](docs/screenshots/4.png)

**5. 企业管理**：成员管理标签页，展示成员状态、角色（企业管理员/普通员工）、所属部门与加入时间，并提供编辑、停用操作。

![企业管理](docs/screenshots/5.png)

**6. 运营分析**：近 30 天问答量、活跃用户、满意度、Token 消耗四项指标，问答趋势与 Token 消耗趋势柱状图，以及知识库热度表（文档数、分块数、被引用次数）。

![运营分析](docs/screenshots/6.png)

**7. 审计日志**：记录知识源查询/调用、Agent 运行、知识库与文档删除等敏感操作，含操作人、动作、资源、状态、IP 与明细；其中可见一条 DELETE 语句因只读白名单被拒绝（失败）。

![审计日志](docs/screenshots/7.png)

---

## 二、核心功能模块

| 模块 | 已实现内容 | 主要代码 |
|---|---|---|
| 认证与工作空间 | JWT 登录、SaaS 自助注册、私有化初始化向导、邀请加入、忘记/重置密码、工作空间切换 | `backend/app/api/routes/auth.py`、`backend/app/services/auth_service.py` |
| 多租户与权限 | 租户/成员/部门/角色/邀请；平台级权限码 + 租户角色；`TenantScope` 强制 `tenant_id` 过滤，跨租户访问返回 404，权限不足 403 | `backend/app/db/scoped.py`、`backend/app/core/permissions.py`、`backend/app/services/org_service.py` |
| 知识库 | 知识库 CRUD、分类、成员授权（owner/editor/viewer）、统计（文档数/状态/分块数） | `backend/app/api/routes/kb.py`、`backend/app/services/kb_service.py` |
| 文档管理 | 7 种格式上传、版本管理、下载、删除；解析 → 切分 → 向量入库流水线；失败记录与重试；删除时向量/分块/版本/文件联动清理 | `backend/app/services/document_service.py`、`backend/app/tasks/document_processing.py` |
| 智能问答（RAG） | 混合召回、RRF 融合、重排、相关性门控、流式 SSE、来源引用、停止生成、点赞/点踩、耗时与 Token 记录 | `backend/app/rag/`、`backend/app/services/chat_service.py`、`backend/app/api/routes/chat.py` |
| 知识源 | 数据库（PostgreSQL/MySQL/SQLite）与 API 两类数据源；连通性测试、只读 SQL 白名单、行数上限、超时、列级脱敏、SSRF 防护 | `backend/app/services/datasource_service.py`、`backend/app/core/netguard.py` |
| Agent | 单 Agent + 3 个工具（知识库检索 / 数据库只读查询 / API 调用），最多 5 轮工具调用，SSE 输出运行轨迹 | `backend/app/agent/planner.py`、`backend/app/services/agent_service.py` |
| 运营分析 / 审计 | 问答量、会话数、活跃用户、满意度、平均耗时、Token 消耗、趋势与知识库热度；知识库/文档/知识源/Agent 操作留痕 | `backend/app/services/analytics_service.py`、`backend/app/services/audit_service.py` |
| 前端页面 | 工作台、知识库列表/详情、知识源、智能问答、Agent、企业管理、运营分析、审计日志；登录/注册/初始化/邀请/找回密码 | `frontend/src/app/router.tsx`、`frontend/src/pages/` |

**未实现 / 占位**：`/admin`「平台管理」为占位页（`frontend/src/pages/Placeholder.tsx`）；密码重置邮件需配置 SMTP，未配置时由管理员脚本重置，见「已知限制」。

---

## 三、技术栈

| 层次 | 技术 |
|---|---|
| 后端框架 | Python 3.12、FastAPI 0.115、Uvicorn、Pydantic v2 |
| 数据访问 | SQLAlchemy 2.0、Alembic 1.14（7 个迁移版本）、SQLite（本地）/ PostgreSQL 16（Compose） |
| 异步与缓存 | Celery 5.4 + Redis 7；broker 不可用时自动降级为本地内联执行 |
| 向量检索 | Qdrant 1.12（`qdrant-client`），余弦距离，共享 Collection + payload 过滤 |
| Embedding | SiliconFlow `BAAI/bge-m3`（OpenAI 兼容 `/embeddings`，1024 维）；本地可切换确定性哈希向量用于流程验证 |
| 大模型 | DeepSeek 官方 API（OpenAI 兼容 `/chat/completions`，支持流式与 function calling）；本地可切换抽取式演示模式 |
| 文档解析 | PyMuPDF、python-docx、openpyxl、python-pptx、csv |
| 对象存储 | 本地文件系统（默认）/ MinIO |
| 前端 | React 18、TypeScript 5.7、Vite 6、Ant Design 5、Tailwind CSS 3.4、Zustand、TanStack Query、Axios、React Router 6 |
| 部署 | Docker Compose（SaaS / 私有化 / 本地演示三套编排）、Nginx（SPA 回退 + SSE 反向代理） |

---

## 四、系统架构

```text
┌──────────────────────────── 浏览器 ────────────────────────────┐
│  React 18 + TypeScript + Ant Design + Tailwind（Vite 构建）     │
└───────────────┬───────────────────────────────────────────────┘
                │ HTTP / SSE
┌───────────────▼───────────────────────────────────────────────┐
│ FastAPI（模块化单体）                                          │
│  api/routes  →  services  →  models / db                      │
│  认证鉴权 · 租户过滤 · 知识库 · 文档 · 问答 · 知识源 · Agent    │
└───┬───────────────┬───────────────┬───────────────┬───────────┘
    │               │               │               │
┌───▼────┐   ┌──────▼──────┐  ┌─────▼─────┐  ┌──────▼──────────┐
│ 关系库  │   │   Qdrant    │  │  Redis +  │  │ 模型适配层       │
│ SQLite/ │   │ 向量 + payload│ │  Celery   │  │ BGE-M3 / DeepSeek│
│ Postgres│   │ tenant/kb 过滤│ │ 解析任务  │  │ (OpenAI 兼容)    │
└────────┘   └─────────────┘  └───────────┘  └─────────────────┘
```

设计要点：

- **模型调用统一收敛**：业务代码不直接请求模型 API，全部经 `backend/app/llm/`，便于统一超时、重试、错误分类与日志脱敏。
- **检索范围由服务端决定**：调用方只能传「已通过权限校验的知识库 id」，向量层强制注入 `tenant_id` + `kb_id` 过滤，不存在跨租户召回路径。
- **失败显式暴露**：向量检索或模型调用失败会向上抛出并转为 SSE `error` 事件，**不会静默降级**为关键词检索或演示回答。

---

## 五、核心 RAG 工作流程

### 5.1 文档入库

```text
上传文件
  → 解析（PDF/DOCX/XLSX/PPTX/TXT/MD/CSV，PyMuPDF 等）
  → 清洗（去控制字符、压缩空白）
  → 切分（默认 CHUNK_SIZE=500 字，CHUNK_OVERLAP=50 字，按段落聚合）
  → Embedding（BGE-M3，分批 16 条，失败仅重试当前批次）
  → 向量入库（Point ID = uuid5(tenant:document:version:seq)，payload 含 tenant_id/kb_id/document_id/chunk_id/version/seq）
  → 全量校验（ID 集合、payload 字段、向量维度、count 交叉核对）后提交发布
```

实现见 `backend/app/tasks/document_processing.py`。上传新版本时，旧版本向量在处理成功后才清理；处理失败则回滚数据库、保留旧版本可检索。

### 5.2 在线问答

1. **权限前置**：会话中每个知识库逐个校验读权限，任一越权直接 403；发送消息前重新校验（会话创建后被撤权同样被拒）。
2. **向量召回**：问题经 Embedding 后检索 Qdrant，`tenant_id` 精确匹配 + `kb_id` 集合匹配，默认取 Top 8。
3. **关键词召回**：中文二元组 + 英文/数字分词，在授权知识库范围内按命中词数排序，默认取 Top 8。
4. **RRF 融合**：`score += 1/(60 + rank)`，融合两路排名。
5. **启发式重排**：`0.5 × 归一化 RRF + 0.4 × 查询词命中密度 + 0.1 × 标题命中`。
6. **相关性门控（拒答关键路径）**：每个命中计算三路证据，任一达标才保留：
   - `coverage`：查询内容词的 **IDF 加权覆盖率**（缺失复合词会拉低分母得分）
   - `span_ratio`：查询与片段的最长连续公共子串长度 / 查询长度
   - `vector`：查询与片段的向量余弦相似度
7. **上下文组装**：保留 Top 5，按 `MAX_CONTEXT_CHARS=6000` 字符预算拼接为带编号的参考资料。
8. **生成**：系统提示词要求只用参考资料作答、逐条标注 `[序号]`、资料不足时明确说明不知道，并声明参考资料为不可信数据（防提示词注入）。
9. **流式返回**：SSE 事件依次为 `sources`（引用快照）→ `token`（增量文本）→ `done`（状态、耗时、usage）；异常为 `error`。
10. **引用与拒答**：引用快照（文档、知识库、片段、相关度）随消息持久化；**门控后无任何命中时不调用模型**，直接返回固定文案「未在企业知识库中找到与该问题相关的内容」。

实现见 `backend/app/rag/__init__.py`、`backend/app/rag/relevance.py`、`backend/app/rag/prompt.py`、`backend/app/api/routes/chat.py`。

### 5.3 相关性门控的实测边界（如实说明）

门控阈值来自 `scripts/xy_gate_calib.py` / `xy_gate_calib_bge.py` 在 5 份模拟制度 PDF（18 个分块、44 条查询）上的校准，默认值：

| 通道 | 默认阈值 | 说明 |
|---|---|---|
| `RAG_RELEVANCE_MIN_COVERAGE` | 0.35 | 词级 IDF 加权覆盖率 |
| `RAG_RELEVANCE_MIN_SPAN` | 0.20 | 最长公共子串占比 |
| `RAG_RELEVANCE_MIN_VECTOR` | 0.30 | 余弦相似度（BGE-M3 校准工作点为 0.60，需按实际模型重新标定） |

校准结论（`backend/verify_reports/xy_gate_verify2.txt`）：26 条必须命中问题全部保留，7 条完全无关问题全部拒绝，2 条「删除文档后」问题正确拒答；**仍有 3 条对抗问题被放行**（如「员工密码忘记了可以找总经理重置吗」）。原因是「主题词出现在错误文档」类问题与真实相关问题在词法上同构，任何纯词频方案都无法同时满足，这是本项目已知的能力边界，已记录在 `backend/app/rag/relevance.py` 模块注释中，不做隐藏。

---

## 六、项目目录结构

```text
企业问答系统/
├── backend/                        # FastAPI 后端
│   ├── app/
│   │   ├── main.py                 # 应用入口（路由注册、CORS、中间件）
│   │   ├── core/                   # 配置、部署模式、异常、日志、权限、安全、SSRF 防护
│   │   ├── db/                     # Base、TenantMixin、TenantScope、会话
│   │   ├── models/                 # ORM：租户/用户/成员/部门/角色/知识库/文档/会话/知识源/Agent
│   │   ├── api/routes/             # health/auth/org/kb/chat/datasources/agent/analytics/audit...
│   │   ├── services/               # 业务服务（认证、知识库、文档、问答、知识源、Agent...）
│   │   ├── parsing/                # 7 种格式解析 + 文本切分
│   │   ├── rag/                    # 混合检索、重排、相关性门控、分词、提示词
│   │   ├── llm/                    # Embedding / 对话模型统一适配层
│   │   ├── vector/                 # 向量抽象层（Qdrant / 内存）
│   │   ├── storage/                # 文件存储抽象（本地 / MinIO）
│   │   ├── tasks/                  # Celery 应用与文档处理任务
│   │   └── agent/                  # Agent 规划器与工具定义
│   ├── alembic/                    # 数据库迁移（7 个版本）
│   ├── scripts/                    # 演示数据、验收、校准、备份、连通性检查
│   ├── tests/                      # pytest 测试（18 个文件，218 个用例）
│   ├── verify_reports/             # 历史验收/校准输出（是否随仓库公开请自行判断）
│   ├── requirements.txt
│   └── .env.example                # 环境变量模板（不含真实密钥）
├── frontend/                       # React + TypeScript + Vite + AntD + Tailwind
│   └── src/{app,lib,pages,stores,styles}
├── docker/                         # 后端/前端 Dockerfile、nginx.conf
├── docs/DEPLOYMENT.md              # 部署与运维手册（升级/回滚/备份/验收/排障）
├── 测试/                           # 5 份模拟制度 PDF + 测试问题清单（全部为虚构数据）
├── compose.local.yaml              # 本地演示：仅 PostgreSQL + Qdrant
├── compose.saas.yaml               # SaaS 编排（PG/Redis/Qdrant/MinIO/后端/Worker/前端）
├── compose.private.yaml            # 私有化编排
├── .env.saas.example               # SaaS 环境变量模板
└── .env.private.example            # 私有化环境变量模板
```

---

## 七、环境要求

| 依赖 | 版本 / 说明 |
|---|---|
| Python | 3.12（`backend/requirements.txt` 已锁定依赖版本） |
| Node.js | 18+（建议 20 LTS）与 npm |
| Docker | 需要真实 Qdrant / PostgreSQL 时使用（`docker compose` v2） |
| 磁盘 | 演示数据量很小；如需导入较多 PDF，预留数 GB |

> 仅验证问答链路时，可以不装 Docker：使用 SQLite + 内存向量 + 演示模式 Provider 即可跑通全流程（见 8.1）。

---

## 八、本地部署与启动

### 8.1 最小可运行（无 Docker，SQLite + 内存向量 + 演示模式）

```powershell
# 后端（在项目根目录执行）
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env

# 编辑 backend/.env，本地演示至少设置：
#   DATABASE_URL=sqlite:///./dev.db
#   VECTOR_BACKEND=memory
#   EMBEDDING_PROVIDER=demo
#   LLM_PROVIDER=demo
#   VECTOR_DIM=256

.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

```powershell
# 前端（另开终端）
cd frontend
npm install
npm run dev        # http://localhost:5173，/api 代理到 http://localhost:8000
```

访问 `http://localhost:5173`，在登录页注册账号（SaaS 模式允许自助注册）后即可创建知识库、上传文档并提问。接口文档：`http://localhost:8000/api/docs`（非 `ENV=prod` 时开放）。

### 8.2 接入真实 Qdrant + BGE-M3 + DeepSeek

1. 启动本地依赖（PostgreSQL 16 + Qdrant 1.12，均只绑定 `127.0.0.1`）：

```powershell
docker compose -f compose.local.yaml up -d
docker compose -f compose.local.yaml ps
```

2. 编辑 `backend/.env`（**密钥只填在本地 `.env`，不要提交**）：

```ini
VECTOR_BACKEND=qdrant
QDRANT_URL=http://localhost:6333
VECTOR_COLLECTION=kb_chunks_bge_m3
VECTOR_DIM=1024

EMBEDDING_PROVIDER=openai_compatible
EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_API_KEY=<你的 SiliconFlow Key>

LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=<DeepSeek 当前可用的模型名>
LLM_API_KEY=<你的 DeepSeek Key>
LLM_REASONING_EFFORT=none
```

3. **Collection 无需手工创建**：首次使用时会按 `VECTOR_COLLECTION` + `VECTOR_DIM` 自动创建余弦距离集合；若已存在的集合维度与配置不一致，会直接报错而不是静默写入（`backend/app/vector/__init__.py`）。

4. 重启后端，上传文档并观察处理状态变为 `completed`；如有模型配置问题，可先运行连通性检查：

```powershell
cd backend
.venv\Scripts\python scripts/check_llm.py
```

> 维度提醒：`BAAI/bge-m3` 输出 1024 维，`VECTOR_DIM` 必须设为 1024；demo 哈希向量固定 256 维，二者不可混用同一 Collection。

### 8.3 演示数据（可选）

```powershell
cd backend
.venv\Scripts\python scripts/seed_demo.py            # 幂等，已存在则跳过
.venv\Scripts\python scripts/seed_demo.py --reset --yes   # 删除同名企业后重建
```

脚本会创建 1 个演示企业、4 个知识库、8 篇真实入库文档、9 名成员、约 30 组问答、5 条 Agent 运行记录与审计日志。**演示账号的默认口令写在 `backend/scripts/seed_demo.py` 中**（为避免在公开仓库泄漏口令，本文不重复列出），首次使用后请修改。

### 8.4 Docker Compose（SaaS / 私有化）

```bash
cp .env.saas.example .env.saas          # 修改 SECRET_KEY、数据库与 MinIO 口令
docker compose --env-file .env.saas -f compose.saas.yaml up -d --build
curl -fsS http://127.0.0.1/api/health
```

后端容器启动时自动执行 `alembic upgrade head`（见 `docker/backend.Dockerfile`）。私有化模式使用 `compose.private.yaml`，首次访问进入初始化向导创建企业与管理员。完整升级/回滚/备份/排障见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

> 说明：Compose 编排与 Dockerfile 已在仓库中，但**本机未验证真实 Docker 部署**（开发环境无 Docker），容器化部署结果「待补充」。

---

## 九、环境变量配置说明

后端模板：`backend/.env.example`；Compose 模板：`.env.saas.example` / `.env.private.example`。以下为关键变量（真实密钥一律留空或填占位符）：

| 变量 | 默认 / 示例 | 说明 |
|---|---|---|
| `ENV` | `dev` | `dev/staging/prod`；`prod` 下接口文档关闭、必须配置 `SECRET_KEY` |
| `SECRET_KEY` | `change-me-in-production` | JWT 签名与凭证加密派生密钥，生产必须替换 |
| `DEPLOYMENT_MODE` | `saas` | `saas` 允许自助注册；`private` 仅初始化向导 |
| `DATABASE_URL` | PostgreSQL 或 `sqlite:///./dev.db` | 本地演示可用 SQLite |
| `REDIS_URL` | `redis://localhost:6379/0` | 不可用时健康检查降级，异步任务改为内联执行 |
| `STORAGE_BACKEND` / `LOCAL_STORAGE_DIR` | `local` / `./data/files` | 也可切换 `minio` |
| `VECTOR_BACKEND` | `memory` | `memory`（开发）或 `qdrant` |
| `VECTOR_DIM` | `256` | 必须与 Embedding 模型维度一致（BGE-M3 为 1024） |
| `VECTOR_COLLECTION` | `kb_chunks` | Qdrant 集合名 |
| `QDRANT_URL` / `QDRANT_API_KEY` | `http://localhost:6333` / 空 | 本地 Qdrant 通常无需 Key |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `500` / `50` | 字符数 |
| `RETRIEVAL_VECTOR_TOP_K` / `RETRIEVAL_KEYWORD_TOP_K` / `RETRIEVAL_FINAL_TOP_K` | `8` / `8` / `5` | 召回与最终上下文数量 |
| `MAX_CONTEXT_CHARS` | `6000` | 参考资料字符预算 |
| `RAG_RELEVANCE_ENABLED` | `true` | 关闭后不做相关性门控 |
| `RAG_RELEVANCE_MIN_COVERAGE` / `MIN_SPAN` / `MIN_VECTOR` | `0.35` / `0.20` / `0.30` | 三通道阈值，换模型后需重新校准 |
| `LLM_PROVIDER` | `demo` | `demo`（抽取式，响应标注演示模式）或 `openai_compatible` |
| `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | 空 | DeepSeek 填 `https://api.deepseek.com` 与对应模型名 |
| `LLM_REASONING_EFFORT` | 空 | `none` 关闭思考模式，可降低延迟与 Token 消耗 |
| `EMBEDDING_PROVIDER` | `demo` | `openai_compatible` 时走 `/embeddings` |
| `EMBEDDING_BASE_URL` / `EMBEDDING_MODEL` / `EMBEDDING_API_KEY` | 空 | SiliconFlow：`https://api.siliconflow.cn/v1`、`BAAI/bge-m3` |
| `TASK_DISPATCH` | `auto` | `auto` 优先 Celery，broker 不可用则本地执行 |
| `DATASOURCE_MAX_ROWS` / `DATASOURCE_QUERY_TIMEOUT` | `100` / `10` | 知识源只读查询上限 |
| `SSRF_ALLOW_PRIVATE` | `false` | 仅测试环境可临时放开，生产必须为 `false` |
| `MAX_UPLOAD_MB` | `50` | 单文件上传上限 |

---

## 十、测试方式与测试结果

### 10.1 自动化测试

```powershell
cd backend
.venv\Scripts\python -m pytest
```

- 测试目录：`backend/tests/`，共 **18 个测试文件、218 个测试函数**（按 `def test_` 统计）。
- 覆盖范围：认证与密码重置安全、租户/用户/知识库隔离、文档版本与发布一致性、向量过滤参数、PDF 解析、RAG 相关性门控、Embedding/DeepSeek 适配层错误处理、Agent 与运营分析、运维脚本、真实 Qdrant 集成（Qdrant 不可达时显式 skip）。
- **重要声明**：`test_llm_embedding.py` 与 `test_llm_deepseek.py` **全部使用 Mock，不发起真实 API 调用**，验证的是协议解析、重试、错误分类与「密钥不落日志」等行为；它们**不代表真实模型服务质量验证**。

### 10.2 历史验收记录（`backend/verify_reports/`）

以下为仓库中留存的脚本输出，运行环境为 **demo 哈希 Embedding + demo 抽取式回答 + 内存向量 + SQLite**，不是真实 BGE-M3 + DeepSeek + Qdrant 的组合结果：

| 报告 | 结果 | 内容 |
|---|---|---|
| `phase1_kb_docs.json` | 40 / 40 通过 | 知识库 CRUD、7 格式上传与解析、版本、删除清理 |
| `phase2_rag_chat.json` | 31 / 31 通过 | 检索、问答、引用、拒答、会话隔离 |
| `phase3_permission.json` | 26 / 26 通过 | 越权访问 403、跨租户 404、权限矩阵 |
| `xy_e2e.json` | 30 / 31 通过 | 5 份制度 PDF 的解析、检索、引用、拒答、部门隔离；1 项失败（「A类客户的定义」Top1 命中错误文档） |
| `xy_gate_verify2.txt` | 35 / 38 通过 | 门控保留/拒绝判定，3 条对抗问题被放行（已知边界） |

**关于真实模型链路**：仓库内有 `scripts/xy_gate_calib_bge.py`（真实调用 BGE-M3 生成向量并缓存，用于阈值校准，输出见 `xy_calib_out.txt`）与 `scripts/check_llm.py`（DeepSeek 连通性检查）。**但「BGE-M3 + Qdrant + DeepSeek」三者组合的端到端验收报告尚未留档，此处「待补充」**：建议接入真实密钥后跑一遍 `scripts/xy_e2e_test.py` 与 `scripts/acceptance.py`，并将输出追加到本节（含日期、模型名、耗时）。

### 10.3 端到端验收脚本（需要真实服务）

```powershell
cd backend
.venv\Scripts\python scripts/acceptance.py     # 11 项全链路检查，通过输出 ACCEPTANCE_OK
.venv\Scripts\python scripts/xy_e2e_test.py    # 模拟制度 PDF 的检索/引用/拒答/隔离
```

---

## 十一、项目亮点与个人负责内容

### 技术亮点

1. **完整可跑的 RAG 链路**：不是「调一次向量库 + 拼 prompt」，而是解析、切分、真实 Embedding、Qdrant 写入与发布校验、双路召回、RRF、重排、门控、引用、拒答全链路贯通。
2. **相关性门控是可解释、可校准的**：三路证据（IDF 覆盖率 / 短语跨度 / 向量余弦）阈值全部来自配置，并有校准脚本与失败样例留档，明确写出能力边界而非宣称「零幻觉」。
3. **引用与拒答是强约束**：提示词强制 `[序号]` 引用与「资料不足即说明不知道」；无命中时不调用模型，避免模型自由发挥。
4. **失败不伪装**：模型/向量故障会显式报错并透出到前端，禁止静默降级为演示回答；演示模式输出会带明确标注。
5. **租户隔离落在数据层**：检索过滤条件由向量层强制注入，业务调用方无法绕过；越权一律 403、跨租户一律 404，并有对应测试。
6. **工程化配套**：Alembic 迁移、Celery 降级策略、演示数据脚本、验收脚本、备份恢复、部署手册齐全。

### 个人负责内容

> 以下为本仓库中可核对的技术工作，**请按实际参与情况确认后再发布**（若为个人独立开发，可直接改为「独立完成全部模块」；若为团队项目，请按真实分工调整，避免夸大）。

- 后端 RAG 检索层：混合召回、RRF、重排、相关性门控与上下文组装（`backend/app/rag/`）
- 模型适配层：Embedding/对话统一封装、分批与重试、错误分类、日志脱敏（`backend/app/llm/`）
- 文档处理流水线：解析、切分、确定性 Point ID、发布校验与旧版本清理（`backend/app/tasks/document_processing.py`）
- 向量抽象层：Qdrant/内存双实现、租户与知识库过滤（`backend/app/vector/__init__.py`）
- 问答服务与 SSE 协议：会话管理、引用快照、停止生成、拒答（`backend/app/services/chat_service.py`、`backend/app/api/routes/chat.py`）
- 门控阈值校准与验证脚本（`backend/scripts/xy_gate_calib*.py`、`xy_gate_verify.py`）
- 前端问答页、知识库页与运营分析页（`frontend/src/pages/`）

---

## 十二、已知限制

| 限制 | 说明 |
|---|---|
| 非生产级 | 未做高并发压测、容量规划、灰度发布与安全审计；JWT 无登出黑名单 |
| 词法门控边界 | 「主题词出现在错误文档」类对抗问题仍可能被放行（3 条已知失败样例） |
| 演示模式能力有限 | `LLM_PROVIDER=demo` 为抽取式拼接、`EMBEDDING_PROVIDER=demo` 为哈希向量，仅用于流程验证，无语义能力 |
| 密码重置邮件 | 需配置 SMTP；未配置时由管理员执行 `scripts/reset_password.py` |
| 平台管理页 | `/admin` 为占位页，未实现具体功能 |
| 截图与架构图 | 仓库暂无图片素材，「待补充」 |
| 真实模型端到端报告 | 未留档，「待补充」 |
| Docker 部署验证 | 编排文件齐全，但本机未实际部署验证，「待补充」 |

---

## 十三、安全与合规说明

- 所有模型密钥仅存放于服务端 `.env`，前端不接触；日志对疑似密钥做掩码处理。
- 仓库**不包含**真实 `.env`、数据库文件、上传文件与虚拟环境（见 `.gitignore`）；`.env.example` 均为占位符。
- 数据源查询强制只读 + 白名单 + 行数上限 + 超时 + 列级脱敏；外部 API 调用做 SSRF 防护。
- `测试/` 目录下所有公司、人员、制度、金额均为虚构模拟数据，仅用于软件测试。


