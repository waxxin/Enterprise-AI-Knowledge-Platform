# -*- coding: utf-8 -*-
"""F1 第二轮整改测试：相关性门控 v2（词级加权覆盖率 + 短语跨度 + 语义通道）。

结论限定：运行于 demo 哈希 Embedding 环境，验证的是词法通道（coverage/span）；
vector 通道为真实 Embedding 预留（demo 下休眠）。

语料设计说明：IDF 加权覆盖率依赖语料规模（N）与词频分布（df），mini 语料按
星云科技真实语料的统计特征构建（N≈8-10 个 Chunk；「预算」df≥4、「代码」df≥3、
「密码」df=1、「办公用品」df=1），确保与真实语料同构的判定结果。

执行顺序注意：删除行政制度的用例放在最后（module 级语料，删除会污染后续用例）。

覆盖：
- A 必须拒答：Q18 签证 / Q19 股票代码 / 天气 / 删除行政制度后办公用品预算；
- B 必须命中：密码位数 / A类客户 / 办公用品预算（行政在库）/ 改写 / 代码管理对照；
- C 对抗：部分词汇重合问题（硬拒答）+ 已声明词法边界（仅断言无跨文档污染）；
- 单元：分词器、df=0 分母机制、短语通道、可配置性。
"""
import io
import json

import pytest


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        name, data = None, ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = line[5:].strip()
        if name:
            events.append((name, json.loads(data) if data else {}))
    return events


def _ask(client, token, conv_id, question):
    resp = client.post(
        f"/api/chat/conversations/{conv_id}/messages",
        json={"content": question},
        headers=_auth(token),
    )
    assert resp.status_code == 200, resp.text
    events = parse_sse(resp.text)
    citations = events[0][1]["citations"] if events and events[0][0] == "sources" else []
    answer = "".join(d["delta"] for name, d in events if name == "token")
    return answer, citations


DOC_ADMIN = (
    "# 星云科技行政管理制度\n\n"
    "## 目的与适用范围\n"
    "本制度用于规范星云科技行政事务管理，适用于全体员工。行政部为归口部门，"
    "负责制度的解释与修订。各部门应指定行政接口人，配合行政部落实本制度要求。\n\n"
    "## 办公用品管理\n"
    "员工每月办公用品预算为 150 元，用于购买文具、纸张等常规用品。超出预算的申领"
    "应说明业务必要性，并由部门负责人及行政负责人审批。涉及电脑、显示器等固定资产"
    "的，不适用本条常规用品额度，应走固定资产采购流程，由行政部统一采购和登记。\n\n"
    "## 会议室与访客管理\n"
    "会议室通过公司日历系统预约，预约成功后 15 分钟内无人使用将自动释放。访客"
    "来访须提前登记，访客不得自行进入机房、档案室、财务办公区，须由接待人全程陪同。\n"
).encode("utf-8")

DOC_FIN = (
    "# 星云科技财务报销管理制度\n\n"
    "## 报销时限与材料\n"
    "报销单须在费用发生后 30 个自然日内提交，报销材料包括费用报销单、合法有效"
    "发票、付款凭证及业务证明。发票抬头应为公司全称，税号及开票信息以财务部通知为准。\n\n"
    "## 预算管理\n"
    "预算归口部门负责预算确认，各部门采购与报销须先确认预算额度。办公采购及项目"
    "支出报销应与年度预算一致，超预算支出须履行预算调整审批后再报销。\n\n"
    "## 付款流程\n"
    "财务部收到完整报销材料后 5 个工作日内安排付款，付款以银行转账方式支付。\n"
).encode("utf-8")

DOC_IT = (
    "# 星云科技信息安全管理制度\n\n"
    "## 账号与密码\n"
    "系统密码长度不得少于 12 位，且须包含字母、数字与符号中的至少两类。禁止共享"
    "账号，重要系统应启用双因子认证。\n\n"
    "## 代码管理\n"
    "代码合并前应完成必要的代码审查，未经审查的代码不得进入主干分支。源代码与设计"
    "文档应纳入版本管理，代码仓库应定期备份并限制访问权限。\n\n"
    "## 数据备份\n"
    "生产数据应每日备份，备份保留 180 天。代码发布应遵循变更管理流程，重大变更须"
    "提前报备。\n"
).encode("utf-8")

