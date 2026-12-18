"""Prompt building and LLM answer post-processing (backend/answer.py)."""

import json

import pytest

from rag_application.backend.answer import (
    ANSWER_FORMAT,
    SYSTEM_PROMPT,
    attach_quotes,
    build_context_block,
    build_user_prompt,
    parse_answer,
)
from rag_application.backend.custom_types import RAGCitation


def citations(n=3):
    return [RAGCitation(source=f"doc{i}.pdf", page=i, text=f"Passage {i}.") for i in range(1, n + 1)]


# --- parse_answer -----------------------------------------------------------------------------
def test_parse_valid_json():
    evidence = [{"passage": 1, "quote": "A tree is a connected graph."}]
    content = json.dumps({"answer": "  A tree.  ", "evidence": evidence})
    assert parse_answer(content) == ("A tree.", evidence)


def test_parse_invalid_json_returns_raw_text():
    assert parse_answer("  Sorry, plain text ") == ("Sorry, plain text", [])


def test_parse_missing_answer_key():
    content = '{"evidence": []}'
    assert parse_answer(content) == (content, [])


@pytest.mark.parametrize("content", ['{"answer": "x", "evidence": null}', '{"answer": "x"}'])
def test_parse_evidence_null_or_missing(content):
    assert parse_answer(content) == ("x", [])


@pytest.mark.parametrize("content", ["[]", '"text"', "42", "null"])
def test_parse_non_object_json(content):
    assert parse_answer(content) == (content, [])


@pytest.mark.parametrize("evidence", ['"oops"', "{}", "3"])
def test_parse_evidence_not_a_list(evidence):
    assert parse_answer(f'{{"answer": "x", "evidence": {evidence}}}') == ("x", [])


def test_parse_answer_not_a_string():
    content = '{"answer": 42, "evidence": []}'
    assert parse_answer(content) == (content, [])


# --- attach_quotes ----------------------------------------------------------------------------
def test_attach_quotes_by_passage_number():
    cits = citations(3)
    attach_quotes(cits, [{"passage": 1, "quote": "First."}, {"passage": 3, "quote": "Third."}])
    assert [c.quotes for c in cits] == [["First."], [], ["Third."]]


def test_attach_quotes_multiple_on_same_passage():
    cits = citations(3)
    attach_quotes(cits, [{"passage": 2, "quote": "One."}, {"passage": 2, "quote": "Two."}])
    assert cits[1].quotes == ["One.", "Two."]


@pytest.mark.parametrize(
    "entry",
    [
        {"passage": 0, "quote": "Q."},
        {"passage": 4, "quote": "Q."},
        {"passage": -1, "quote": "Q."},
        {"passage": "1", "quote": "Q."},
        {"passage": None, "quote": "Q."},
        {"passage": True, "quote": "Q."},  # bool is a subclass of int: must not mean passage 1
        {"passage": 1.0, "quote": "Q."},
        {"passage": 1, "quote": ""},
        {"passage": 1, "quote": "   "},
        {"passage": 1, "quote": None},
        {"passage": 1, "quote": 42},
        {"quote": "Q."},
        "not a dict",
        None,
    ],
)
def test_attach_quotes_ignores_invalid_entries(entry):
    cits = citations(3)
    attach_quotes(cits, [entry])
    assert all(c.quotes == [] for c in cits)


def test_attach_quotes_strips_whitespace():
    cits = citations(1)
    attach_quotes(cits, [{"passage": 1, "quote": "  A tree.  \n"}])
    assert cits[0].quotes == ["A tree."]


def test_attach_quotes_empty_inputs():
    attach_quotes([], [{"passage": 1, "quote": "Q."}])
    cits = citations(2)
    attach_quotes(cits, [])
    assert all(c.quotes == [] for c in cits)


# --- prompt -----------------------------------------------------------------------------------
def test_context_block_numbering_and_unknown_page():
    block = build_context_block(
        [RAGCitation(source="a.pdf", page=4, text="Alpha."), RAGCitation(source="b.pdf", page=None, text="Beta.")]
    )
    assert block == "[1] (a.pdf, page 4)\nAlpha.\n\n[2] (b.pdf, page ?)\nBeta."


def test_context_block_empty():
    assert build_context_block([]) == ""


def test_user_prompt_contains_question_and_rules():
    prompt = build_user_prompt("What is a tree?", citations(2))
    assert "Question: What is a tree?" in prompt
    assert "Passages:\n[1] (doc1.pdf, page 1)\nPassage 1." in prompt
    assert "In `evidence`, list the sentences you relied on" in prompt
    assert "If the passages don't contain the answer" in prompt


def test_user_prompt_snapshot():
    """The exact prompt. If you change the prompt on purpose, update this string too."""
    cits = [
        RAGCitation(source="a.pdf", page=4, text="A tree is a connected graph without cycles."),
        RAGCitation(source="b.pdf", page=None, text="Paths join vertices."),
    ]
    expected = (
        "Use the following numbered passages to answer the question.\n\nPassages:\n[1] (a.pdf, page 4)\n"
        "A tree is a connected graph without cycles.\n\n[2] (b.pdf, page ?)\nPaths join vertices.\n\n"
        "Question: What is a tree?\n\nAnswer concisely using only the passages above. In `evidence`, "
        "list the sentences you relied on: for each one, the passage number and a quote copied word for "
        "word from that passage (one or two full sentences, no ellipses, no paraphrasing). If the passages "
        "don't contain the answer, say so and leave `evidence` empty."
    )
    assert build_user_prompt("What is a tree?", cits) == expected


def test_system_prompt():
    assert SYSTEM_PROMPT == "You answer questions using only the provided context."


def test_answer_format_schema_is_strict():
    """OpenAI strict mode needs strict=True, every property required and no additional properties."""
    spec = ANSWER_FORMAT["json_schema"]
    assert ANSWER_FORMAT["type"] == "json_schema"
    assert spec["strict"] is True
    schema = spec["schema"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["answer", "evidence"] == list(schema["properties"])
    item = schema["properties"]["evidence"]["items"]
    assert item["additionalProperties"] is False
    assert item["required"] == ["passage", "quote"] == list(item["properties"])
    assert item["properties"]["passage"]["type"] == "integer"


def test_answer_format_roundtrip_with_attach_quotes():
    """A reply shaped like ANSWER_FORMAT goes through parse_answer and attach_quotes end to end."""
    cits = citations(2)
    reply = json.dumps({"answer": "Yes.", "evidence": [{"passage": 2, "quote": "Passage 2."}]})
    answer, evidence = parse_answer(reply)
    attach_quotes(cits, evidence)
    assert answer == "Yes."
    assert cits[1].quotes == ["Passage 2."]


def test_llm_request_body_is_what_the_query_function_sends():
    """Shared by `llm-answer` and the evaluation suite (rag_application/evaluation/runner.py)."""
    from rag_application.backend.answer import ANSWER_FORMAT, SYSTEM_PROMPT, build_user_prompt, llm_request_body
    from rag_application.config import LLM_MAX_TOKENS, LLM_TEMPERATURE

    citations = [RAGCitation(source="a.pdf", page=1, text="Alpha.")]
    body = llm_request_body("Q?", citations)
    assert body == {
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt("Q?", citations)},
        ],
        "response_format": ANSWER_FORMAT,
    }


def test_user_prompt_without_passages_says_so():
    """Every passage below the similarity threshold (ADR-0018): the model is told there is nothing."""
    prompt = build_user_prompt("What is a tree?", [])
    assert "Passages:\n(none: nothing in the documents is close to the question)\n\nQuestion: What is a tree?" in prompt
