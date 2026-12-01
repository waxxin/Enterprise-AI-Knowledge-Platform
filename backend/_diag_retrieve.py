# -*- coding: utf-8 -*-
"""阶段六第四步·召回链路诊断（只读 + 1 次真实 Query Embedding）。临时文件，用后删除。"""
import sys

sys.path.insert(0, ".")
from app.core.config import get_settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.llm import embed_texts  # noqa: E402
from app.models.kb import Chunk, Document  # noqa: E402
from app.rag import RetrievedChunk, retrieve, tokenize  # noqa: E402
from app.rag.relevance import annotate_relevance, build_df, filter_relevant  # noqa: E402
from app.rag.rerank import rerank  # noqa: E402
from app.rag.segmenter import normalize_for_match, segment_content_words  # noqa: E402
from app.vector import get_vector_store  # noqa: E402
from sqlalchemy import or_  # noqa: E402

QUERY = "员工密码需要多久更换一次？"
TENANT, KBS = 1, [1]
settings = get_settings()
print(f"BACKEND={settings.VECTOR_BACKEND} COLL={settings.VECTOR_COLLECTION} "
      f"VEC_TOPK={settings.RETRIEVAL_VECTOR_TOP_K} KW_TOPK={settings.RETRIEVAL_KEYWORD_TOP_K} "
      f"FINAL_K={settings.RETRIEVAL_FINAL_TOP_K}")

db = SessionLocal()

vec = embed_texts([QUERY])[0]
hits = get_vector_store().search(vec, tenant_id=TENANT, kb_ids=KBS, top_k=settings.RETRIEVAL_VECTOR_TOP_K)
print(f"[1] VECTOR_HITS={[(h.chunk_id, round(h.score, 4), h.kb_id) for h in hits]}")

cands = {}
for rank, hit in enumerate(hits, start=1):
    chunk = db.get(Chunk, hit.chunk_id)
    look = "None" if chunk is None else f"tenant={chunk.tenant_id} doc={chunk.document_id}"
    print(f"[2] CHUNK_LOOKUP id={hit.chunk_id} -> {look}")
    if chunk is None or chunk.tenant_id != TENANT:
        continue
    cands[chunk.id] = RetrievedChunk(
        chunk_id=chunk.id, document_id=chunk.document_id, kb_id=hit.kb_id,
        content=chunk.content, score=hit.score, vector_rank=rank)
    cands[chunk.id].meta["vector"] = hit.score

terms = tokenize(QUERY)
doc_ids = [d.id for d in db.query(Document.id)
           .filter(Document.tenant_id == TENANT, Document.kb_id.in_(KBS)).all()]
rows = (db.query(Chunk)
        .filter(Chunk.tenant_id == TENANT, Chunk.document_id.in_(doc_ids or [-1]),
                or_(*[Chunk.content.like(f"%{t}%") for t in terms]))
        .limit(settings.RETRIEVAL_KEYWORD_TOP_K * 4).all())
print(f"[3] TERMS={terms}")
print(f"[3] KB1_DOC_IDS={doc_ids}")
print(f"[4] KEYWORD_RAW={[(c.id, c.document_id, sum(1 for t in terms if t in c.content)) for c in rows]}")

scored = sorted(((sum(1 for t in terms if t in c.content), c) for c in rows), key=lambda x: -x[0])
for rank, (_, c) in enumerate(scored[: settings.RETRIEVAL_KEYWORD_TOP_K], start=1):
    if c.id in cands:
        cands[c.id].keyword_rank = rank
    else:
        cands[c.id] = RetrievedChunk(chunk_id=c.id, document_id=c.document_id, kb_id=1,
                                     content=c.content, score=0.0, keyword_rank=rank)

from app.rag import _RRF_K  # noqa: E402
for cand in cands.values():
    rrf = (1.0 / (_RRF_K + cand.vector_rank) if cand.vector_rank else 0.0) + \
          (1.0 / (_RRF_K + cand.keyword_rank) if cand.keyword_rank else 0.0)
    cand.meta["rrf"] = rrf
ranked = sorted(cands.values(), key=lambda c: -c.meta["rrf"])
print(f"[5] RRF_RANKED={[(c.chunk_id, c.document_id, round(c.meta['rrf'], 4)) for c in ranked]}")

ranked = rerank(QUERY, ranked, terms)
print(f"[6] AFTER_RERANK={[(c.chunk_id, c.document_id, round(c.score, 4)) for c in ranked]}")

scope_contents = [normalize_for_match(r[0]) for r in
                  db.query(Chunk.content).filter(Chunk.document_id.in_(doc_ids or [-1])).all()]
words = segment_content_words(QUERY)
df = build_df(scope_contents, words)
annotate_relevance(ranked, QUERY, df, len(scope_contents))
for c in ranked:
    print(f"[7] META chunk={c.chunk_id} doc={c.document_id} "
          f"cov={c.meta.get('coverage')} span={c.meta.get('span_ratio')} vec={c.meta.get('vector')}")

kept = filter_relevant(ranked)
print(f"[8] KEPT={[c.chunk_id for c in kept]}")
db.close()

db2 = SessionLocal()
final = retrieve(db2, tenant_id=TENANT, kb_ids=KBS, query=QUERY)
print(f"[9] RETRIEVE_RESULT={[(c.chunk_id, c.document_id, round(c.score, 4)) for c in final]}")
db2.close()
print("DIAG2_DONE")
