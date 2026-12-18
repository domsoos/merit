"""Validate Gemini's transport format before handing a response to native Robin."""

import json
import re


class FormatError(ValueError):
    """A fixed code that can be shown in a receipt."""


def contract(messages):
    system, user = (m["content"] for m in messages)
    if "five distinct" in system:
        return {}, (
            'Use a JSON object with key "candidates" containing exactly five objects. '
            "Each needs a distinct short single-line title, a testable hypothesis "
            "of at least 60 characters, and concise reasoning. Use plain text strings "
            "and keep each candidate under 250 words."
        )
    labels = {
        n: f"({title.strip()}, {n})"
        for n, title in re.findall(
            r"\*\*Candidate [12] \(ID: ([0-4])\)\*\*\s+Name: ([^\n]+)", user
        )
    }
    if len(labels) != 2:
        raise FormatError("Unknown Robin comparison")
    return labels, (
        "Use a JSON object with Analysis and Reasoning as concise text strings. "
        "For Winner and Loser use the following two exact strings, once each, "
        "in the order determined by your evaluation. "
        + json.dumps(list(labels.values()))
    )


def normalize(content, labels):
    """Unwrap only lossless format variations. Never infer a winner or fill a field."""
    raw = content.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].removeprefix("json").strip()
    data = json.loads(raw)
    if isinstance(data, str):
        data = json.loads(data)
    if not labels and isinstance(data, list):
        data = {"candidates": data}
    if not isinstance(data, dict):
        raise FormatError("OBJECT_REQUIRED")

    def fields(row, names):
        return isinstance(row, dict) and all(
            isinstance(row.get(k), str) and row[k].strip() for k in names
        )

    if labels:
        if not fields(data, ("Analysis", "Reasoning")):
            raise FormatError("MISSING_COMPARISON")
        for key in ("Winner", "Loser"):
            item = data.get(key)
            if type(item) is int or isinstance(item, str):
                data[key] = labels.get(str(item).strip(), str(item).strip())
            if data.get(key) not in labels.values():
                raise FormatError("INVALID_PAIR_LABEL")
        if data["Winner"] == data["Loser"]:
            raise FormatError("DUPLICATE_LABEL")
    else:
        rows = data.get("candidates")
        if not isinstance(rows, list) or len(rows) != 5:
            raise FormatError("EXPECTED_FIVE")
        for row in rows:
            if not fields(row, ("title", "hypothesis", "reasoning")):
                raise FormatError("INCOMPLETE_CANDIDATE")
            if (
                len(row["title"].splitlines()) != 1
                or not 60 <= len(row["hypothesis"].strip()) <= 12000
            ):
                raise FormatError("INVALID_CANDIDATE")
        if len({r["title"].strip() for r in rows}) != 5:
            raise FormatError("DUPLICATE_TITLE")
    return json.dumps(data, ensure_ascii=False)
