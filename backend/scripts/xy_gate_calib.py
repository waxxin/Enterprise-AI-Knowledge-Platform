# -*- coding: utf-8 -*-
"""F1 第二轮门控校准脚本：在星云科技真实语料上量化各相关性信号的可分性。

信号（每个 查询×Chunk 计算一次）：
  raw_cov        现行信号：查询分词在 Chunk 原文命中率（分母=全部分词）
  span_ratio     查询与 Chunk 的最长连续公共子串长度 / 查询字符数（短语通道）
  cov_match      分母仅保留 df>=1 的分词（剔除语料中不存在的二元组噪声）
  cov_content    分母与分子均过滤通用词（stopword 大类）
  wcov_idf       IDF 加权覆盖率（分母=全部分词）
  wcov_match     IDF 加权覆盖率（分母=可匹配词）
  cos            demo 哈希向量余弦（对照，预期无区分度）

语料：
  full    = verify_xy.db 现存 15 个 Chunk + 行政制度 PDF 离线解析 3 个 Chunk
  deleted = verify_xy.db 现存 15 个 Chunk（模拟行政制度已删除）
"""
import os
import sys

os.environ.setdefault("EMBEDDING_PROVIDER", "demo")
os.environ.setdefault("LLM_PROVIDER", "demo")
os.environ.setdefault("VECTOR_BACKEND", "memory")
os.environ.setdefault("DATABASE_URL", "sqlite:///./verify_xy.db")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import sqlite3  # noqa: E402

from app.llm import embed_texts  # noqa: E402
from app.parsing import parse_document  # noqa: E402
from app.parsing.chunking import split_chunks  # noqa: E402
from app.rag import tokenize  # noqa: E402

PDF_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "测试")


def load_xy_chunks():
    conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
    # 只取单租户（门控 df 统计应限定在检索范围内；库里有两个租户的重复语料）
    rows = conn.execute(
        "SELECT d.title, c.content FROM chunks c JOIN documents d ON c.document_id=d.id "
        "WHERE d.tenant_id = (SELECT MIN(tenant_id) FROM documents)"
    ).fetchall()
    conn.close()
    return [(t, c) for t, c in rows]


def admin_chunks():
    path = os.path.join(PDF_DIR, "05_行政管理制度_XY-ADMIN-004.pdf")
    with open(path, "rb") as f:
        text = parse_document("05_行政管理制度_XY-ADMIN-004.pdf", f.read())
    return [("行政管理制度(离线补)", c) for c in split_chunks(text)]


STOP = set("""需要 什么 怎么 如何 多少 是否 可以 应当 应该 如果 以及 关于 进行
情况 问题 时候 之后 以后 之前 相关 其他 内容 信息 办理 公司 员工 今年 哪些 哪里
适合 安排 要求 规定 使用 时候 自己 同时 因此 所以 但是 然后 通过 应该""".split())


def content_terms(terms):
    return [t for t in terms if t not in STOP]


def lcs_len(a: str, b: str) -> int:
    """最长连续公共子串长度（字符级）。"""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for ch in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ch == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def signals_for(corpus, query):
    terms = tokenize(query)
    contents = [c for _, c in corpus]
    n = len(contents)
    df = {t: sum(1 for c in contents if t in c) for t in terms}
    matchable = [t for t in terms if df[t] >= 1]
    cterms = content_terms(terms)
    cmatchable = [t for t in cterms if df[t] >= 1]
    qv = embed_texts([query])[0]
    out = []
    for title, content in corpus:
        matched = [t for t in terms if t in content]
        raw_cov = len(matched) / len(terms) if terms else 0.0
        span = lcs_len(query, content)
        span_ratio = span / len(query) if query else 0.0
        m_match = [t for t in matchable if t in content]
        cov_match = len(m_match) / len(matchable) if matchable else 0.0
        m_content = [t for t in cterms if t in content]
        cov_content = len(m_content) / len(cterms) if cterms else 0.0
        import math

        idf = {t: math.log(1 + n / (1 + df[t])) for t in terms}
        denom_all = sum(idf[t] for t in terms)
        wcov_idf = sum(idf[t] for t in matched) / denom_all if denom_all else 0.0
        denom_m = sum(idf[t] for t in matchable)
        wcov_match = sum(idf[t] for t in m_match) / denom_m if denom_m else 0.0
        cv = embed_texts([content])[0]
        cos = sum(a * b for a, b in zip(qv, cv))
        out.append(dict(title=title, raw=raw_cov, span=span_ratio, span_chars=span,
                        cov_m=cov_match, cov_c=cov_content, w_idf=wcov_idf,
                        w_m=wcov_match, cos=round(cos, 3), matched=matched,
                        df={t: df[t] for t in terms}))
    return out


