"""BM25 sparse vectors (backend/sparse.py). No network."""

import pytest

from rag_application.backend import sparse
from rag_application.config import BM25_AVG_LEN, BM25_B, BM25_K1


def test_tokenize_lowercases_stems_and_drops_stop_words():
    assert sparse.tokenize("The Invoices are payable") == ["invoic", "payabl"]
    assert sparse.tokenize("invoiced") == sparse.tokenize("invoice") == ["invoic"]


def test_tokenize_keeps_codes_whole_as_well_as_their_parts():
    tokens = sparse.tokenize("Contract MSA-2024-0117, probe HXP-20, art. 12.3, EUR 184,000 and ISO/IEC 27001")
    for code in ("msa-2024-0117", "hxp-20", "12.3", "184,000", "iso/iec"):
        assert code in tokens
    for part in ("msa", "2024", "0117", "hxp", "20", "27001"):
        assert part in tokens


def test_words_with_digits_are_not_stemmed():
    assert sparse.tokenize("E04 errors") == ["e04", "error"]


def test_tokenize_normalizes_unicode():
    assert sparse.tokenize("ﬁle") == sparse.tokenize("file")  # ligature


def test_only_stop_words_give_an_empty_query():
    assert sparse.encode_query("what is the").indices == []


def test_token_index_is_stable_and_32_bit():
    # pinned: a different value means stored vectors no longer match queries (re-index needed)
    assert sparse.token_index("invoic") == sparse.token_index("invoic")
    assert 0 <= sparse.token_index("anything") < 2**32
    assert sparse.token_index("msa-2024-0117") == 4269363876


def test_query_vector_has_unit_weight_per_distinct_term():
    v = sparse.encode_query("warranty warranty months")
    assert len(v.indices) == 2 and v.values == [1.0, 1.0]
    assert v.indices == sorted(v.indices)


def test_document_weights_follow_bm25_term_frequency():
    v = sparse.encode_document("warranty warranty months")
    length = 3
    norm = BM25_K1 * (1 - BM25_B + BM25_B * length / BM25_AVG_LEN)
    expected = {
        sparse.token_index("warranti"): 2 * (BM25_K1 + 1) / (2 + norm),
        sparse.token_index("month"): 1 * (BM25_K1 + 1) / (1 + norm),
    }
    assert dict(zip(v.indices, v.values)) == pytest.approx(expected)


def test_repeated_terms_saturate():
    one = sparse.encode_document("fee").values[0]
    ten = sparse.encode_document(" ".join(["fee"] * 10)).values[0]
    assert one < ten < BM25_K1 + 1


def test_longer_chunks_weigh_a_term_less():
    short = sparse.encode_document("fee")
    long_ = sparse.encode_document("fee " + " ".join(f"word{i}" for i in range(500)))
    i = short.indices[0]
    assert dict(zip(long_.indices, long_.values))[i] < short.values[0]


def test_empty_text_gives_an_empty_vector():
    v = sparse.encode_document("")
    assert v.indices == [] and v.values == []


def test_colliding_terms_are_merged(monkeypatch):
    monkeypatch.setattr(sparse, "token_index", lambda token: 7)
    v = sparse.encode_query("alpha beta")
    assert v.indices == [7] and v.values == [2.0]
