"""Prompt and answer handling for the query function.

Pure functions: no Inngest, no OpenAI, no Qdrant, so they can be unit tested
(tests/unit/test_answer.py). The prompt text is pinned by a snapshot test: change both together.
"""

import json

from rag_application.backend.custom_types import RAGCitation
from rag_application.config import LLM_MAX_TOKENS, LLM_TEMPERATURE

# Structured answer: the text plus the exact sentences it relies on, used by the UI to highlight evidence
ANSWER_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "rag_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["answer", "evidence"],
            "properties": {
                "answer": {"type": "string"},
                "evidence": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["passage", "quote"],
                        "properties": {
                            "passage": {"type": "integer", "description": "Number of the passage, e.g. 1 for [1]"},
                            "quote": {"type": "string", "description": "Exact sentence copied from that passage"},
                        },
                    },
                },
            },
        },
    },
}

SYSTEM_PROMPT = "You answer questions using only the provided context."


def build_context_block(citations: list[RAGCitation]) -> str:
    """Numbered passages, so the model can say which one each quote comes from.

    Each one reads "[i] (source, page p)" then the text; the page is "?" when unknown.
    """
    return "\n\n".join(
        f"[{i}] ({c.source}, page {c.page or '?'})\n{c.text}" for i, c in enumerate(citations, start=1)
    )


def build_user_prompt(question: str, citations: list[RAGCitation]) -> str:
    """The user message sent to the LLM."""
    return (
        "Use the following numbered passages to answer the question.\n\n"
        f"Passages:\n{build_context_block(citations) or '(none: nothing in the documents is close to the question)'}\n\n"
        f"Question: {question}\n\n"
        "Answer concisely using only the passages above. "
        "In `evidence`, list the sentences you relied on: for each one, the passage number and a quote "
        "copied word for word from that passage (one or two full sentences, no ellipses, no paraphrasing). "
        "If the passages don't contain the answer, say so and leave `evidence` empty."
    )


def llm_request_body(question: str, citations: list[RAGCitation]) -> dict:
    """The chat completion request for a question, without the model name.

    Shared by the query function (`step.ai.infer`) and the evaluation suite, so both send the same request.
    """
    return {
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(question, citations)},
        ],
        "response_format": ANSWER_FORMAT,
    }


def parse_answer(content: str) -> tuple[str, list]:
    """(answer, evidence) from the model's JSON reply.

    If the reply isn't the expected JSON object, the raw text is the answer and there is no evidence.
    """
    try:
        parsed = json.loads(content)
        answer, evidence = parsed["answer"].strip(), parsed.get("evidence") or []
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        return content.strip(), []
    return answer, evidence if isinstance(evidence, list) else []


def attach_quotes(citations: list[RAGCitation], evidence: list) -> None:
    """Append each quote to the passage it names (1-based). Invalid entries are ignored."""
    for e in evidence:
        if not isinstance(e, dict):
            continue
        i, quote = e.get("passage"), e.get("quote")
        quote = quote.strip() if isinstance(quote, str) else ""
        # type() rather than isinstance(): a JSON `true` is a bool, and bool is a subclass of int
        if type(i) is int and 1 <= i <= len(citations) and quote:
            citations[i - 1].quotes.append(quote)
