# -*- coding: utf-8 -*-
"""RAG 相关性分数统计：相关 / 无关 / 部分重合 / 语义改写问题的各路信号对比。

直接调用 app.rag.retrieve() 与向量层，输出每问题的逐命中指标，
为可配置相关性门控的阈值选择提供数据依据（demo 哈希 Embedding 环境）。
"""
import os
import sys

os.environ["DATABASE_URL"] = "sqlite:///./rag_stats.db"
os.environ["DEPLOYMENT_MODE"] = "saas"
os.environ["ENV"] = "dev"
os.environ["TASK_DISPATCH"] = "inline"
os.environ["EMBEDDING_PROVIDER"] = "demo"
os.environ["VECTOR_BACKEND"] = "memory"
os.environ["STORAGE_BACKEND"] = "local"
os.environ["LOCAL_STORAGE_DIR"] = "./data/stats_files"

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db import registry  # noqa: F401
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.llm import embed_texts
from app.main import create_app
from app.rag import retrieve, tokenize
from app.vector import get_vector_store
from kbtest_common import generate_test_files

Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

app = create_app()
with TestClient(app) as c:
    token = c.post("/api/auth/register", json={
        "company_name": "统计企业", "email": "stats@t.com", "password": "password123"}).json()["access_token"]
    kb = c.post("/api/kb", json={"name": "语料库"}, headers={"Authorization": f"Bearer {token}"}).json()["id"]
    files = generate_test_files()
    for ext in ("md", "txt", "docx", "pdf", "xlsx", "csv", "pptx"):
        with open(files[ext], "rb") as f:
            r = c.post(f"/api/kb/{kb}/documents", files={"file": (os.path.basename(files[ext]), f.read())},
                       headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 201 and r.json()["status"] == "completed", r.text[:200]

db = SessionLocal()

# (类别, 问题, 期望)
QUERIES = [
    ("相关", "年假有多少天？", "pass"),
    ("相关", "员工的带薪年假制度是怎样规定的？", "pass"),
    ("相关", "年假假期天数政策", "pass"),
    ("相关", "出差报销单要在多少天内提交？", "pass"),
    ("相关", "公司办公时间是什么时候？", "pass"),
    ("相关", "星云平台的版本号是多少？", "pass"),
    ("相关", "星云平台的技术支持热线电话是什么？", "pass"),
    ("相关", "2026年华东区域的销售目标是多少？", "pass"),
    ("相关", "员工密码多少天必须更换一次？", "pass"),
    ("相关", "研发部2026年的预算金额是多少？", "pass"),
    ("相关", "客户华信集团的联系人是哪位？", "pass"),
    ("相关", "公司是哪一年成立的？", "pass"),
    ("无关", "量子计算纠错的最新学术进展是什么？", "reject"),
    ("无关", "今天本地天气如何？适合穿什么衣服？", "reject"),
    ("无关", "附近有什么好吃的川菜餐厅推荐？", "reject"),
    ("无关", "股票大盘今天涨了多少点？", "reject"),
    ("部分重合无关", "年假期间可以去哪里旅游？", "reject"),
    ("部分重合无关", "密码学的发展历史是怎样的？", "reject"),
    ("部分重合无关", "报销发票抬头应该怎么写？", "reject"),
    ("部分重合无关", "购买星云平台需要准备哪些硬件设备？", "reject"),
    ("语义改写", "新员工入职满一年后可以享受什么假期？", "pass"),
    ("语义改写", "每年可以休几天假？", "pass"),
    ("语义改写", "出差后钱怎么退回来？", "pass"),
]

settings = get_settings()
print(f"=== 检索分数统计（demo 哈希 Embedding / 内存向量，语料 7 文档） ===")
print(f"{'类别':<6} {'问题':<22} {'期望':<6} | 最优命中指标: coverage  vector  rrf  final | 判定")
rows_out = []
for cat, q, expect in QUERIES:
    # 向量层原始余弦
    vec = embed_texts([q])[0]
    vhits = get_vector_store().search(vec, tenant_id=1, kb_ids=[kb], top_k=8)
    vec_cos = {h.chunk_id: h.score for h in vhits}
    # 全流水线
    hits = retrieve(db, tenant_id=1, kb_ids=[kb], query=q)
    terms = tokenize(q)
    best = {"coverage": 0.0, "vector": 0.0, "rrf": 0.0, "final": 0.0}
    per_hit = []
    for h in hits:
        coverage = sum(1 for t in terms if t in h.content) / len(terms) if terms else 0.0
        v = vec_cos.get(h.chunk_id, 0.0)
        per_hit.append((h.doc_title[:10], round(coverage, 3), round(v, 4), round(h.meta.get("rrf", 0), 4), h.score))
        best["coverage"] = max(best["coverage"], coverage)
        best["vector"] = max(best["vector"], v)
        best["rrf"] = max(best["rrf"], h.meta.get("rrf", 0))
        best["final"] = max(best["final"], h.score)
    n_hits = len(hits)
    rows_out.append((cat, q, expect, best, per_hit, n_hits, terms))
    print(f"{cat:<6} {q:<22} {expect:<6} | cov={best['coverage']:.3f} vec={best['vector']:.4f} "
          f"rrf={best['rrf']:.4f} final={best['final']:.3f} hits={n_hits}")

print("\n=== 逐命中明细（前 3 命中） ===")
for cat, q, expect, best, per_hit, n_hits, terms in rows_out:
    print(f"\n[{cat}] {q}  terms={terms[:8]}")
    for row in per_hit[:3]:
        print(f"    {row[0]:<12} cov={row[1]:.3f} vec={row[2]:.4f} rrf={row[3]:.4f} final={row[4]:.3f}")

# 汇总：不同阈值下的判定矩阵
print("\n=== 阈值判定矩阵（coverage>=C 或 vector>=V 视为相关） ===")
grid_c = [0.1, 0.15, 0.2, 0.25, 0.3, 0.34, 0.4, 0.5]
grid_v = [0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3]
print("C\\V  " + " ".join(f"{v:>5}" for v in grid_v))
for cv in grid_c:
    line = []
    for vv in grid_v:
        wrong = 0
        for cat, q, expect, best, *_ in rows_out:
            accepted = best["coverage"] >= cv or best["vector"] >= vv
            if (expect == "pass" and not accepted) or (expect == "reject" and accepted):
                wrong += 1
        line.append(f"{wrong:>5}")
    print(f"{cv:<4} " + " ".join(line))
print("（数值 = 误判问题数，0 为完美）")
db.close()
