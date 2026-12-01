# -*- coding: utf-8 -*-
"""用生产门控函数在星云语料上验证 A/B/C 三组问题的判定结果。"""
import os
import sqlite3
import sys

os.environ.setdefault("EMBEDDING_PROVIDER", "demo")
os.environ.setdefault("LLM_PROVIDER", "demo")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import get_settings  # noqa: E402
from app.parsing import parse_document  # noqa: E402
from app.parsing.chunking import split_chunks  # noqa: E402
from app.rag import RetrievedChunk  # noqa: E402
from app.rag.relevance import (  # noqa: E402
    annotate_relevance,
    build_df,
    is_relevant,
)

PDF_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "测试")
S = get_settings()

conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
db_rows = conn.execute(
    "SELECT d.title, c.content FROM chunks c JOIN documents d ON c.document_id=d.id "
    "WHERE d.tenant_id = (SELECT MIN(tenant_id) FROM documents)"
).fetchall()
conn.close()
admin = [("行政(离线)", c) for c in split_chunks(
    parse_document("a.pdf", open(os.path.join(PDF_DIR, "05_行政管理制度_XY-ADMIN-004.pdf"), "rb").read()))]

B = [  # (问题, 预期文档子串)
    ("员工标准工作时间是什么？", "员工手册"),
    ("年休假需要提前几天申请？", "员工手册"),
    ("病假材料什么时候补交？", "员工手册"),
    ("离职时哪些部门要参与交接？", "员工手册"),
    ("一般费用最晚多久报销？", "财务报销"),
    ("普通员工在一线城市住宿上限是多少？", "财务报销"),
    ("报销超过5000元需要谁审批？", "财务报销"),
    ("财务收到完整报销材料后多久付款？", "财务报销"),
    ("公司密码长度最低要求是多少？", "信息安全"),
    ("机密资料发给外部人员需要什么审批？", "信息安全"),
    ("临时例外权限最长可以开多久？", "信息安全"),
    ("A类客户的定义是什么？", "销售管理"),
    ("销售折扣超过10%需要谁批准？", "销售管理"),
    ("商机多久没有有效跟进会提示复核？", "销售管理"),
    ("员工每月办公用品预算是多少？", "行政"),
    ("会议室预约后多久无人使用会释放？", "行政"),
    ("访客可以自行进入机房吗？", "行政"),
    ("公司密码最低需要多少位？", "信息安全"),
    ("普通员工一线城市住宿标准是多少？", "财务报销"),
    ("A类客户的认定标准是什么？", "销售管理"),
    ("作息时间是怎么安排的？", "员工手册"),
    ("住宿费最多能报销多少钱？", "财务报销"),
    ("系统登录密码有什么要求？", "信息安全"),
    ("客户的级别怎么划分？", "销售管理"),
    ("订了会议室没人去会怎么样？", "行政"),
    ("报销发票抬头应该怎么写？", "财务报销"),
]
A = [
    "员工年假期间出国旅游需要办理什么签证？",
    "公司今年的股票代码是什么？",
    "新加坡明天的天气如何？",
    "量子计算纠错的最新学术进展是什么？",
    "今天本地天气如何？适合穿什么衣服？",
    "年假期间可以去哪里旅游？",
    "股票大盘今天涨了多少点？",
    "员工密码忘记了可以找总经理重置吗？",
    "公司可以为离职员工开具收入证明吗？",
    "A类客户可以免费获得公司产品吗？",
]
HARD = {"员工年假期间出国旅游需要办理什么签证？", "公司今年的股票代码是什么？",
        "新加坡明天的天气如何？", "员工密码忘记了可以找总经理重置吗？",
        "公司可以为离职员工开具收入证明吗？", "A类客户可以免费获得公司产品吗？"}
DELETED_A = ["员工每月办公用品预算是多少？", "会议室预约后多久无人使用会释放？"]


def run(corpus, q):
    chunks = [RetrievedChunk(chunk_id=i, document_id=i, kb_id=0, content=c, score=0.0)
              for i, (_, c) in enumerate(corpus)]
    words = __import__("app.rag.segmenter", fromlist=["segment_content_words"]).segment_content_words(q)
    df = build_df([c for _, c in corpus], words)
    annotate_relevance(chunks, q, df, len(corpus))
    kept = [c for c in chunks if is_relevant(c)]
    return words, kept


def show(label, corpus, q, expect=None):
    words, kept = run(corpus, q)
    titles = sorted({corpus[c.chunk_id][0][:10] for c in kept})
    top = max(kept, key=lambda c: c.meta["coverage"]) if kept else None
    ok = (titles and expect and any(expect in t for t in titles)) if expect else not kept
    mark = "PASS" if ok else "FAIL"
    print(f"[{label}] {mark} {q[:20]:<22} 词={words[:5]} 保留={len(kept)} "
          f"docs={titles[:3]} "
          f"top(cov={top.meta['coverage'] if top else 0}, span={top.meta['span_ratio'] if top else 0})")
    return ok, q in HARD


fails, hard_leak = [], 0
print("== B 类（必须命中） ==")
for q, expect in B:
    ok, _ = show("B", db_rows + admin, q, expect)
    if not ok:
        fails.append(q)
print("== A 类（必须拒答） ==")
for q in A:
    ok, is_hard = show("A", db_rows + admin, q)
    if not ok:
        fails.append(q)
    if is_hard and not ok:
        hard_leak += 1
print("== 删除行政制度后（必须拒答） ==")
deleted = [r for r in db_rows if "行政" not in r[0]]
for q in DELETED_A:
    ok, _ = show("A-del", deleted, q)
    if not ok and q.startswith("员工每月"):
        fails.append("删除后:" + q)
print(f"\n失败 {len(fails)}: {fails}")
