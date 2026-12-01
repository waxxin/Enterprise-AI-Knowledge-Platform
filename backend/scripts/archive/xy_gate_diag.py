# -*- coding: utf-8 -*-
"""离线归因：Q18/Q19/Q01/Q12/Q15 为什么放行/排序不佳。

只读 verify_xy.db 的 Chunk，复现门控逻辑（coverage + demo 余弦），量化各 Chunk 证据分。
"""
import math
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, "scripts")
from app.rag import tokenize  # noqa: E402
from app.llm import _demo_vector  # noqa: E402

conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
chunks = conn.execute(
    "SELECT c.id, d.title, c.content FROM chunks c JOIN documents d ON c.document_id=d.id "
    "ORDER BY c.id").fetchall()
conn.close()

QUERIES = {
    "Q18(签证)": "员工年假期间出国旅游需要办理什么签证？",
    "Q19(股票代码)": "公司今年的股票代码是什么？",
    "Q01(工作时间)": "员工标准工作时间是什么？",
    "Q12(A类客户)": "A类客户的定义是什么？",
    "Q15(办公用品预算)": "员工每月办公用品预算是多少？",
    "删除后Q15": "员工每月办公用品预算是多少？",
}

print(f"chunks 总数={len(chunks)}")
for label, q in QUERIES.items():
    terms = tokenize(q)
    qv = _demo_vector(q)
    scored = []
    for cid, title, content in chunks:
        cov = sum(1 for t in terms if t in content) / len(terms)
        matched = [t for t in terms if t in content]
        cv = _demo_vector(content)
        cos = sum(a * b for a, b in zip(qv, cv))
        scored.append((cov, cos, cid, title, matched))
    scored.sort(key=lambda x: -(x[0] + x[1]))
    print(f"\n== {label}  terms={terms[:12]}")
    for cov, cos, cid, title, matched in scored[:5]:
        gate = "PASS-GATE" if (cov >= 0.12 or cos >= 0.30) else "rejected"
        print(f"  chunk={cid} cov={cov:.3f} cos={cos:.4f} [{gate}] 命中词={matched} <<{title[:20]}>>")
