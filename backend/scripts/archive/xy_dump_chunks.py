# -*- coding: utf-8 -*-
import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
rows = conn.execute(
    "SELECT d.title, c.content FROM chunks c JOIN documents d ON c.document_id=d.id "
    "WHERE d.tenant_id=1 AND (d.title LIKE '%销售%' OR d.title LIKE '%财务%') ORDER BY c.id"
).fetchall()
for t, c in rows:
    print("=" * 20, t, "=" * 20)
    print(c)
conn.close()

from app.parsing import parse_document  # noqa: E402
from app.parsing.chunking import split_chunks  # noqa: E402

data = open(os.path.join(os.path.dirname(__file__), "..", "..", "测试",
                         "05_行政管理制度_XY-ADMIN-004.pdf"), "rb").read()
text = parse_document("admin.pdf", data)
for i, ch in enumerate(split_chunks(text)):
    print("=" * 20, f"行政chunk{i}", "=" * 20)
    print(ch)
