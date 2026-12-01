# -*- coding: utf-8 -*-
"""核心业务功能黑盒测试公共模块。

测试环境：独立 uvicorn 实例(8001) + 全新 SQLite 临时库 + demo Embedding + 内存向量 + 本地文件存储。
"""
import io
import json
import os
import sys

import httpx

BASE = "http://127.0.0.1:8001/api"
TESTDATA = os.path.join(os.path.dirname(__file__), "testdata")
REPORT_DIR = os.path.join(os.path.dirname(__file__), "..", "verify_reports")

os.makedirs(TESTDATA, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)

_results = []


def record(name, ok, detail=""):
    _results.append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
    print(f"{'PASS' if ok else 'FAIL'} | {name} | {str(detail)[:220]}")


def save_report(filename, extra=None):
    path = os.path.join(REPORT_DIR, filename)
    passed = sum(1 for r in _results if r["ok"])
    payload = {"passed": passed, "total": len(_results), "failed": len(_results) - passed,
               "results": _results, "extra": extra or {}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"\n== {passed}/{len(_results)} 通过，失败 {len(_results) - passed} 项，报告: {path} ==")
    return payload


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def client():
    return httpx.Client(timeout=60)


def register(c, email, company):
    r = c.post(f"{BASE}/auth/register", json={
        "company_name": company, "email": email, "password": "password123"})
    assert r.status_code == 200, f"注册失败 {r.status_code} {r.text}"
    return r.json()["access_token"]


def invite_and_accept(c, admin_token, email, display_name=None):
    r = c.post(f"{BASE}/org/invitations", json={"email": email}, headers=auth(admin_token))
    assert r.status_code == 201, r.text
    r2 = c.post(f"{BASE}/auth/invitations/accept", json={
        "token": r.json()["invite_token"], "password": "password123",
        "display_name": display_name or email.split("@")[0]})
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


def upload_doc(c, token, kb_id, filepath, title=None):
    with open(filepath, "rb") as f:
        content = f.read()
    files = {"file": (os.path.basename(filepath), content, "application/octet-stream")}
    data = {"title": title} if title else None
    return c.post(f"{BASE}/kb/{kb_id}/documents", files=files, data=data, headers=auth(token))


def send_chat(c, token, conv_id, content):
    """发送消息并解析 SSE 事件流，返回 (answer_text, citations, done_info, error)。"""
    answer_parts, citations, done, error = [], [], None, None
    with c.stream("POST", f"{BASE}/chat/conversations/{conv_id}/messages",
                  json={"content": content}, headers=auth(token)) as r:
        if r.status_code != 200:
            body = r.read().decode("utf-8", "ignore")
            return None, None, None, f"HTTP {r.status_code} {body[:200]}"
        event = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                event = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data = json.loads(line[len("data:"):].strip())
                if event == "sources":
                    citations = data.get("citations", [])
                elif event == "token":
                    answer_parts.append(data.get("delta", ""))
                elif event == "done":
                    done = data
                elif event == "error":
                    error = data.get("message")
    return "".join(answer_parts), citations, done, error


# ---------------------------------------------------------------------------
# 测试文档生成（7 种格式）
# ---------------------------------------------------------------------------

