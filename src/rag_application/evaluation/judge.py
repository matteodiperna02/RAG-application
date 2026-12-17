"""LLM-as-judge: grades an answer against the passages it was given and a reference answer.

Prompt, schema and parsing are pure functions; `judge()` makes the call. The rubric is fixed, so
scores of different runs are comparable only with the same judge model and the same rubric: both
are recorded in the report.
"""

import json

JUDGE_RUBRIC_VERSION = 1
SCORES = [1, 2, 3, 4, 5]

JUDGE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "rag_judgement",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["explanation", "faithfulness", "relevance", "correctness"],
            "properties": {
                "explanation": {"type": "string", "description": "Two or three sentences justifying the scores"},
                "faithfulness": {"type": "integer", "enum": SCORES},
                "relevance": {"type": "integer", "enum": SCORES},
                "correctness": {"type": "integer", "enum": SCORES},
            },
        },
    },
}

JUDGE_SYSTEM_PROMPT = """You grade answers produced by a document question-answering system.
Score each criterion from 1 to 5:

faithfulness: is every claim in the answer supported by the passages?
  5 = every claim is supported; 3 = mostly supported, with a minor unsupported detail;
  1 = the main claim is not supported or contradicts the passages.
  Only unsupported or contradicted claims lower faithfulness. Leaving information out does not:
  a short answer whose claims are all supported scores 5.
relevance: does the answer address the question that was asked?
  5 = directly and completely; 3 = partially, or with much irrelevant content; 1 = not at all.
correctness: does the answer agree with the reference answer on what the question asks?
  5 = gives the facts the question asks for, matching the reference (wording may differ, extra correct
      detail is fine); 3 = partly correct, or misses part of what the question explicitly asks;
  1 = wrong, or says the documents don't contain an answer that the reference gives.
  The reference may add context the question doesn't ask for; leaving that out does not lower the score.
  If the reference says the documents don't contain the answer, an answer saying so scores 5,
  and an answer that states facts anyway scores 1.

Judge only what is written. Write the explanation first, then the scores."""


def build_judge_prompt(question: str, reference_answer: str, answer: str, passages: list[str]) -> str:
    numbered = "\n\n".join(f"[{i}] {text}" for i, text in enumerate(passages, start=1))
    return (
        f"Question:\n{question}\n\n"
        f"Reference answer:\n{reference_answer}\n\n"
        f"Passages given to the system:\n{numbered or '(none)'}\n\n"
        f"Answer to grade:\n{answer}"
    )


def parse_judgement(content: str) -> dict:
    """{"faithfulness", "relevance", "correctness": 1-5, "explanation": str}. Raises ValueError if malformed."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        raise ValueError(f"judge reply is not JSON: {content[:200]!r}") from e
    if not isinstance(data, dict):
        raise ValueError("judge reply is not a JSON object")
    out = {"explanation": str(data.get("explanation", ""))}
    for key in ("faithfulness", "relevance", "correctness"):
        value = data.get(key)
        if type(value) is not int or value not in SCORES:
            raise ValueError(f"judge score {key!r} is not 1-5: {value!r}")
        out[key] = value
    return out


def judge(client, model: str, question: str, reference_answer: str, answer: str, passages: list[str]) -> tuple[dict, dict]:
    """(judgement, token usage) for one answer. `client` is an `openai.OpenAI`."""
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[
            {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
            {"role": "user", "content": build_judge_prompt(question, reference_answer, answer, passages)},
        ],
        response_format=JUDGE_FORMAT,
    )
    usage = {"prompt": response.usage.prompt_tokens, "completion": response.usage.completion_tokens}
    return parse_judgement(response.choices[0].message.content), usage