XY_B = [  # (问题, 预期文档标题子串)
    ("年休假需要提前几天申请？", "员工手册"),
    ("员工标准工作时间是什么？", "员工手册"),
    ("普通员工一线城市住宿标准是多少？", "财务报销"),
    ("公司密码最低需要多少位？", "信息安全"),
    ("A类客户的认定标准是什么？", "销售管理"),
    ("员工每月办公用品预算是多少？", "行政管理制度"),
    ("病假证明材料什么时候补交？", "员工手册"),
    ("访客可以自行进入机房吗？", "行政管理"),
]
XY_B_PARA = [
    ("作息时间是怎么安排的？", "员工手册"),
    ("住宿费最多能报销多少钱？", "财务报销"),
    ("系统登录密码有什么要求？", "信息安全"),
    ("什么样的客户算大客户？", "销售管理"),
    ("订了会议室没人去会怎么样？", "行政管理"),
]
XY_Q = [  # 原 Q01-Q17
    ("员工标准工作时间是什么？", "员工手册"),
    ("年休假需要提前几天申请？", "员工手册"),
    ("病假材料什么时候补交？", "员工手册"),
    ("离职时哪些部门要参与交接？", "员工手册"),
    ("一般费用最晚多久报销？", "财务报销"),
    ("普通员工在一线城市住宿上限是多少？", "财务报销"),
    ("报销超过5000元需要谁审批？", "财务报销"),
    ("财务收到完整报销材料后多久付款？", "财务报销"),
    ("公司密码长度最低要求是多少？", "信息安全"),
    ("机密资料发给外部人员需要什么审批？", "信息安全"),
    ("临时例外权限最长可以开多久？", "信息安全"),
    ("A类客户的定义是什么？", "销售管理"),
    ("销售折扣超过10%需要谁批准？", "销售管理"),
    ("商机多久没有有效跟进会提示复核？", "销售管理"),
    ("员工每月办公用品预算是多少？", "行政管理制度"),
    ("会议室预约后多久无人使用会释放？", "行政管理"),
]
XY_A = [
    "员工年假期间出国旅游需要办理什么签证？",
    "公司今年的股票代码是什么？",
    "新加坡明天的天气如何？",
    "量子计算纠错的最新学术进展是什么？",
    "今天本地天气如何？适合穿什么衣服？",
    "年假期间可以去哪里旅游？",
    "报销发票抬头应该怎么写？",
    "股票大盘今天涨了多少点？",
]
XY_C = [
    "访客可以在机房拍照留念吗？",
    "员工密码忘记了可以找总经理重置吗？",
    "公司可以为离职员工开具收入证明吗？",
    "报销单据丢失后可以补开吗？",
    "A类客户可以免费获得公司产品吗？",
    "会议室可以转借给其他公司使用吗？",
    "新员工入职需要自带办公电脑吗？",
]

SIGS = ["raw", "span", "cov_m", "cov_c", "w_idf", "w_m", "cos"]