CORPUS = {
    "md": {
        "file": "员工手册.md",
        "title": "员工手册",
        "text": """# 星辰科技公司员工手册

## 年假规定
入职满 1 年的员工每年享有 10 天带薪年假，未满 1 年按比例折算。年假需提前 3 个工作日在 OA 系统申请。

## 报销流程
出差报销单必须在出差结束后 7 天内提交，审批流程为主管审批加财务复核，超期不予受理。

## 办公时间
公司办公时间为周一至周五上午 9 点到下午 18 点，法定节假日休息。
""",
    },
    "txt": {
        "file": "星云平台产品说明.txt",
        "title": "星云平台产品说明",
        "text": """星云平台是星辰科技公司的旗舰产品，支持企业知识管理、智能问答与 Agent 工具调用。
当前版本号为 v3.2，标准版年费为 12 万元人民币。
技术支持热线是 400-800-1234，服务时间为工作日 9 点至 18 点。
""",
    },
    "docx": {
        "file": "2026年销售目标.docx",
        "title": "2026年销售目标",
        "paras": [
            "2026 年度销售目标规划（星辰科技）",
            "华东区域销售目标为 5000 万元人民币，由销售一部负责。",
            "华南区域销售目标为 3000 万元人民币，由销售二部负责。",
            "年度销售冠军将获得海外旅游奖励，目的地为马尔代夫。",
        ],
    },
    "pdf": {
        "file": "信息安全管理制度.pdf",
        "title": "信息安全管理制度",
        "paras": [
            "信息安全管理制度（星辰科技）",
            "员工密码每 90 天必须更换一次，禁止共享账号密码。",
            "发生数据泄露事件必须在 1 小时内上报安全部门。",
        ],
    },
    "xlsx": {
        "file": "部门预算表.xlsx",
        "title": "部门预算表",
        "rows": [
            ["部门", "2026年预算（万元）"],
            ["研发部", "800"],
            ["市场部", "500"],
            ["人力资源部", "300"],
        ],
    },
    "csv": {
        "file": "重点客户名单.csv",
        "title": "重点客户名单",
        "rows": [
            ["客户名称", "联系人", "客户等级"],
            ["华信集团", "张经理", "A级"],
            ["蓝海科技", "李总监", "B级"],
        ],
    },
    "pptx": {
        "file": "新人培训介绍.pptx",
        "title": "新人培训介绍",
        "slides": [
            ["星辰科技新人入职培训", "欢迎加入星辰科技！"],
            ["公司概况", "公司成立于 2015 年，总部位于杭州，员工总数 800 人。"],
        ],
    },
}


def generate_test_files():
    """生成 7 种格式测试文件，返回 {ext: path}。无法生成时返回 None。"""
    paths = {}
    # md / txt / csv
    for ext in ("md", "txt"):
        p = os.path.join(TESTDATA, CORPUS[ext]["file"])
        with open(p, "w", encoding="utf-8") as f:
            f.write(CORPUS[ext]["text"])
        paths[ext] = p
    p = os.path.join(TESTDATA, CORPUS["csv"]["file"])
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        for row in CORPUS["csv"]["rows"]:
            f.write(",".join(row) + "\n")
    paths["csv"] = p

    # docx
    from docx import Document as DocxDocument
    p = os.path.join(TESTDATA, CORPUS["docx"]["file"])
    d = DocxDocument()
    for para in CORPUS["docx"]["paras"]:
        d.add_paragraph(para)
    d.save(p)
    paths["docx"] = p

    # xlsx
    from openpyxl import Workbook
    p = os.path.join(TESTDATA, CORPUS["xlsx"]["file"])
    wb = Workbook()
    ws = wb.active
    for row in CORPUS["xlsx"]["rows"]:
        ws.append(row)
    wb.save(p)
    paths["xlsx"] = p

    # pptx
    from pptx import Presentation
    p = os.path.join(TESTDATA, CORPUS["pptx"]["file"])
    prs = Presentation()
    for slide in CORPUS["pptx"]["slides"]:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = slide[0]
        s.placeholders[1].text = slide[1]
    prs.save(p)
    paths["pptx"] = p

    # pdf（优先中文，失败则回退英文并记录）
    import fitz
    p = os.path.join(TESTDATA, CORPUS["pdf"]["file"])
    doc = fitz.open()
    page = doc.new_page()
    ok_cn = True
    try:
        y = 72
        for para in CORPUS["pdf"]["paras"]:
            page.insert_text((72, y), para, fontname="china-s", fontsize=12)
            y += 24
    except Exception:
        ok_cn = False
        page2 = doc.new_page()
        page2.insert_text((72, 72),
                          "Information Security Policy: passwords must be changed every 90 days. "
                          "Data leaks must be reported within 1 hour to the security team.",
                          fontsize=12)
    doc.save(p)
    doc.close()
    # 立即回读校验提取
    check = fitz.open(p)
    extracted = "".join(pg.get_text("text") for pg in check)
    check.close()
    paths["pdf"] = p
    paths["pdf_chinese"] = ok_cn
    paths["pdf_extracted_ok"] = ("90" in extracted or "密码" in extracted)
    return paths
