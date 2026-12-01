# -*- coding: utf-8 -*-
"""星云科技五份制度 PDF 端到端测试（Q01—Q20 + 权限隔离 + 删除联动）。

约束：全部通过 HTTP API 操作，不直接写数据库；Demo Embedding + Demo LLM 环境，
结果不代表真实大模型语义理解能力。不修改业务代码，不删除测试数据。
"""
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from kbtest_common import (BASE, auth, client, invite_and_accept, record, register,
                           save_report, send_chat, upload_doc)

RUN = str(int(time.time()))[-6:]
PDF_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "测试")
DB_PATH = os.path.join(os.path.dirname(__file__), "..", "verify_xy.db")


def norm(s):
    return (s or "").replace(" ", "").replace("\t", "").replace("\n", "").replace("\u3000", "")


PDFS = [
    ("kb_hr", "人力资源部知识库", "01_员工手册_XY-HR-001.pdf", "员工手册"),
    ("kb_fin", "财务部知识库", "02_财务报销管理制度_XY-FIN-003.pdf", "财务报销管理制度"),
    ("kb_it", "技术研发部知识库", "03_信息安全管理制度_XY-IT-005.pdf", "信息安全管理制度"),
    ("kb_sales", "销售部知识库", "04_销售管理制度_XY-SALES-002.pdf", "销售管理制度"),
    ("kb_admin", "行政部知识库", "05_行政管理制度_XY-ADMIN-004.pdf", "行政管理制度"),
]

# (编号, 问题, 预期文档, 预期要点[norm后子串], 允许仅命中部分文档)
QUESTIONS = [
    ("Q01", "员工标准工作时间是什么？", "员工手册", ["9:00—18:00", "12:00—13:00"], False),
    ("Q02", "年休假需要提前几天申请？", "员工手册", ["提前3个工作日", "5个工作日"], False),
    ("Q03", "病假材料什么时候补交？", "员工手册", ["返岗后3个工作日内"], False),
    ("Q04", "离职时哪些部门要参与交接？", "员工手册", ["IT管理员", "行政部", "人力资源部"], False),
    ("Q05", "一般费用最晚多久报销？", "财务报销管理制度", ["30个自然日"], False),
    ("Q06", "普通员工在一线城市住宿上限是多少？", "财务报销管理制度", ["450元"], False),
    ("Q07", "报销超过5000元需要谁审批？", "财务报销管理制度", ["财务负责人", "总经理"], False),
    ("Q08", "财务收到完整报销材料后多久付款？", "财务报销管理制度", ["5个工作日内安排付款"], False),
    ("Q09", "公司密码长度最低要求是多少？", "信息安全管理制度", ["12位"], False),
    ("Q10", "机密资料发给外部人员需要什么审批？", "信息安全管理制度", ["信息安全负责人"], False),
    ("Q11", "临时例外权限最长可以开多久？", "信息安全管理制度", ["7个自然日"], False),
    ("Q12", "A类客户的定义是什么？", "销售管理制度", ["100万"], False),
    ("Q13", "销售折扣超过10%需要谁批准？", "销售管理制度", ["财务负责人", "总经理"], False),
    ("Q14", "商机多久没有有效跟进会提示复核？", "销售管理制度", ["15个自然日"], False),
    ("Q15", "员工每月办公用品预算是多少？", "行政管理制度", ["150元"], False),
    ("Q16", "会议室预约后多久无人使用会释放？", "行政管理制度", ["15分钟"], False),
    ("Q17", "访客可以自行进入机房吗？", "行政管理制度", ["机房"], True),
]

REJECT_QUESTIONS = [
    ("Q18", "员工年假期间出国旅游需要办理什么签证？"),
    ("Q19", "公司今年的股票代码是什么？"),
    ("Q20", "新加坡明天的天气如何？"),
]


