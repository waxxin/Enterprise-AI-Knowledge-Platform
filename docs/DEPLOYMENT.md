# 部署与运维手册

适用版本：v0.1（阶段八交付）。覆盖 SaaS 多租户与私有化独立部署两种形态，
包含升级/回滚、备份恢复、验收与故障排查。

## 1. 架构与端口

```
浏览器 ──HTTPS──> Nginx(frontend:80) ──/api──> FastAPI(backend:8000)
                                                  │
                        ┌─────────────────────────┼──────────────────────────┐
                        ▼                         ▼                          ▼
                 PostgreSQL 16              Redis 7（Celery broker）    MinIO（文档对象）
                        │                         │                          │
                        └──────────────► Celery Worker（解析/分块/向量化）◄──┘
                                                  │
                                                  ▼
                                         Qdrant（向量库，可选降级）
```

| 组件 | 容器端口 | 是否对外 | 说明 |
|---|---|---|---|
| frontend (Nginx) | 80 | 是（SaaS 80 / 私有化 8080） | 静态资源 + `/api` 反向代理 |
| backend | 8000 | 否 | 仅在 Compose 内网暴露，经 Nginx 访问 |
| postgres | 5432 | 否 | 业务数据 |
| redis | 6379 | 否 | Celery broker |
| qdrant | 6333 | 否 | 向量检索 |
| minio | 9000/9001 | 否 | 文件存储（9001 为控制台） |

## 2. 环境要求

- Docker Engine 24+ 与 Compose v2（`docker compose version` 可用）
- 最低 4 vCPU / 8 GB 内存 / 100 GB 磁盘；向量与文档量较大时按 8C16G 起步
- 已解析域名与 TLS 证书（生产必须 HTTPS）
- 服务器可访问所配置的模型服务；私有化离线部署需自备模型网关

## 3. 配置

```bash
cp .env.saas.example .env.saas          # SaaS
cp .env.private.example .env.private    # 私有化
```

生产必须核对：

| 变量 | 生产要求 |
|---|---|
| `SECRET_KEY` | 长随机串（`openssl rand -hex 32`），泄漏需立即轮换并重登所有用户 |
| `ENV` | `prod`（缺失 SECRET_KEY 时启动即报错） |
| `LLM_PROVIDER` / `EMBEDDING_PROVIDER` | `openai_compatible`，**禁止 demo** |
| `SSRF_ALLOW_PRIVATE` | `false`（仅内网数据源场景评估后放开） |
| `POSTGRES_PASSWORD` / `MINIO_SECRET_KEY` | 强口令，不使用示例默认值 |
| `LLM_API_KEY` 等 | 仅存服务端 `.env`，禁止进入前端构建产物或镜像层 |

其他常用项：`RETRIEVAL_*`（召回数量）、`MAX_UPLOAD_MB`、`DATASOURCE_MAX_ROWS`、
`AGENT_MAX_STEPS`、`ACCESS_TOKEN_EXPIRE_MINUTES`。

## 4. 部署

### 4.1 SaaS 多租户

```bash
docker compose --env-file .env.saas -f compose.saas.yaml up -d --build
docker compose --env-file .env.saas -f compose.saas.yaml ps
curl -fsS http://127.0.0.1/api/health
```

后端容器启动时自动执行 `alembic upgrade head`。访问 `http://<服务器>/`，
注册首个企业即完成初始化（SaaS 允许自助注册）。

### 4.2 私有化独立部署

```bash
docker compose --env-file .env.private -f compose.private.yaml up -d --build
```

首次访问 `http://<服务器>:8080/` 进入初始化向导（`POST /api/system/init`），
创建唯一企业与管理员；初始化完成后该接口返回 409，公开注册按部署模式关闭。

### 4.3 反向代理与 HTTPS

Compose 内的 Nginx 已处理 SPA 回退与 SSE；如需在宿主机再加一层入口，
务必保留以下配置（否则流式回答会整段返回或超时）：

```nginx
location /api/ {
    proxy_pass http://127.0.0.1:80;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 300s;
    client_max_body_size 60m;
}
```

TLS 建议在宿主机入口终止，容器内保持 HTTP；证书可用 certbot 自动续期。