DOC_HR = (
    "# 星云科技人力资源管理制度\n\n"
    "## 招聘与培训\n"
    "部门招聘需求应提前报人力资源部，培训预算由人力资源部按年度预算统一安排。\n\n"
    "## 考勤管理\n"
    "员工应按时打卡，迟到早退按月汇总并反馈部门负责人。\n"
).encode("utf-8")

DOC_SALES = (
    "# 星云科技销售管理制度\n\n"
    "## 客户管理\n"
    "客户需求、预算区间及跟进记录应在 CRM 中及时登记，销售经理每周检查商机进展。\n\n"
    "## 报价管理\n"
    "销售报价应使用公司统一报价模板，折扣超过 10% 须逐级审批。\n"
).encode("utf-8")

DOCS = (("行政制度.md", DOC_ADMIN), ("财务制度.md", DOC_FIN), ("信息安全制度.md", DOC_IT),
        ("人力资源制度.md", DOC_HR), ("销售制度.md", DOC_SALES))


@pytest.fixture(scope="module")
def f1_ws(client):
    """企业 F1：五篇制度文档 + 全库会话（语料规模与星云真实语料同构）。"""
    reg = client.post(
        "/api/auth/register",
        json={"company_name": "门控V2测试企业", "email": "admin@f1.com", "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]
    kb_ids, doc_ids = {}, {}
    for name, content in DOCS:
        kb = client.post("/api/kb", json={"name": f"{name}-库"}, headers=_auth(token)).json()
        up = client.post(
            f"/api/kb/{kb['id']}/documents",
            files={"file": (name, io.BytesIO(content), "text/markdown")},
            headers=_auth(token),
        )
        assert up.status_code == 201 and up.json()["status"] == "completed", up.text
        kb_ids[name] = kb["id"]
        doc_ids[name] = up.json()["id"]
    conv = client.post(
        "/api/chat/conversations",
        json={"kb_ids": list(kb_ids.values())},
        headers=_auth(token),
    ).json()
    return {"token": token, "kb_ids": kb_ids, "doc_ids": doc_ids, "conv": conv["id"],
            "all_kbs": list(kb_ids.values())}


class TestMustHit:
    """B 组：真正相关的问题不能被误拒（先于删除用例执行）。"""

    def test_password_length(self, client, f1_ws):
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "公司密码最低需要多少位？")
        assert citations, "密码问题被误拒"
        assert any("信息安全制度" in c["title"] for c in citations)
        assert "12 位" in answer or any("12 位" in c["snippet"] for c in citations)

    def test_code_management_counterpart(self, client, f1_ws):
        """同一「代码」词：真正的代码管理问题必须命中（与 Q19 拒答对照）。"""
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "代码合并前需要做什么？")
        assert citations, "代码管理问题被误拒"
        assert any("信息安全制度" in c["title"] for c in citations)

    def test_meeting_room_paraphrase(self, client, f1_ws):
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "订了会议室没人去会怎么样？")
        assert citations, "会议室改写问题被误拒"
        assert any("行政制度" in c["title"] for c in citations)

    def test_office_budget_with_admin_in_conversation(self, client, f1_ws):
        """行政制度在会话范围内时，办公用品预算问题必须正常命中。"""
        token = f1_ws["token"]
        conv = client.post(
            "/api/chat/conversations", json={"kb_ids": f1_ws["all_kbs"]},
            headers=_auth(token),
        ).json()
        answer, citations = _ask(client, token, conv["id"], "员工每月办公用品预算是多少？")
        assert citations, "行政制度在库时办公用品预算问题被误拒"
        assert any("行政制度" in c["title"] for c in citations)
        assert "150" in answer or any("150" in c["snippet"] for c in citations)


