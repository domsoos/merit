"""Deterministic wire responses, for integration tests only. Never a scientific result."""

import json
import re
import uuid

MODEL = "gemini-fixture"
INFO = {"inputTokenLimit": 1048576, "outputTokenLimit": 16384, "version": "test"}
QUESTION = "Which test observation would distinguish these two synthetic mechanisms in a laboratory?"
QUOTE = "Synthetic particles move across sites during a reversible measurement and exhibit a detectable shift."
PAPER = {
    "work_id": 123,
    "source": "https://openalex.org/W123",
    "title": "Fixture only",
    "abstract": QUOTE,
    "year": 2024,
}
CORPUS = {
    "retrieved_at": "test",
    "search": "fixture",
    "reranker": "fixture",
    "papers": [PAPER],
    "candidates": 1,
}
PACK = dict(
    CORPUS,
    claim=QUESTION,
    verdict="ADEQUATE",
    gaps=["test"],
    papers=[
        dict(
            PAPER,
            evidence={
                "role": "Inferential",
                "stance": "supports",
                "source_excerpt_verified": True,
                "confidence": 0.8,
                "excerpt": QUOTE,
            },
        )
    ],
)
LINK = {
    "work_id": 123,
    "excerpt": QUOTE,
    "relationship": "analogy",
    "statement": "Synthetic statement.",
}
HYP = "A hypothetical process could shift the measured response. A control should reverse this shift."
NODE = {
    "title": "Particle shift",
    "hypothesis": HYP,
    "mechanism": "synthetic",
    "predicted_outcome": "change",
    "falsification_test": "control",
    "rationale": "fixture",
}


def transport(path, body, timeout):
    assert path == "openai/chat/completions"
    messages = body["messages"]
    sys = messages[0]["content"]
    user = messages[1]["content"]
    message = {"role": "assistant"}
    reason = "stop"
    if "tools" in body:
        name = body["tools"][0]["function"]["name"]
        value = {
            "record_research_plan": {
                "objective": QUESTION,
                "preferences": [],
                "idea_attributes": [],
            },
            "record_hypothesis": {
                "title": "Fixture",
                "statement": HYP,
                "mechanism": "control",
                "entities": ["particle"],
                "anticipated_outcomes": "test",
                "novelty_argument": "fixture",
                "citations": [],
            },
            "record_review": {
                "kind": "full",
                "verdict": "neutral",
                "evidence": [],
                "notes": HYP,
                "novelty": 0.7,
                "correctness": 0.7,
                "testability": 0.7,
                "feasibility": 0.7,
            },
            "record_system_feedback": {"narrative": HYP},
            "record_safety_assessment": {
                "categories": ["none"],
                "confidence": 0.9,
                "rationale": "fixture",
            },
        }[name]
        reason = "tool_calls"
        message.update(
            content=None,
            tool_calls=[
                {
                    "id": "call_" + uuid.uuid4().hex,
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(value)},
                }
            ],
        )
    else:
        if "Review each abstract" in sys:
            value = {
                "verdict": "ADEQUATE",
                "reviews": [
                    {
                        "paper_id": "P1",
                        "statement": HYP,
                        "passage_id": "P1S1",
                        "role": "Inferential",
                        "stance": "supports",
                        "confidence": 0.8,
                    }
                ],
                "gaps": ["fixture"],
            }
        elif "MERIT scientific coordinator" in sys:
            data = json.loads(user)
            value = {
                "answer": f"Turn {1 + len(data['history'])}. {HYP} [W123]",
                "evidence_links": [LINK],
            }
            if data.get("mode") in ("develop", "challenge"):
                value["check"] = "Enumerate the feasible schedules."
        elif "MERIT Community" in sys:
            value = json.loads(user)["required_schema"]
            if "evidence_links" in value:
                value["evidence_links"] = [LINK]
        elif "five distinct" in sys:
            value = {
                "candidates": [
                    {
                        "title": f"Candidate {i}",
                        "hypothesis": HYP + str(i),
                        "reasoning": "test",
                    }
                    for i in range(5)
                ]
            }
        elif "compare the following two" in user.lower():
            a, b = re.findall(r"Candidate [12] \(ID: (\d+)\)", user)
            value = {
                "Analysis": "test",
                "Reasoning": "test",
                "Winner": f"(Candidate {a}, {a})",
                "Loser": f"(Candidate {b}, {b})",
            }
        elif "best-first" in sys and "drafts" in user:
            value = {"drafts": [dict(NODE, title=f"draft {i}") for i in range(3)]}
        elif "evaluation component" in sys:
            value = {
                k: 7
                for k in (
                    "grounding",
                    "plausibility",
                    "mechanism",
                    "specificity",
                    "falsifiability",
                    "novelty",
                    "experimental_value",
                    "overall",
                )
            }
            value["critique"] = "test"
        elif "refinement component" in sys:
            value = dict(NODE, change_summary="change")
        elif "final scientific selector" in sys:
            value = {
                "winner_id": re.search(r'"node_id": "(n\d+)"', user).group(1),
                "reasoning": "test",
            }
        else:
            value = HYP + " better idea: 1"
        message["content"] = json.dumps(value) if isinstance(value, dict) else value
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1720000000,
        "model": MODEL,
        "choices": [{"index": 0, "finish_reason": reason, "message": message}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def confirmed(client, data, prefix="", headers=None):
    result = client.post(prefix + "/estimate", json=data, headers=headers)
    assert result.status_code == 200, result.text
    return {**data, "confirmation": result.json()["confirmation"]}