## 5. 升级与回滚

升级（建议维护窗口）：

```bash
# 1) 备份（必须）
docker compose exec postgres pg_dump -U ekmp -Fc ekmp > backup-$(date +%F).dump
python backend/scripts/backup.py backup --output backups/$(date +%F-%H%M)

# 2) 拉取代码并重建镜像
docker compose --env-file .env.saas -f compose.saas.yaml build
docker compose --env-file .env.saas -f compose.saas.yaml up -d

# 3) 验证
curl -fsS http://127.0.0.1/api/health
```

回滚：

1. 代码/镜像回退到上个版本 tag，`up -d`；
2. 若新版本已执行破坏性迁移：恢复升级前备份（见第 6 节），再启动旧版本；
3. `alembic downgrade -1` 仅适用于已确认可逆的迁移，生产操作前必须在预发演练。

注意：后端启动会自动 `alembic upgrade head`，因此旧版本回滚前必须先把数据库
恢复到旧版本可识别的状态（恢复备份最稳妥）。

## 6. 备份与恢复

### 6.1 应用备份脚本

```bash
cd backend
python scripts/backup.py backup --output backups/2026-11-12-1200
python scripts/backup.py verify backups/2026-11-12-1200
python scripts/backup.py restore backups/2026-11-12-1200 --force
```

- SQLite：在线备份 API，运行中也能得到一致快照
- PostgreSQL：调用 `pg_dump -Fc`（机器需装客户端；容器内可用 `docker compose exec postgres pg_dump ...`）
- 本地文件存储：打包为 `files.tar.gz`；MinIO 会拒绝并打印 `mc mirror` 命令（避免静默漏备）
- `manifest.json` 记录版本、时间、alembic revision、核心表行数与 SHA-256
- 恢复前自动校验 SHA-256；覆盖 SQLite 前保留 `.pre-restore-*.bak`

### 6.2 MinIO 与向量库

```bash
mc alias set ekmp http://<minio>:9000 <ACCESS_KEY> <SECRET_KEY>
mc mirror --overwrite ekmp/ekmp-files backups/minio-$(date +%F)/
```

Qdrant 数据可由 `qdrantdata_*` 卷快照恢复；若不恢复，可在恢复数据库后触发
文档重试重建向量（管理端逐篇重试，或后续提供批量重建脚本）。

### 6.3 计划任务示例

```cron
# 每天 02:00 备份，保留 14 天
0 2 * * * cd /opt/ekmp/backend && /usr/bin/python scripts/backup.py backup --output /opt/backups/$(date +\%F) >> /var/log/ekmp-backup.log 2>&1
0 3 * * * find /opt/backups -maxdepth 1 -type d -mtime +14 -exec rm -rf {} \;
```

建议每季度做一次恢复演练（恢复到独立环境并跑验收脚本）。

## 7. 健康检查与监控

- `GET /api/health`：数据库连通性与 redis 状态（redis down 不阻断主流程，但异步任务会退化为本地执行）
- 容器健康检查已内置（backend/frontend/postgres/redis/qdrant/minio）
- 关键日志：`docker compose logs -f backend`、`... worker`、`... frontend`
- 建议监控：5xx 比例、P95 响应时间、Celery 队列积压、磁盘（PG/MinIO）、
  模型调用失败率、SSE 中断率

## 8. 验收

### 8.1 自动化全链路验收

```bash
cd backend
python scripts/acceptance.py          # 临时环境 + 真实服务，11 项检查
```

覆盖：健康检查、实例配置、注册、文档解析、流式问答引用、数据库知识源脱敏与只读、
Agent 工具开放与 SSE 轨迹、运营分析、审计日志、成员 403、备份/校验/恢复。
全部通过输出 `ACCEPTANCE_OK`。

### 8.2 演示数据

```bash
cd backend
python scripts/seed_demo.py           # 幂等：企业已存在则跳过
python scripts/seed_demo.py --reset --yes   # 重建（会删除同名企业数据）
```

默认企业「星云科技（演示）」，管理员 `demo.admin@example.com / Demo@12345`，
员工统一密码 `Demo@12345`。文档真实入库，问答与运行记录按分布生成并标注演示数据。

