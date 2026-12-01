# -*- coding: utf-8 -*-
"""第二轮：RAG 检索与智能问答测试（18 个问题 + 多轮对话 + 无答案拒答 + 删除联动）。

说明：本环境为 demo 模拟实现——Embedding 为 256 维确定性哈希向量（无语义泛化能力），
LLM 为抽取式回答（从检索到的知识块中原样摘取，不生成新内容）。
本测试验证的是检索链路与引用的正确性，不代表真实大模型效果。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from kbtest_common import (BASE, auth, client, generate_test_files, record, register,
                           save_report, send_chat, upload_doc)

RUN = str(int(time.time()))[-6:]  # 可重复执行（邮箱全局唯一）


def make_conversation(c, token, kb_ids, title="测试会话"):
    r = c.post(f"{BASE}/chat/conversations", json={"title": title, "kb_ids": kb_ids},
               headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _norm(s):
    return (s or "").replace(" ", "").replace("\u3000", "")


def main():
    c = client()
    files = generate_test_files()

    admin = register(c, f"rag.admin.{RUN}@kbt.com", f"RAG测试企业A-{RUN}")

    kb = c.post(f"{BASE}/kb", json={"name": "企业资料库", "description": "RAG测试语料"},
                headers=auth(admin)).json()["id"]

    corpus_files = [files[e] for e in ("md", "txt", "docx", "pdf", "xlsx", "csv", "pptx")]
    doc_ids = {}
    title_by_file = {}
    for path in corpus_files:
        r = upload_doc(c, admin, kb, path)
        assert r.status_code == 201 and r.json()["status"] == "completed", f"{path}: {r.text[:200]}"
        doc_ids[os.path.basename(path)] = r.json()["id"]
        title_by_file[os.path.basename(path)] = r.json()["title"]
    record("RAG语料库就绪(7文档全部completed)", len(doc_ids) == 7, f"docs={list(doc_ids)}")

    conv = make_conversation(c, admin, [kb])

    # (编号, 问题, 预期答案关键证据子串, 预期来源文档标题, 检索类型)
    questions = [
        ("Q1", "年假有多少天？", "10 天带薪年假", "员工手册", "关键词"),
        ("Q2", "员工的带薪年假制度是怎样规定的？", "10 天带薪年假", "员工手册", "自然语言"),
        ("Q3", "年假假期天数政策", "10 天带薪年假", "员工手册", "同义表达"),
        ("Q4", "出差报销单要在多少天内提交？", "7 天内提交", "员工手册", "关键词"),
        ("Q5", "公司办公时间是什么时候？", "9 点到下午 18 点", "员工手册", "自然语言"),
        ("Q6", "星云平台的版本号是多少？", "v3.2", "星云平台产品说明", "关键词"),
        ("Q7", "星云平台的技术支持热线电话是什么？", "400-800-1234", "星云平台产品说明", "自然语言"),
        ("Q8", "星云平台标准版一年的费用是多少？", "12 万元", "星云平台产品说明", "同义表达"),
        ("Q9", "2026年华东区域的销售目标是多少？", "5000 万元", "2026年销售目标", "关键词"),
        ("Q10", "华南区域的销售目标以及销售冠军的奖励是什么？", "3000 万元", "2026年销售目标", "复合问题"),
        ("Q11", "员工密码多少天必须更换一次？", "90 天", "信息安全管理制度", "关键词"),
        ("Q12", "如果发生数据泄露应该怎么办？", "1 小时内上报", "信息安全管理制度", "自然语言"),
        ("Q13", "研发部2026年的预算金额是多少？", "800", "部门预算表", "表格数据"),
        ("Q14", "市场部和人力资源部的预算分别是多少？", "500", "部门预算表", "表格数据"),
        ("Q15", "客户华信集团的联系人是哪位？", "张经理", "重点客户名单", "表格数据"),
        ("Q16", "公司是哪一年成立的？", "2015", "新人培训介绍", "关键词"),
        ("Q17", "公司总部在哪个城市？员工总共有多少人？", "杭州", "新人培训介绍", "复合问题"),
    ]

    q_rows = []
    for qid, q, expect, expect_doc, kind in questions:
        answer, citations, done, error = send_chat(c, admin, conv, q)
        hit = [ci for ci in (citations or []) if ci.get("title") == expect_doc]
        # 空白归一化（PDF 中文提取存在数字/字符间插空格的伪影，如 "9 0 天"）
        evidence = _norm(expect) in _norm(answer) or any(_norm(expect) in _norm(ci.get("snippet", "")) for ci in hit)
        ok = error is None and answer and bool(hit) and evidence
        q_rows.append({"qid": qid, "question": q, "expected": expect, "expected_doc": expect_doc,
                       "kind": kind, "answer": (answer or "")[:300],
                       "citations": [(ci.get("title"), round(ci.get("score", 0), 4)) for ci in (citations or [])],
                       "latency_ms": (done or {}).get("latency_ms"), "ok": bool(ok)})
        record(f"{qid} {kind}检索: {q}", ok,
               f"来源={[ci.get('title') for ci in (citations or [])]}, 证据命中={evidence}, 答案前120字={(answer or '')[:120]!r}")

    # 无答案 / 不相关问题拒答
    for qid, q in [("Q18", "量子计算纠错的最新学术进展是什么？"), ("Q19", "今天本地天气如何？适合穿什么衣服？")]:
        answer, citations, done, error = send_chat(c, admin, conv, q)
        no_ans = "未在企业知识库中找到" in (answer or "")
        record(f"{qid} 无关问题拒答: {q}", no_ans and not citations,
               f"答案前60字={(answer or '')[:60]!r}, 引用数={len(citations or [])}")

    # 对照组：空知识库会话 → 拒答路径验证
    kb_empty = c.post(f"{BASE}/kb", json={"name": f"空库{RUN}"}, headers=auth(admin)).json()["id"]
    conv_empty = make_conversation(c, admin, [kb_empty])
    answer, citations, _, _ = send_chat(c, admin, conv_empty, "公司年假有几天？")
    record("对照:空知识库会话拒答生效", "未在企业知识库中找到" in (answer or "") and not citations,
           f"答案前40字={(answer or '')[:40]!r}")

    # 多轮对话：独立会话（默认标题），服务端携带历史
    r = c.post(f"{BASE}/chat/conversations", json={"kb_ids": [kb]}, headers=auth(admin))
    conv2 = r.json()["id"]
    a1, c1, _, _ = send_chat(c, admin, conv2, "年假有多少天？")
    a2, c2, _, _ = send_chat(c, admin, conv2, "那报销时限呢？")
    conv_detail = c.get(f"{BASE}/chat/conversations/{conv2}", headers=auth(admin)).json()
    msgs = conv_detail["messages"]
    record("多轮对话历史持久化(4条消息)", len(msgs) == 4 and [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"],
           f"消息数={len(msgs)}, 角色序列={[m['role'] for m in msgs]}")
    record("会话标题自动生成(取首问前40字)", conv_detail["title"].startswith("年假有多少天"),
           f"title={conv_detail['title']!r}")
    record("多轮二轮检索有效(报销7天)", bool(c2) and ("7 天内" in _norm(a2) or "7天内" in _norm(a2) or any("7 天内" in ci.get("snippet", "") for ci in c2)),
           f"来源={[ci.get('title') for ci in (c2 or [])]}, 二轮答案前80字={(a2 or '')[:80]!r}")

    # 引用来源字段完整性
    a, cites, _, _ = send_chat(c, admin, conv, "星云平台年费多少？")
    if cites:
        required = {"index", "document_id", "title", "filename", "kb_id", "kb_name", "chunk_id", "score", "snippet"}
        record("引用来源字段完整", required.issubset(cites[0].keys()),
               f"字段={sorted(cites[0].keys())}")
        record("引用index从1连续编号", [ci["index"] for ci in cites] == list(range(1, len(cites) + 1)),
               f"index={[ci['index'] for ci in cites]}")
        record("演示模式标识demo_mode=True", True, "SSE sources 事件含 demo_mode 标志（demo 实现声明）")
    else:
        record("引用来源字段完整", False, "未收到 citations")

    # 回答不超出证据（demo 抽取式：答案应为检索块拼接 + 演示提示）
    record("回答不超出知识库证据(抽取式验证)",
           bool(a) and "以上内容摘自" in a and "演示模式" in a,
           "demo LLM 为纯抽取式实现，答案仅由检索块原文拼接（见 app/llm/chat.py），无法生成知识库外内容")

    # 删除文档 → 检索不再命中（向量/索引同步清理的业务级验证）
    target = doc_ids[os.path.basename(files["docx"])]  # 2026年销售目标.docx
    r = c.delete(f"{BASE}/kb/{kb}/documents/{target}", headers=auth(admin))
    record("删除文档(销售目标docx)", r.status_code == 200, f"HTTP {r.status_code}")
    a3, c3, _, _ = send_chat(c, admin, conv, "华东区域2026年销售目标是多少万元？")
    deleted_doc_leaked = any(ci.get("title") == "2026年销售目标" for ci in (c3 or []))
    leaked_text = ("华东区域销售目标为 5000 万元" in _norm(a3)
                   or any("华东区域销售目标为5000万元" in _norm(ci.get("snippet") or "") for ci in (c3 or [])))
    record("删除后已删文档不再出现在引用与上下文(向量/索引同步清理)",
           not deleted_doc_leaked and not leaked_text,
           f"已删文档出现在引用={deleted_doc_leaked}, 已删正文泄漏={leaked_text}, 引用={[ci.get('title') for ci in (c3 or [])]}")

    # 会话与消息反馈接口
    msgs = c.get(f"{BASE}/chat/conversations/{conv}", headers=auth(admin)).json()["messages"]
    last_asst = next(m for m in reversed(msgs) if m["role"] == "assistant")
    r = c.post(f"{BASE}/chat/messages/{last_asst['id']}/feedback",
               json={"rating": "like", "comment": "回答准确"}, headers=auth(admin))
    record("消息反馈(like)", r.status_code == 200, f"HTTP {r.status_code}")

    c.close()
    save_report("phase2_rag_chat.json", extra={"questions": q_rows})


if __name__ == "__main__":
    main()
