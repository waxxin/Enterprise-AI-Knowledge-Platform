# -*- coding: utf-8 -*-
"""P0-3 第一轮真实校准：BAAI/bge-m3 在星云科技语料上的检索门控信号量化。

口径对齐生产门控（app/rag/relevance.py annotate_relevance + is_relevant）：
  coverage = IDF 加权覆盖率（segment_content_words 分词，df 基于全语料）
  span     = normalize 后最长公共子串 / 查询长度
  vector   = 真实 BGE-M3 余弦（本地计算，不写 Qdrant）

约束遵守：
  - 不写任何 Qdrant collection（不 import vector 层）；
  - 不修改 relevance.py / .env / 门控配置（本脚本只读+输出报告）；
  - Embedding 结果落 JSON 缓存，阈值扫描/组合网格零 API 消耗；
  - httpx.post 包装仅统计请求数/状态码/usage，不输出任何 header（Key 不外泄）。

语料 = verify_xy.db 单租户 15 Chunk（只读）+ 行政制度 PDF 离线解析 3 Chunk = 18。
查询集四类：明确相关/语义改写（正样本）、主题相关答案缺失（单独统计）、完全无关（负样本）。
小样本声明：44 查询 × 18 Chunk 仅代表本语料，不构成全系统可靠性结论。
"""
import hashlib
import json
import math
import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

CACHE_PATH = os.path.join(os.path.dirname(__file__), ".xy_bge_cache.json")
SCORES_PATH = os.path.join(os.path.dirname(__file__), ".xy_bge_scores.json")
PDF_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "测试")

from app.core.config import get_settings  # noqa: E402
from app.llm import embed_texts  # noqa: E402
from app.parsing import parse_document  # noqa: E402
from app.parsing.chunking import split_chunks  # noqa: E402
from app.rag.segmenter import (  # noqa: E402
    longest_common_substring_len,
    normalize_for_match,
    normalize_query_for_span,
    segment_content_words,
)