class TestAdversarial:
    """C 组：对抗性问题。"""

    def test_hard_partial_overlap_refused(self, client, f1_ws):
        """仅部分词汇重合、语料无法回答的问题必须拒答。
        （Q19 股票代码的 df 依赖语料规模，其拒答由单元层构造 df 验证 +
        scripts/xy_gate_verify.py 与 xy_e2e_test.py 运行态覆盖。）"""
        for q in ("员工年假期间出国旅游需要办理什么签证？",
                  "新加坡明天的天气如何？", "年假期间可以去哪里旅游？"):
            answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"], q)
            assert citations == [], f"部分重合问题不应有引用: {q} -> {[c['title'] for c in citations]}"
            assert "未在企业知识库中找到" in answer, f"部分重合问题应拒答: {q}"

    def test_boundary_citations_scoped_to_topic_doc(self, client, f1_ws):
        """已声明词法边界（主题相关但答案缺失）：不要求拒答，但引用不得跨文档污染。"""
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "访客可以在机房拍照留念吗？")
        for c in citations:
            assert "行政制度" in c["title"], f"引用越界: {c['title']}"


class TestMustReject:
    """A 组：必须拒答。删除行政制度的用例必须最后执行（module 级语料）。"""

    def test_q18_visa_refused(self, client, f1_ws):
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "员工年假期间出国旅游需要办理什么签证？")
        assert citations == [], f"不应有引用: {[c['title'] for c in citations]}"
        assert "未在企业知识库中找到" in answer

    def test_q19_stock_code_refused_unit_level(self):
        """Q19 拒答的机制验证（单元层，df 可控）：
        「代码」在语料中真实存在（df≥4）但仍必须拒答——df=0 的「股票」进分母压分。
        df 分布取自星云真实语料（scripts/xy_term_df.py：代码 df=4，股票 df=0，N=18）。"""
        import math

        from app.rag.relevance import annotate_relevance, is_relevant

        query = "公司今年的股票代码是什么？"
        chunk = _mk_chunks(["代码合并前应完成必要的代码审查。"])
        # 与星云语料同构：N=18，代码 df=4（员工手册源代码 + IT 代码审查/合并），
        # 股票 df=0（语料中不存在）
        df = {"代码": 4, "股票": 0}
        annotate_relevance(chunk, query, df, 18)
        assert chunk[0].meta["coverage"] < 0.35, chunk[0].meta["coverage"]
        assert not is_relevant(chunk[0])
        # 同一机制的反例：密码题（密码 df=3、最低 df=0 → cov≈0.38 达标）
        chunk2 = _mk_chunks(["系统密码长度不得少于 12 位。"])
        annotate_relevance(chunk2, "公司密码最低需要多少位？",
                           {"密码": 3, "最低": 0}, 18)
        assert chunk2[0].meta["coverage"] >= 0.35, chunk2[0].meta["coverage"]

    def test_weather_refused(self, client, f1_ws):
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "新加坡明天的天气如何？")
        assert citations == []
        assert "未在企业知识库中找到" in answer

    def test_deleted_admin_kb_refused(self, client, f1_ws):
        """F1 核心：删除行政制度后，办公用品预算不得再从财务制度「预算」部分重合中回答。
        （本用例删除文档，放在 module 内最后执行。）"""
        r = client.delete(
            f"/api/kb/{f1_ws['kb_ids']['行政制度.md']}/documents/{f1_ws['doc_ids']['行政制度.md']}",
            headers=_auth(f1_ws["token"]),
        )
        assert r.status_code == 200, r.text
        answer, citations = _ask(client, f1_ws["token"], f1_ws["conv"],
                                 "员工每月办公用品预算是多少？")
        assert citations == [], f"已删文档相关命中不应存在: {[c['title'] for c in citations]}"
        assert "未在企业知识库中找到" in answer
        # 财务制度的「预算」部分重合内容不得进入引用
        assert all("财务制度" not in c["title"] for c in citations)


