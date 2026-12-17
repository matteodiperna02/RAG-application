"""LLM-as-judge prompt, schema and parsing (rag_application/evaluation/judge.py)."""

import json
from types import SimpleNamespace

import pytest

from rag_application.evaluation import judge


def test_schema_is_strict_and_scores_are_enumerated():
    schema = judge.JUDGE_FORMAT["json_schema"]
    assert schema["strict"] is True
    props = schema["schema"]["properties"]
    assert set(schema["schema"]["required"]) == set(props)
    assert schema["schema"]["additionalProperties"] is False
    for key in ("faithfulness", "relevance", "correctness"):
        assert props[key]["enum"] == [1, 2, 3, 4, 5]
    # the explanation comes first, so the model reasons before scoring
    assert schema["schema"]["required"][0] == "explanation"


def test_rubric_separates_omissions_from_unsupported_claims():
    assert "Leaving information out does not" in judge.JUDGE_SYSTEM_PROMPT
    assert "leaving that out does not lower the score" in judge.JUDGE_SYSTEM_PROMPT


def test_prompt_contains_every_part():
    prompt = judge.build_judge_prompt("Q?", "Ref.", "Ans.", ["first passage", "second passage"])
    for part in ("Q?", "Ref.", "Ans.", "[1] first passage", "[2] second passage"):
        assert part in prompt
    assert "(none)" in judge.build_judge_prompt("Q?", "Ref.", "Ans.", [])


def test_parse_judgement():
    content = json.dumps({"explanation": "ok", "faithfulness": 5, "relevance": 4, "correctness": 3})
    assert judge.parse_judgement(content) == {"explanation": "ok", "faithfulness": 5, "relevance": 4, "correctness": 3}


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[1, 2]",
        json.dumps({"faithfulness": 6, "relevance": 4, "correctness": 3}),
        json.dumps({"faithfulness": True, "relevance": 4, "correctness": 3}),
        json.dumps({"faithfulness": "5", "relevance": 4, "correctness": 3}),
        json.dumps({"relevance": 4, "correctness": 3}),
    ],
)
def test_parse_judgement_rejects_malformed_replies(content):
    with pytest.raises(ValueError):
        judge.parse_judgement(content)


def test_judge_sends_the_rubric_and_returns_usage():
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        content = json.dumps({"explanation": "fine", "faithfulness": 5, "relevance": 5, "correctness": 4})
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    verdict, usage = judge.judge(client, "judge-model", "Q?", "Ref.", "Ans.", ["p"])
    assert verdict["correctness"] == 4
    assert usage == {"prompt": 100, "completion": 20}
    (call,) = calls
    assert call["model"] == "judge-model" and call["temperature"] == 0
    assert call["messages"][0]["content"] == judge.JUDGE_SYSTEM_PROMPT
    assert call["response_format"] == judge.JUDGE_FORMAT
