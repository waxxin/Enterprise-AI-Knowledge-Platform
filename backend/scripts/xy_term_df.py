# -*- coding: utf-8 -*-
"""测量关键内容词在星云语料（单租户18 chunks，含/不含行政制度）中的 df。"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
rows = conn.execute(
    "SELECT d.title, c.content FROM chunks c JOIN documents d ON c.document_id=d.id "
    "WHERE d.tenant_id = (SELECT MIN(tenant_id) FROM documents)"
).fetchall()
conn.close()

from app.parsing import parse_document  # noqa: E402
from app.parsing.chunking import split_chunks  # noqa: E402

data = open(os.path.join(os.path.dirname(__file__), "..", "..", "测试",
                         "05_行政管理制度_XY-ADMIN-004.pdf"), "rb").read()
admin = [("行政(离线)", c) for c in split_chunks(parse_document("a.pdf", data))]

full = rows + admin
deleted = rows

TERMS = ["密码", "代码", "预算", "办公", "经理", "总经", "客户", "假期", "年假", "年休",
         "材料", "补交", "病假", "时间", "安排", "会议", "议室", "预约", "离职", "交接",
         "机密", "住宿", "报销", "释放", "签证", "股票", "发票", "单据", "访客", "机房",
         "用品", "旅游", "出差", "审批", "最低", "产品", "标准", "工作"]
n = len(full)
print(f"corpus full={len(full)} deleted={len(deleted)}")
print(f"{'term':<6}{'df_full':>8}{'df_del':>8}   所在文档")
for t in TERMS:
    docs_f = sorted({title[:12] for title, c in full if t in c})
    df_f = sum(1 for _, c in full if t in c)
    df_d = sum(1 for _, c in deleted if t in c)
    print(f"{t:<6}{df_f:>8}{df_d:>8}   {','.join(docs_f)[:60]}")
