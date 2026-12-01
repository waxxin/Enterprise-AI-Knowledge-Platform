# -*- coding: utf-8 -*-
import json
import sqlite3

import httpx

BASE = "http://127.0.0.1:8001/api"
c = httpx.Client(timeout=30)
r = c.post(f"{BASE}/auth/register", json={"company_name": "探针企业2", "email": "probe2@xy.com",
                                          "password": "password123"})
t = r.json()["access_token"]
print("me:", json.dumps(c.get(f"{BASE}/auth/me", headers={"Authorization": "Bearer " + t}).json(),
                        ensure_ascii=False)[:200])
conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
print([r0[0] for r0 in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()])
print(conn.execute("SELECT id, title, filename, status FROM documents ORDER BY id").fetchall())
conn.close()