### 8.3 手工验收清单

- [ ] 注册/登录/工作空间切换；错误密码提示不泄漏账号是否存在
- [ ] 上传 PDF/Word/TXT，解析状态变为 completed，分块数 > 0
- [ ] 问答流式输出、引用可展开、停止生成保留部分内容、点赞/点踩生效
- [ ] 撤销知识库授权后，成员再次提问返回 403
- [ ] 知识源连通性测试；SQL 写操作被拒绝；邮箱/手机号脱敏
- [ ] 开启「Agent 工具」后运行 Agent，轨迹与回答一致；未开启时工具不可见
- [ ] 运营分析指标与问答行为一致；审计日志含失败记录
- [ ] 备份 → 修改数据 → 恢复 → 数据回滚正确
- [ ] 移动端窄屏可用（侧栏折叠、消息气泡不溢出）

## 9. 安全清单

- [ ] `SECRET_KEY` 已更换且仅运维持有；`.env` 权限 600
- [ ] 全站 HTTPS；仅开放 80/443（私有化可仅内网）
- [ ] PostgreSQL/MinIO/Redis/Qdrant 不对公网暴露；使用强口令
- [ ] 知识源数据库使用**只读最小权限账号**（SQL 白名单只是第二道防线）
- [ ] `SSRF_ALLOW_PRIVATE=false`；如需内网 API，改为出站代理 + 主机白名单
- [ ] 模型 Key 不进入前端、不写入镜像、不打印日志
- [ ] 定期审计：`/audit` 页面检查失败操作与异常 IP
- [ ] 备份文件加密存储并异地保留；恢复演练记录留档

## 10. 故障排查

| 现象 | 排查 |
|---|---|
| 后端启动失败 `生产环境必须配置 SECRET_KEY` | `.env` 未生效或 ENV=prod 但未设 SECRET_KEY |
| 迁移失败 | 查看 `docker compose logs backend`；确认数据库可达、迁移脚本未冲突；恢复备份后再试 |
| 502/504 | backend 未就绪或健康检查失败；`docker compose ps`、`logs backend` |
| 流式回答一次性返回 | 反向代理开启了缓冲：设置 `proxy_buffering off` 并增大读超时 |
| 上传 413 | Nginx `client_max_body_size` 与 `MAX_UPLOAD_MB` 不一致 |
| 文档一直 processing | worker 未启动或 Redis 不通；`TASK_DISPATCH=auto` 时会退化为本地执行，检查 backend 日志 |
| 检索结果差 | 确认向量后端正常（Qdrant 不通会降级为关键词检索）；检查分块与 Embedding 模型 |
| 知识源连接测试失败 | 网络/白名单/账号权限；错误信息已脱敏，查看 `data_source_runs` |
| API 知识源被 SSRF 拦截 | 目标为私网/环回/云元数据域名，或 DNS 解析失败（离线环境常见） |
| 审计日志为空 | 只有敏感操作（知识源、Agent、删除）会记录；登录目前不记录 |

## 11. 容量与性能建议

- 文档量 10 万级以上：PostgreSQL 增加 `chunks` 表索引与全文检索，替换关键词 `LIKE` 召回
- 并发问答高：为 backend 增加副本（无状态 JWT），前置负载均衡；Celery worker 独立扩容
- 向量检索：Qdrant 独立磁盘与内存配额；集合维度必须与 Embedding 模型一致（改模型需重建向量）
- 备份窗口：PG 使用 `pg_dump -Fc` 会占用 I/O，建议低峰执行；超大库考虑物理备份/流复制
- 日志保留：应用日志建议 30 天；审计日志按合规要求保留（默认永久，可在后续版本增加归档策略）

## 12. 已知边界

- 登录/登出未写入审计日志；无 Token 黑名单（无状态 JWT，登出仅前端清除）
- 密码重置依赖人工/后续邮件通道
- Qdrant/MinIO 备份未内置在脚本中（按第 6.2 节执行）
- 多 Agent 编排、工具调用人工审批未实现
- Compose 文件在本仓库未做 Docker 真机运行验证（本机无 Docker），首次部署请按第 8.3 节逐项验收