# ---------------- 查询集（与 xy_gate_calib.py 完全一致） ----------------
XY_B = [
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
XY_Q = [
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

CUR_COV, CUR_SPAN, CUR_VEC = 0.35, 0.20, 0.30


def load_corpus():
    conn = sqlite3.connect("file:verify_xy.db?mode=ro", uri=True)
    rows = conn.execute(
        "SELECT d.title, c.content FROM chunks c JOIN documents d ON c.document_id=d.id "
        "WHERE d.tenant_id = (SELECT MIN(tenant_id) FROM documents)"
    ).fetchall()
    conn.close()
    corpus = [(t, c) for t, c in rows]
    path = os.path.join(PDF_DIR, "05_行政管理制度_XY-ADMIN-004.pdf")
    with open(path, "rb") as f:
        text = parse_document("05_行政管理制度_XY-ADMIN-004.pdf", f.read())
    corpus += [("行政管理制度(离线补)", c) for c in split_chunks(text)]
    return corpus


def _sha(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


class ApiStats:
    def __init__(self):
        self.calls = 0
        self.status = []
        self.tokens = 0
        self._orig = None

    def install(self):
        import httpx

        self._orig = httpx.post
        stats = self

        def wrapped(url, **kw):
            r = stats._orig(url, **kw)
            stats.calls += 1
            stats.status.append(r.status_code)
            try:
                u = (r.json() or {}).get("usage") or {}
                stats.tokens += int(u.get("total_tokens") or 0)
            except Exception:
                pass
            return r

        httpx.post = wrapped

    def uninstall(self):
        import httpx

        httpx.post = self._orig


def load_cache():
    if os.path.exists(CACHE_PATH):
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"model": get_settings().EMBEDDING_MODEL, "dim": None, "vectors": {}}


def save_cache(cache):
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)


def embed_cached(texts, cache, stats):
    """缓存命中直接返回；缺失文本一次 embed_texts（内部按 EMBEDDING_BATCH_SIZE 分批）。"""
    missing = [t for t in texts if _sha(t) not in cache["vectors"]]
    if missing:
        stats.install()
        try:
            vecs = embed_texts(missing)
        finally:
            stats.uninstall()
        dim = len(vecs[0])
        if cache["dim"] is None:
            cache["dim"] = dim
        assert cache["dim"] == dim, f"维度漂移: {cache['dim']} vs {dim}"
        for t, v in zip(missing, vecs):
            cache["vectors"][_sha(t)] = v
        save_cache(cache)
    return [cache["vectors"][_sha(t)] for t in texts]


def cosine(a, b):
    num = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return num / (na * nb) if na and nb else 0.0


def compute_scores(corpus, cache, stats):
    """每个 查询×Chunk 计算生产口径三通道信号。返回按 query 组织的结果。"""
    contents = [c for _, c in corpus]
    n_docs = len(contents)
    chunk_vecs = embed_cached(contents, cache, stats)
    out = {"n_docs": n_docs, "queries": []}
    all_queries = [(q, exp, cat) for q, exp in XY_Q + XY_B + XY_B_PARA for cat in ["rel"]]
    all_queries += [(q, None, "unrelated") for q in XY_A]
    all_queries += [(q, None, "missing") for q in XY_C]
    qvecs = embed_cached([q for q, _, _ in all_queries], cache, stats)
    for (q, expect, cat), qv in zip(all_queries, qvecs):
        words = segment_content_words(q)
        qnorm = normalize_query_for_span(q)
        df = {w: sum(1 for c in contents if w in normalize_for_match(c)) for w in words}
        idf = {w: math.log(1 + n_docs / (1 + df[w])) for w in words}
        denom = sum(idf.values())
        rows = []
        for (title, content), cv in zip(corpus, chunk_vecs):
            cnorm = normalize_for_match(content)
            matched = [w for w in words if w in cnorm]
            cov = round(sum(idf[w] for w in matched) / denom, 4) if denom else 0.0
            span = round(
                longest_common_substring_len(qnorm, cnorm) / len(qnorm), 4
            ) if qnorm else 0.0
            vec = round(cosine(qv, cv), 4)
            rows.append({
                "title": title, "cov": cov, "span": span, "vec": vec,
                "true": bool(expect and expect in title),
            })
        out["queries"].append({"q": q, "cat": cat, "expect": expect, "rows": rows})
    return out


def fmt(x):
    return f"{x:.3f}"


def per_query_best(qr):
    """返回 true_best / false_best（期望文档外最强假命中）/ all_best 三通道。"""
    tb = {"cov": 0.0, "span": 0.0, "vec": 0.0}
    fb = {"cov": 0.0, "span": 0.0, "vec": 0.0}
    for r in qr["rows"]:
        tgt = tb if r["true"] else fb
        for k in tb:
            tgt[k] = max(tgt[k], r[k])
    return tb, fb


def main():
    settings = get_settings()
    print(f"MODEL={settings.EMBEDDING_MODEL} PROVIDER={settings.EMBEDDING_PROVIDER} "
          f"BATCH={settings.EMBEDDING_BATCH_SIZE}（本脚本不触碰 Qdrant）")
    corpus = load_corpus()
    print(f"CORPUS chunks={len(corpus)}")
    cache = load_cache()
    stats = ApiStats()
    scores = compute_scores(corpus, cache, stats)
    with open(SCORES_PATH, "w", encoding="utf-8") as f:
        json.dump(scores, f, ensure_ascii=False)
    print(f"API_CALLS={stats.calls} STATUS={stats.status} TOTAL_TOKENS={stats.tokens}")
    print(f"CACHE={CACHE_PATH} SCORES={SCORES_PATH}")
    assert stats.calls in (0, 5), f"请求数异常: {stats.calls}（预期首跑 5 次=2 批 chunk+3 批 query）"

    rel = [qr for qr in scores["queries"] if qr["cat"] == "rel"]
    unr = [qr for qr in scores["queries"] if qr["cat"] == "unrelated"]
    mis = [qr for qr in scores["queries"] if qr["cat"] == "missing"]

    # ---------- 1) 当前阈值下的单通道 + OR 联合 ----------
    print("\n==== 当前阈值 (cov>=0.35 or span>=0.20 or vec>=0.30) ====")
    print("通道级口径：相关类 query 的『通过』= 期望文档内存在达标 Chunk；"
          "无关/答案缺失类 = 任一 Chunk 达标即为误通过")
    header = f"{'类别':<10}{'N':>3} | {'cov通过':>8}{'span通过':>9}{'vec通过':>8} | {'OR通过':>7}"
    print(header)
    for name, qs, neg in (("明确相关", rel, False), ("语义改写", [q for q in rel if q["q"] in dict(XY_B_PARA)], False),
                          ("完全无关", unr, True), ("答案缺失", mis, True)):
        n = len(qs)

        def qmax(qr, k):
            """题目级最高分：相关类=期望文档内真命中最优；负样本类=全部 Chunk 最优。"""
            rows = [r for r in qr["rows"] if r["true"]] if not neg else qr["rows"]
            return max((r[k] for r in rows), default=0.0)

        pc = sum(1 for qr in qs if qmax(qr, "cov") >= CUR_COV)
        ps = sum(1 for qr in qs if qmax(qr, "span") >= CUR_SPAN)
        pv = sum(1 for qr in qs if qmax(qr, "vec") >= CUR_VEC)
        po = sum(
            1 for qr in qs
            if qmax(qr, "cov") >= CUR_COV or qmax(qr, "span") >= CUR_SPAN or qmax(qr, "vec") >= CUR_VEC
        )
        print(f"{name:<10}{n:>3} | {pc:>4}/{n:<3} {ps:>4}/{n:<3} {pv:>4}/{n:<3} | {po:>3}/{n}")

    # ---------- 2) 可分性（相关类最弱真命中 vs 无关类最强假命中） ----------
    print("\n==== 单通道可分性（相关类 true_max 的最小值 vs 无关类 max 的最大值）====")
    sepa = {}
    for k in ("cov", "span", "vec"):
        tmin = min(max((r[k] for r in qr["rows"] if r["true"]), default=0.0) for qr in rel)
        fmax_a = max(max(r[k] for r in qr["rows"]) for qr in unr)
        fmax_c = max(max(r[k] for r in qr["rows"]) for qr in mis)
        gap = tmin - fmax_a
        sepa[k] = (tmin, fmax_a, fmax_c, gap)
        verdict = "OK" if gap >= 0.03 else "OVERLAP/不可靠分离"
        print(f"  {k:5s}: true_min={fmt(tmin)} false_max(A无关)={fmt(fmax_a)} "
              f"max(C缺失)={fmt(fmax_c)} gap={fmt(gap)} [{verdict}]")

    # ---------- 3) 样本级明细 ----------
    print("\n==== 样本级明细（真命中最优/假命中最优）====")
    print(f"{'类别':<6} {'问题':<22} | {'T(cov/span/vec)':>22} | {'F(cov/span/vec)':>22} | 最强假命中文档")
    for qr in scores["queries"]:
        tb, fb = per_query_best(qr)
        f_row = max(qr["rows"], key=lambda r: (r["cov"] + r["span"] + r["vec"]) if not r["true"] else -1)
        f_title = "-" if all(r["true"] for r in qr["rows"]) else f_row["title"][:10]
        cat = {"rel": "相关", "unrelated": "无关", "missing": "缺失"}[qr["cat"]]
        print(f"{cat:<6} {qr['q'][:20]:<22} | {fmt(tb['cov'])}/{fmt(tb['span'])}/{fmt(tb['vec']):>7} "
              f"| {fmt(fb['cov'])}/{fmt(fb['span'])}/{fmt(fb['vec']):>7} | {f_title}")

    # ---------- 4) vector 阈值扫描（cov/span 固定当前值） ----------
    print("\n==== vector 阈值扫描 0.30→0.80（cov=0.35, span=0.20 固定）====")
    print(f"{'vec阈':>6} | {'漏召回(相关/29)':>14} | {'无关误召回(8)':>13} | {'缺失误通过(7)':>13}")
    for i in range(30, 81):
        th = i / 100
        miss = sum(
            1 for qr in rel
            if not any(r["true"] and (r["cov"] >= CUR_COV or r["span"] >= CUR_SPAN or r["vec"] >= th)
                       for r in qr["rows"])
        )
        fp_a = sum(
            1 for qr in unr
            if any(r["cov"] >= CUR_COV or r["span"] >= CUR_SPAN or r["vec"] >= th for r in qr["rows"])
        )
        fp_c = sum(
            1 for qr in mis
            if any(r["cov"] >= CUR_COV or r["span"] >= CUR_SPAN or r["vec"] >= th for r in qr["rows"])
        )
        if miss or fp_a == 0 or th in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.80):
            mark = " <-- 漏召回" if miss else (" <-- 无关全拒" if fp_a == 0 else "")
            print(f"{th:>6.2f} | {miss:>10}/29  | {fp_a:>9}/8   | {fp_c:>9}/7{mark}")

    # ---------- 5) 组合网格 ----------
    print("\n==== 组合网格（无关误召回=0 且 相关漏召回=0 的组合）====")
    good = []
    for cov in (0.30, 0.35, 0.40, 0.45, 0.50):
        for span in (0.15, 0.20, 0.25):
            for i in range(30, 81):
                vec = i / 100
                miss = sum(
                    1 for qr in rel
                    if not any(r["true"] and (r["cov"] >= cov or r["span"] >= span or r["vec"] >= vec)
                               for r in qr["rows"])
                )
                fp_a = sum(
                    1 for qr in unr
                    if any(r["cov"] >= cov or r["span"] >= span or r["vec"] >= vec for r in qr["rows"])
                )
                if miss == 0 and fp_a == 0:
                    good.append((cov, span, vec))
    if good:
        for cov, span, vec in good[:40]:
            fp_c = sum(
                1 for qr in mis
                if any(r["cov"] >= cov or r["span"] >= span or r["vec"] >= vec for r in qr["rows"])
            )
            print(f"  cov={cov:.2f} span={span:.2f} vec={vec:.2f} -> 漏召回0 无关误召回0 缺失误通过{fp_c}/7")
    else:
        print("  （无满足『漏召回0 且 无关误召回0』的组合 —— 见可分性结论）")

    # ---------- 6) 小样本声明 ----------
    print("\n[小样本声明] 44 查询 × 18 Chunk，仅代表星云科技语料的可分性，"
          "不构成全系统可靠性验证；答案缺失类（XY_C）语义上与相关类接近，"
          "预期无法由门控区分，应由生成端拒答兜底。")
    print("CALIB_PROBE_DONE")


if __name__ == "__main__":
    main()
