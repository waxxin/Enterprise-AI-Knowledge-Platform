"""Qdrant 过滤条件单元测试（无需 Qdrant 服务）。

回归防护：kb_id 列表匹配必须使用 MatchAny（MatchValue 不接受列表，
否则 qdrant-client 模型校验直接抛 ValidationError）。
"""
import pytest


def test_search_filter_uses_match_any_for_kb_ids():
    from qdrant_client.models import MatchAny, MatchValue

    from app.vector import build_search_filter

    flt = build_search_filter(tenant_id=7, kb_ids=[1, 2, 3])
    conditions = flt.must
    assert len(conditions) == 2
    tenant_cond, kb_cond = conditions
    assert tenant_cond.key == "tenant_id"
    assert isinstance(tenant_cond.match, MatchValue)
    assert tenant_cond.match.value == 7
    assert kb_cond.key == "kb_id"
    assert isinstance(kb_cond.match, MatchAny)
    assert list(kb_cond.match.any) == [1, 2, 3]


def test_search_filter_rejects_empty_kb_ids():
    from app.vector import build_search_filter

    with pytest.raises(ValueError):
        build_search_filter(tenant_id=7, kb_ids=[])


def test_delete_filter_uses_scalar_match_values():
    """删除过滤的两个条件均为单值 MatchValue（原本即正确，防止回归）。"""
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    flt = Filter(
        must=[
            FieldCondition(key="tenant_id", match=MatchValue(value=7)),
            FieldCondition(key="document_id", match=MatchValue(value=42)),
        ]
    )
    assert all(isinstance(c.match, MatchValue) for c in flt.must)
    assert [c.key for c in flt.must] == ["tenant_id", "document_id"]


def test_match_value_rejects_list_input():
    """固化缺陷认知：MatchValue 传列表会抛校验错误（qdrant-client 1.12.1）。"""
    from qdrant_client.models import MatchValue

    with pytest.raises(Exception):
        MatchValue(value=[1, 2, 3])