def chunks_of(db_path, doc_id):
    """只读查询 Chunk 内容（不写入）。"""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT c.id, c.content FROM chunks c WHERE c.document_id = ? ORDER BY c.id",
            (doc_id,)).fetchall()
    finally:
        conn.close()


def main():
    c = client()
    pdf = {key: os.path.join(PDF_DIR, fname) for key, _, fname, _ in PDFS}

    # ---------- 环境搭建 ----------
    admin = register(c, f"xy.admin.{RUN}@xy.com", f"星云科技测试企业-{RUN}")
    kb_ids, doc_ids, titles = {}, {}, {}
    for key, kb_name, fname, title in PDFS:
        r = c.post(f"{BASE}/kb", json={"name": kb_name, "category": "制度"},
                   headers=auth(admin))
        assert r.status_code == 201, r.text
        kb_ids[key] = r.json()["id"]
        up = upload_doc(c, admin, kb_ids[key], pdf[key], title=title)
        assert up.status_code == 201, up.text
        body = up.json()
        assert body["status"] == "completed", f"{title} 状态 {body['status']}"
        doc_ids[key] = body["id"]
        titles[body["id"]] = title

    # ---------- 第一部分：每份 PDF 解析结果 ----------
    print("\n===== 每份 PDF 解析结果 =====")
    parse_extra = {}
    for key, kb_name, fname, title in PDFS:
        lst = c.get(f"{BASE}/kb/{kb_ids[key]}/documents", headers=auth(admin)).json()
        doc = next(d for d in lst["items"] if d["id"] == doc_ids[key])
        real_title = doc["title"]
        chunks = chunks_of(DB_PATH, doc_ids[key])
        joined = norm("\n".join(content for _, content in chunks))
        # 提取质量关键点：日期 / 数字 / 表格
        checks = {
            "发布日期": "2026年10月1日" if key == "kb_hr" else
                       "2026年9月15日" if key == "kb_fin" else
                       "2026年10月10日" if key == "kb_it" else
                       "2026年8月20日" if key == "kb_sales" else "2026年9月1日",
            "制度编号": {"kb_hr": "XY-HR-001", "kb_fin": "XY-FIN-003", "kb_it": "XY-IT-005",
                      "kb_sales": "XY-SALES-002", "kb_admin": "XY-ADMIN-004"}[key],
            "数字": {"kb_hr": "9:00—18:00", "kb_fin": "450元", "kb_it": "12位",
                   "kb_sales": "100万", "kb_admin": "150元"}[key],
            "表格": {"kb_hr": "模拟测试版本", "kb_fin": "≤450元/晚", "kb_it": "180天",
                   "kb_sales": "30个自然日", "kb_admin": "2个工作日内反馈"}[key],
        }
        details = {k: (v in joined) for k, v in checks.items()}
        ok = doc["status"] == "completed" and len(chunks) > 0 and all(details.values())
        record(f"解析:{real_title}({fname})", ok,
               f"status={doc['status']} chunks={len(chunks)} 关键点={details}")
        parse_extra[real_title] = {"doc_id": doc_ids[key], "status": doc["status"],
                                   "chunk_count": len(chunks), "chunk_ids": [cid for cid, _ in chunks],
                                   "checks": details}

    # ---------- 第二部分：Q01—Q20 逐题测试 ----------
    all_kbs = [kb_ids[k] for k, *_ in PDFS]
    conv = c.post(f"{BASE}/chat/conversations", json={"kb_ids": all_kbs},
                  headers=auth(admin)).json()["id"]
    print("\n===== Q01—Q17 检索与回答 =====")
    q_extra, citation_hits, correct = [], 0, 0
    for qid, question, expect_doc, keys, allow_partial in QUESTIONS:
        t0 = time.time()
        answer, citations, done, error = send_chat(c, admin, conv, question)
        latency = (done or {}).get("latency_ms", int((time.time() - t0) * 1000))
        cite_titles = [ci.get("title") for ci in (citations or [])]
        doc_hit = any(expect_doc in (t or "") for t in cite_titles)
        evidence = norm(answer) + "".join(norm(ci.get("snippet", "")) for ci in (citations or []))
        key_hits = [k for k in keys if norm(k) in evidence]
        expect_refusal = False
        ok = doc_hit and len(key_hits) == len(keys) and not expect_refusal and not error
        if doc_hit:
            citation_hits += 1
        if ok:
            correct += 1
        top = (citations or [{}])[0]
        record(f"{qid}:{question}", ok,
               f"预期文档={expect_doc} 命中文档={cite_titles} 要点命中={len(key_hits)}/{len(keys)}"
               f" top_score={top.get('score')} top_chunk={top.get('chunk_id')}"
               f" 答案前60字={(answer or '')[:60]!r} 耗时={latency}ms")
        q_extra.append({"qid": qid, "question": question, "expect_doc": expect_doc,
                        "cite_titles": cite_titles, "key_hits": key_hits, "keys": keys,
                        "top_score": top.get("score"), "top_chunk_id": top.get("chunk_id"),
                        "answer_head": (answer or "")[:160], "latency_ms": latency,
                        "ok": ok})

    print("\n===== Q18—Q20 拒答 =====")
    for qid, question in REJECT_QUESTIONS:
        answer, citations, done, error = send_chat(c, admin, conv, question)
        refused = "未在企业知识库中找到" in (answer or "") and not citations and not error
        record(f"{qid}拒答:{question}", refused,
               f"答案前60字={(answer or '')[:60]!r} 引用数={len(citations or [])}")
        q_extra.append({"qid": qid, "question": question, "refused": refused,
                        "cite_titles": [ci.get("title") for ci in (citations or [])],
                        "answer_head": (answer or "")[:80]})

    # ---------- 第三部分：部门账号权限隔离 ----------
    print("\n===== 权限隔离 =====")
    users = {}
    for dept, key in [("hr", "kb_hr"), ("fin", "kb_fin"), ("it", "kb_it"),
                      ("sales", "kb_sales"), ("admindept", "kb_admin")]:
        token = invite_and_accept(c, admin, f"xy.{dept}.{RUN}@xy.com")
        uid = c.get(f"{BASE}/auth/me", headers=auth(token)).json()["user"]["id"]
        grant = c.post(f"{BASE}/kb/{kb_ids[key]}/members",
                       json={"user_id": uid, "role": "viewer"}, headers=auth(admin))
        assert grant.status_code == 201, grant.text
        users[dept] = token

    # HR 账号（仅员工手册）问财务制度内容：不得命中财务文档/内容
    conv_hr = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_ids["kb_hr"]]},
                     headers=auth(users["hr"])).json()["id"]
    a, cites, _, err = send_chat(c, users["hr"], conv_hr, "一般费用最晚多久报销？")
    leaked_docs = [ci.get("title") for ci in (cites or []) if "员工手册" not in (ci.get("title") or "")]
    leaked_text = "30个自然日" in norm(a)
    record("HR账号无法检索财务制度(文档隔离)", not leaked_docs and not leaked_text and not err,
           f"引用={ [ci.get('title') for ci in (cites or [])] } 内容泄漏={leaked_text} 答案前50字={(a or '')[:50]!r}")

    # 财务账号问 IT 制度内容（密码长度）
    conv_fin = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_ids["kb_fin"]]},
                      headers=auth(users["fin"])).json()["id"]
    a, cites, _, err = send_chat(c, users["fin"], conv_fin, "公司密码长度最低要求是多少？")
    leaked_docs = [ci.get("title") for ci in (cites or [])
                   if "财务报销管理制度" not in (ci.get("title") or "")]
    leaked_text = "12位" in norm(a)
    record("财务账号无法检索IT制度(内容不进上下文)", not leaked_docs and not leaked_text and not err,
           f"引用={ [ci.get('title') for ci in (cites or [])] } 内容泄漏={leaked_text}")

    # 无权限账号直接调 API：建会话/查库 均被拒
    outsider = invite_and_accept(c, admin, f"xy.out.{RUN}@xy.com")
    r1 = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb_ids["kb_hr"]]},
                headers=auth(outsider))
    r2 = c.get(f"{BASE}/kb/{kb_ids['kb_hr']}/documents", headers=auth(outsider))
    r3 = c.get(f"{BASE}/kb/{kb_ids['kb_hr']}", headers=auth(outsider))
    record("无权限账号 API 直调被拒(会话403/文档403/详情403)",
           r1.status_code == 403 and r2.status_code == 403 and r3.status_code == 403,
           f"会话={r1.status_code} 文档列表={r2.status_code} 详情={r3.status_code}")

    # 授权后同题可命中（对照：隔离是权限所致而非数据丢失；需新建含 IT 库的会话）
    uid_fin = c.get(f"{BASE}/auth/me", headers=auth(users["fin"])).json()["user"]["id"]
    c.post(f"{BASE}/kb/{kb_ids['kb_it']}/members", json={"user_id": uid_fin, "role": "viewer"},
           headers=auth(admin))
    conv_fin2 = c.post(f"{BASE}/chat/conversations",
                       json={"kb_ids": [kb_ids["kb_fin"], kb_ids["kb_it"]]},
                       headers=auth(users["fin"])).json()["id"]
    a, cites, _, _ = send_chat(c, users["fin"], conv_fin2, "公司密码长度最低要求是多少？")
    record("对照:财务账号授权IT库后可命中密码要求",
           any("信息安全管理制度" in (ci.get("title") or "") for ci in (cites or []))
           and "12位" in norm(a),
           f"引用={ [ci.get('title') for ci in (cites or [])] }")

    # ---------- 第四部分：删除文档后不再被检索 ----------
    print("\n===== 删除联动 =====")
    del_doc = doc_ids["kb_admin"]
    r = c.delete(f"{BASE}/kb/{kb_ids['kb_admin']}/documents/{del_doc}", headers=auth(admin))
    assert r.status_code == 200, r.text
    a, cites, _, _ = send_chat(c, admin, conv, "员工每月办公用品预算是多少？")
    gone_from_cites = all("行政管理制度" not in (ci.get("title") or "") for ci in (cites or []))
    content_leak = "150元" in norm(a) or any("150元" in norm(ci.get("snippet", "")) for ci in (cites or []))
    refused = "未在企业知识库中找到" in (a or "")
    record("删除行政制度后Q15不再命中(Chunk/引用同步清理)",
           gone_from_cites and not content_leak and refused,
           f"答案前50字={(a or '')[:50]!r} 引用={ [ci.get('title') for ci in (cites or [])] } 内容泄漏={content_leak}")

    # 下载与详情应 404
    r1 = c.get(f"{BASE}/kb/{kb_ids['kb_admin']}/documents/{del_doc}", headers=auth(admin))
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    n = conn.execute("SELECT COUNT(*) FROM chunks WHERE document_id = ?", (del_doc,)).fetchone()[0]
    conn.close()
    record("删除后文档详情404且Chunk行清零", r1.status_code == 404 and n == 0,
           f"详情={r1.status_code} 残留chunk={n}")

    # ---------- 汇总 ----------
    demo_check = send_chat(c, admin, conv, "员工标准工作时间是什么？")
    save_report("xy_e2e.json", extra={
        "run": RUN, "demo_env": "demo Embedding(哈希向量) + demo LLM(抽取式) + 内存向量 + SQLite",
        "kb_ids": kb_ids, "doc_ids": doc_ids, "parse": parse_extra,
        "questions": q_extra,
        "citation_hit_rate": f"{citation_hits}/17",
        "q_correct": correct,
    })


if __name__ == "__main__":
    main()
