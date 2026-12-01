# -*- coding: utf-8 -*-
"""汇总 phase2 报告为紧凑表格。"""
import json

d = json.load(open("verify_reports/phase2_rag_chat.json", encoding="utf-8"))
for q in d["extra"]["questions"]:
    status = "PASS" if q["ok"] else "FAIL"
    cites = ",".join(t for t, _ in q["citations"][:2]) or "-"
    print(f"{q['qid']} | {q['kind']} | {status} | 引用1={cites[:16]} | 延迟={q['latency_ms']}ms")
print("非题目项:")
for r in d["results"]:
    if not r["name"].startswith("Q") and "检索:" not in r["name"]:
        print(f"  {'PASS' if r['ok'] else 'FAIL'} | {r['name'][:44]}")
