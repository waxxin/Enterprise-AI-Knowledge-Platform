# -*- coding: utf-8 -*-
"""第一轮：知识库 CRUD、成员授权、7 种格式上传/解析/切片/Embedding/向量写入、删除联动。"""
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from kbtest_common import (BASE, auth, client, generate_test_files, invite_and_accept,
                           record, register, save_report, upload_doc)


def kb_stats(c, token, kb_id):
    r = c.get(f"{BASE}/kb/{kb_id}", headers=auth(token))
    return r.json().get("stats") if r.status_code == 200 else None


def main():
    c = client()
    files = generate_test_files()
    record("测试文档生成(7格式)", all(files.get(k) for k in ("md", "txt", "csv", "docx", "xlsx", "pptx", "pdf")),
           f"pdf中文={files.get('pdf_chinese')}, pdf提取自校验={files.get('pdf_extracted_ok')}")

    admin = register(c, "kb.admin@kbt.com", "KB测试企业A")
    b = invite_and_accept(c, admin, "kb.member@kbt.com", "成员B")
    editor = invite_and_accept(c, admin, "kb.editor@kbt.com", "编辑C")
    outsider = invite_and_accept(c, admin, "kb.outsider@kbt.com", "路人D")

    # ---- KB CRUD ----
    r = c.post(f"{BASE}/kb", json={"name": "人事制度库", "description": "公司制度", "category": "制度"},
               headers=auth(admin))
    record("创建知识库", r.status_code == 201, f"HTTP {r.status_code}")
    kb_hr = r.json()["id"]

    r = c.post(f"{BASE}/kb", json={"name": "产品知识库", "category": "产品"}, headers=auth(admin))
    kb_prod = r.json()["id"]
    r = c.post(f"{BASE}/kb", json={"name": "产品知识库"}, headers=auth(admin))
    record("重名知识库拒绝(409)", r.status_code == 409, f"HTTP {r.status_code} {r.json()['message']}")

    r = c.patch(f"{BASE}/kb/{kb_prod}", json={"description": "产品文档与资料"}, headers=auth(admin))
    record("编辑知识库", r.status_code == 200 and r.json()["description"] == "产品文档与资料",
           f"HTTP {r.status_code} {r.json()}")

    r = c.get(f"{BASE}/kb", headers=auth(admin))
    items = r.json()["items"]
    record("知识库列表", r.status_code == 200 and {i["name"] for i in items} == {"人事制度库", "产品知识库"},
           f"列表={[(i['name'], i['my_role']) for i in items]}")

    # ---- 成员授权 ----
    members_list = c.get(f"{BASE}/org/members", headers=auth(admin)).json()["items"]
    uid = {m["email"]: m["user_id"] for m in members_list}
    r = c.post(f"{BASE}/kb/{kb_prod}/members", json={"user_id": uid["kb.member@kbt.com"], "role": "viewer"},
               headers=auth(admin))
    record("添加viewer成员", r.status_code == 201, f"HTTP {r.status_code}")
    r = c.post(f"{BASE}/kb/{kb_prod}/members", json={"user_id": uid["kb.editor@kbt.com"], "role": "editor"},
               headers=auth(admin))
    record("添加editor成员", r.status_code == 201, f"HTTP {r.status_code}")

    r = c.get(f"{BASE}/kb", headers=auth(b))
    record("viewer列表仅见被授权库", {i["name"] for i in r.json()["items"]} == {"产品知识库"}
           and r.json()["items"][0]["my_role"] == "viewer",
           f"列表={[(i['name'], i['my_role']) for i in r.json()['items']]}")

    r = c.get(f"{BASE}/kb/{kb_prod}", headers=auth(b))
    record("viewer可读库详情", r.status_code == 200, f"HTTP {r.status_code}")
    r = c.patch(f"{BASE}/kb/{kb_prod}", json={"description": "越权修改"}, headers=auth(b))
    record("viewer编辑被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")
    r = upload_doc(c, b, kb_prod, files["md"])
    record("viewer上传被拒(403)", r.status_code == 403, f"HTTP {r.status_code} {r.json()['message']}")
    r = c.delete(f"{BASE}/kb/{kb_prod}", headers=auth(b))
    record("viewer删库被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")

    # editor 权限
    r = upload_doc(c, editor, kb_prod, files["md"])
    record("editor上传允许", r.status_code == 201, f"HTTP {r.status_code} {r.json() if r.status_code==201 else r.text}")
    if r.status_code == 201:
        editor_doc_id = r.json()["id"]
        # member 角色无 doc:delete → editor 不能删
        r = c.delete(f"{BASE}/kb/{kb_prod}/documents/{editor_doc_id}", headers=auth(editor))
        record("editor删除文档被拒(无doc:delete权限)", r.status_code == 403,
               f"HTTP {r.status_code} {r.json()['message']}")
        r = c.delete(f"{BASE}/kb/{kb_prod}", headers=auth(editor))
        record("editor删库被拒(无kb:write权限)", r.status_code == 403, f"HTTP {r.status_code}")

    # 无授权成员
    r = c.get(f"{BASE}/kb/{kb_prod}", headers=auth(outsider))
    record("无授权成员读库被拒(403)", r.status_code == 403, f"HTTP {r.status_code} {r.json()['message']}")
    r = c.post(f"{BASE}/kb/{kb_prod}/members", json={"user_id": uid["kb.outsider@kbt.com"], "role": "editor"},
               headers=auth(outsider))
    record("无权者自行添加成员被拒(403)", r.status_code == 403, f"HTTP {r.status_code}")

    # ---- 7 种格式上传（inline 同步处理，201 即终态）----
    fmt_results = {}
    for ext in ("md", "txt", "docx", "pdf", "xlsx", "csv", "pptx"):
        r = upload_doc(c, admin, kb_prod, files[ext])
        ok = r.status_code == 201 and r.json().get("status") == "completed"
        fmt_results[ext] = {
            "http": r.status_code,
            "status": r.json().get("status") if r.status_code == 201 else None,
            "chunk_count": r.json().get("chunk_count") if hasattr(r.json(), "get") else None,
            "doc_id": r.json().get("id") if r.status_code == 201 else None,
            "detail": r.text[:200] if r.status_code != 201 else "",
        }
        record(f"上传并处理 {ext}", ok,
               f"HTTP {r.status_code} status={fmt_results[ext]['status']} resp={r.text[:120]}")

    stats = kb_stats(c, admin, kb_prod)
    record("库统计chunks>0", bool(stats) and stats["chunks"] > 0, f"stats={stats}")

    # 文档列表与 chunk_count 核对
    r = c.get(f"{BASE}/kb/{kb_prod}/documents", headers=auth(admin))
    docs = {d["filename"]: d for d in r.json()["items"]}
    detail_lines = [f"{fn}: status={d['status']}, chunks={d['chunk_count']}, size={d['file_size']}"
                    for fn, d in docs.items()]
    record("文档列表状态与切片数", len(docs) == 7
           and all(d["status"] == "completed" and d["chunk_count"] > 0 for d in docs.values()),
           "; ".join(detail_lines))

    # 下载回读（字节一致）
    dn_ok, dn_detail = [], []
    for ext, path in [(e, files[e]) for e in ("md", "txt", "docx", "pdf", "xlsx", "csv", "pptx")]:
        fn = os.path.basename(path)
        if fn not in docs:
            dn_ok.append(False); dn_detail.append(f"{fn} 不在列表"); continue
        r = c.get(f"{BASE}/kb/{kb_prod}/documents/{docs[fn]['id']}/download", headers=auth(admin))
        with open(path, "rb") as f:
            original = f.read()
        dn_ok.append(r.status_code == 200 and r.content == original)
        dn_detail.append(f"{fn}: HTTP {r.status_code}, bytes {len(r.content)}/{len(original)}")
    record("下载回读与原文件字节一致", all(dn_ok), "; ".join(dn_detail))

    # 非法上传
    r = c.post(f"{BASE}/kb/{kb_prod}/documents",
               files={"file": ("virus.exe", b"MZfake", "application/octet-stream")}, headers=auth(admin))
    record("不支持的扩展名被拒", r.status_code == 422, f"HTTP {r.status_code} {r.json()['message']}")
    r = c.post(f"{BASE}/kb/{kb_prod}/documents",
               files={"file": ("empty.txt", b"", "text/plain")}, headers=auth(admin))
    record("空文件被拒", r.status_code == 422, f"HTTP {r.status_code} {r.json()['message']}")

    # 同名重复上传 = 新版本
    r = upload_doc(c, admin, kb_prod, files["txt"])
    dup_ok = r.status_code == 201 and r.json().get("version", 0) >= 2
    record("同名文件重复上传生成新版本", dup_ok, f"HTTP {r.status_code} resp={r.text[:150]}")

    # 解析失败场景：伪造损坏 docx
    r = c.post(f"{BASE}/kb/{kb_prod}/documents",
               files={"file": ("坏文档.docx", b"PK\x03\x04corrupted-not-a-zip", "application/octet-stream")},
               headers=auth(admin))
    fail_status = r.json().get("status") if r.status_code == 201 else f"HTTP{r.status_code}"
    record("损坏docx标记为failed(不崩溃)", fail_status == "failed",
           f"resp={r.text[:200]}")
    failed_doc_id = r.json().get("id") if r.status_code == 201 else None

    # 失败文档可重试（仍失败）与状态字段
    if failed_doc_id:
        r = c.post(f"{BASE}/kb/{kb_prod}/documents/{failed_doc_id}/retry", headers=auth(admin))
        record("失败文档可重试(仍failed)", r.status_code == 200 and r.json().get("status") == "failed",
               f"HTTP {r.status_code} {r.text[:150]}")
        r = c.get(f"{BASE}/kb/{kb_prod}/documents/{failed_doc_id}", headers=auth(admin))
        d = r.json()
        record("失败文档含error_message", bool(d.get("error_message")), f"error={str(d.get('error_message'))[:120]}")

    # ---- 删除联动 ----
    docx_doc = docs.get(os.path.basename(files["docx"]))
    stats_before = kb_stats(c, admin, kb_prod)
    r = c.delete(f"{BASE}/kb/{kb_prod}/documents/{docx_doc['id']}", headers=auth(admin))
    record("删除文档", r.status_code == 200, f"HTTP {r.status_code}")
    stats_after = kb_stats(c, admin, kb_prod)
    record("删除后chunks同步减少",
           stats_after["chunks"] == stats_before["chunks"] - docx_doc["chunk_count"],
           f"before={stats_before} after={stats_after} deleted_chunks={docx_doc['chunk_count']}")
    r = c.get(f"{BASE}/kb/{kb_prod}/documents/{docx_doc['id']}", headers=auth(admin))
    record("删除后文档详情404", r.status_code == 404, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb/{kb_prod}/documents/{docx_doc['id']}/download", headers=auth(admin))
    record("删除后下载404", r.status_code == 404, f"HTTP {r.status_code}")

    # 知识库软删除
    r = c.post(f"{BASE}/kb", json={"name": "待归档库"}, headers=auth(admin))
    kb_tmp = r.json()["id"]
    r = c.delete(f"{BASE}/kb/{kb_tmp}", headers=auth(admin))
    record("删除知识库(软删除)", r.status_code == 200, f"HTTP {r.status_code}")
    r = c.get(f"{BASE}/kb/{kb_tmp}", headers=auth(admin))
    record("归档后访问404", r.status_code == 404, f"HTTP {r.status_code} {r.json()['message']}")
    r = c.get(f"{BASE}/kb", headers=auth(admin))
    record("归档库不再出现在列表", all(i["id"] != kb_tmp for i in r.json()["items"]),
           f"ids={[i['id'] for i in r.json()['items']]}")

    c.close()
    save_report("phase1_kb_docs.json")


if __name__ == "__main__":
    main()