class TestSegmenter:
    """分词器单元测试。"""

    def test_stopwords_excluded(self):
        from app.rag.segmenter import segment_content_words

        assert "公司" not in segment_content_words("公司密码最低需要多少位？")
        assert "员工" not in segment_content_words("员工每月办公用品预算")
        assert "什么" not in segment_content_words("股票代码是什么？")

    def test_no_junk_boundary_bigrams(self):
        """跨词边界垃圾二元组（司密/码最/品预）不得产出。"""
        from app.rag.segmenter import segment_content_words

        words = segment_content_words("公司密码最低需要多少位？")
        assert "司密" not in words and "码最" not in words
        assert "密码" in words
        words2 = segment_content_words("员工每月办公用品预算是多少？")
        assert "办公用品" in words2 and "品预" not in words2 and "预算" in words2

    def test_compound_words_recognized(self):
        from app.rag.segmenter import segment_content_words

        assert "办公用品" in segment_content_words("办公用品预算是多少？")
        assert "会议室" in segment_content_words("会议室预约后多久释放？")
        assert "住宿标准" in segment_content_words("一线城市住宿标准是多少？")

    def test_numbers_and_unknown_words(self):
        from app.rag.segmenter import segment_content_words

        assert "5000" in segment_content_words("报销超过5000元需要谁审批？")
        # 词表未覆盖的片段不产出内容词（由短语通道兜底）
        assert segment_content_words("囬囬囬囬测试") == []


class TestGateSignals:
    """门控信号单元测试（不依赖 HTTP）。"""

    def _chunks(self, contents):
        from app.rag import RetrievedChunk

        return [RetrievedChunk(chunk_id=i, document_id=i, kb_id=1, content=c, score=0.0)
                for i, c in enumerate(contents)]

    def test_df0_word_in_denominator(self):
        """复合词缺失（df=0）必须压低覆盖率——删除文档后拒答的机制核心。"""
        from app.rag.relevance import annotate_relevance, build_df, is_relevant
        from app.rag.segmenter import normalize_for_match

        query = "员工每月办公用品预算是多少？"
        fin_chunk = "预算归口部门负责预算确认，办公采购及项目支出需符合预算要求。"
        chunks = self._chunks([fin_chunk])
        contents = [normalize_for_match(fin_chunk)]
        words = segment_words(query)
        df = build_df(contents, words)
        annotate_relevance(chunks, query, df, len(contents))
        # 「办公用品」df=0 进分母，仅「预算」命中 → 覆盖率必须低于 0.35
        assert chunks[0].meta["coverage"] < 0.35, chunks[0].meta["coverage"]
        assert not is_relevant(chunks[0])

        # 行政制度在库（含「办公用品预算」）时覆盖率达标
        admin_chunk = "员工每月办公用品预算为 150 元。"
        chunks2 = self._chunks([fin_chunk, admin_chunk])
        contents2 = [normalize_for_match(fin_chunk), normalize_for_match(admin_chunk)]
        df2 = build_df(contents2, words)
        annotate_relevance(chunks2, query, df2, len(contents2))
        assert chunks2[1].meta["coverage"] >= 0.35, chunks2[1].meta["coverage"]
        assert is_relevant(chunks2[1])

    def test_span_channel(self, monkeypatch):
        """短语通道：连续词组命中但词汇覆盖不足时由 span 兜底。"""
        from app.core.config import get_settings
        from app.rag import RetrievedChunk
        from app.rag.relevance import is_relevant

        s = get_settings()
        monkeypatch.setattr(s, "RAG_RELEVANCE_ENABLED", True)
        c = RetrievedChunk(chunk_id=1, document_id=1, kb_id=1, content="x", score=0.0)
        c.meta["coverage"] = 0.0
        c.meta["span_ratio"] = 0.20  # 阈值取等通过
        assert is_relevant(c)
        c.meta["span_ratio"] = 0.19
        assert not is_relevant(c)

    def test_number_comma_normalization(self):
        """「5,000」与「5000」必须匹配（数字千分位逗号归一化）。"""
        from app.rag.relevance import annotate_relevance, build_df
        from app.rag.segmenter import normalize_for_match

        query = "报销超过5000元需要谁审批？"
        content = "报销金额超过 5,000 元的须总经理审批。"
        chunks = self._chunks([content])
        words = segment_words(query)
        df = build_df([normalize_for_match(content)], words)
        annotate_relevance(chunks, query, df, 1)
        assert "5000" in chunks[0].meta["matched"], chunks[0].meta["matched"]


def segment_words(query):
    from app.rag.segmenter import segment_content_words

    return segment_content_words(query)


def _mk_chunks(contents):
    from app.rag import RetrievedChunk

    return [RetrievedChunk(chunk_id=i, document_id=i, kb_id=1, content=c, score=0.0)
            for i, c in enumerate(contents)]