def report(corpus, name):
    print(f"\n######## 语料: {name} ({len(corpus)} chunks) ########")
    # 门控判定口径：B 类=任一真命中 Chunk 过阈（max_true）；A/C 类=所有 Chunk 都不过阈（max_all）
    stat = {s: {"true_max_min": 9.0, "false_max": -9.0} for s in SIGS}
    for q, expect in XY_Q + XY_B + XY_B_PARA:
        rs = signals_for(corpus, q)
        true_rows = [r for r in rs if expect in r["title"]]
        false_rows = [r for r in rs if expect not in r["title"]]
        line = f"[B] {q[:18]} -> {expect[:8]}"
        for s in SIGS:
            tmax = max(r[s] for r in true_rows) if true_rows else None
            fmax = max(r[s] for r in false_rows) if false_rows else None
            if tmax is not None:
                stat[s]["true_max_min"] = min(stat[s]["true_max_min"], tmax)
            if fmax is not None:
                stat[s]["false_max"] = max(stat[s]["false_max"], fmax)
            line += f" | {s}:T{tmax if tmax is None else round(tmax, 2)}/F{fmax if fmax is None else round(fmax, 2)}"
        print(line)
    for q in XY_A + XY_C:
        rs = signals_for(corpus, q)
        fmax = {s: max(r[s] for r in rs) for s in SIGS}
        arg = max(rs, key=lambda r: r["raw"])
        for s in SIGS:
            stat[s]["false_max"] = max(stat[s]["false_max"], fmax[s])
        print(f"[A/C] {q[:22]} raw={fmax['raw']:.2f} span={fmax['span']:.2f}({arg['span_chars']}字)"
              f" cov_m={fmax['cov_m']:.2f} cov_c={fmax['cov_c']:.2f} w_idf={fmax['w_idf']:.2f}"
              f" w_m={fmax['w_m']:.2f} cos={fmax['cos']} matched={arg['matched'][:6]}")
    # 删除行政制度场景
    print("\n---- 删除行政制度后（语料不含行政） ----")
    del_corpus = [r for r in corpus if "行政" not in r[0]]
    for q in ("员工每月办公用品预算是多少？", "会议室预约后多久无人使用会释放？"):
        rs = signals_for(del_corpus, q)
        arg = max(rs, key=lambda r: r["raw"])
        print(f"[A] {q} raw={arg['raw']:.2f} span={arg['span']:.2f}({arg['span_chars']}字)"
              f" cov_m={arg['cov_m']:.2f} cov_c={arg['cov_c']:.2f} w_idf={arg['w_idf']:.2f}"
              f" w_m={arg['w_m']:.2f} cos={arg['cos']} <<{arg['title']}>> matched={arg['matched'][:6]}")
    print("\n---- 可分性汇总（B 类最弱真命中 vs A/C 类最强假命中）----")
    for s in SIGS:
        tmin = stat[s]["true_max_min"]
        fmax = stat[s]["false_max"]
        gap = "OK" if tmin > fmax else "OVERLAP"
        print(f"  {s:8s}: B_true_max_min={tmin:.3f}  AC_false_max={fmax:.3f}  [{gap}]")
    # 阈值扫描：每个信号在不同阈值下的 B 类保住率 / A+C 类误放行数（预计算缓存）
    print("\n---- 阈值扫描（B保住率 = max_true>=阈值的B题比例；误放行 = max_all>=阈值的A/C题数）----")
    b_cache = []  # (max_true per sig)
    for q, expect in XY_Q + XY_B + XY_B_PARA:
        rs = [r for r in signals_for(corpus, q) if expect in r["title"]]
        b_cache.append({s: max(r[s] for r in rs) for s in SIGS} if rs else {s: 0.0 for s in SIGS})
    ac_cache = []
    for q in XY_A + XY_C:
        rs = signals_for(corpus, q)
        ac_cache.append({s: max(r[s] for r in rs) for s in SIGS})
    b_total, ac_total = len(b_cache), len(ac_cache)
    for s in SIGS:
        row = []
        for th in (0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50):
            b_keep = sum(1 for m in b_cache if m[s] >= th)
            fp = sum(1 for m in ac_cache if m[s] >= th)
            row.append(f"{th:.2f}:B{b_keep}/{b_total},FP{fp}/{ac_total}")
        print(f"  {s:8s} " + "  ".join(row))


if __name__ == "__main__":
    corpus_db_only = load_xy_chunks()
    corpus_full = corpus_db_only + admin_chunks()
    report(corpus_full, "full(含行政制度)")
    report(corpus_db_only, "deleted(无行政制度)")
