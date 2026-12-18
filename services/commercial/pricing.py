"""Standard Gemini Developer API text rates in USD per million tokens."""

from datetime import UTC, datetime
from statistics import median

from merit.community.protocols.contracts import stages

SOURCE = "https://ai.google.dev/gemini-api/docs/pricing"
SNAPSHOT = "2026-12-18"
RATES = {
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-3.1-pro-preview-customtools": (2.00, 12.00),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
}


def rates(model, started=None, prompt=0):
    pair = RATES.get(model)
    if model in {"gemini-3.6-flash", "gemini-3.8-flash"}:
        when = (
            datetime.fromtimestamp(started, UTC)
            if started is not None
            else datetime.now(UTC)
        )
        pair = (0.75, 3.75) if when.year <= 2026 else (1.50, 7.50)
    if (
        model in {"gemini-3.1-pro-preview", "gemini-3.1-pro-preview-customtools"}
        and prompt > 200_000
    ):
        pair = (4.00, 18.00)
    if pair:
        return {"input": pair[0], "output": pair[1]}
    return None


def output_tokens(row):
    """Reconcile both separately counted and already-included reasoning tokens."""
    fields = ("prompt_tokens", "completion_tokens", "total_tokens")
    if not all(type(row.get(k)) is int and row[k] >= 0 for k in fields):
        return None
    output = row["total_tokens"] - row["prompt_tokens"]
    if output < row["completion_tokens"]:
        return None
    return output


def estimate(model, calls):
    """Price each recorded request separately. No assumption about actual billing tier."""
    result = {
        "source": SOURCE,
        "rate_snapshot": SNAPSHOT,
        "basis": "standard_uncached_text",
        "estimated_usd": None,
        "unpriced_calls": 0,
        "by_stage_usd": {},
        "priced_output_tokens": 0,
        "additional_output_tokens": 0,
        "inferred_output_tokens": 0,
        "reported_reasoning_tokens": 0,
    }
    if rates(model) is None:
        result["unpriced_calls"] = len(calls)
        return result
    parts = {}
    for row in calls:
        out = output_tokens(row)
        if out is None:
            result["unpriced_calls"] += 1
            continue
        inp = row["prompt_tokens"]
        extra = out - row["completion_tokens"]
        result["priced_output_tokens"] += out
        result["additional_output_tokens"] += extra
        reasoning = row.get("reasoning_tokens", 0)
        if type(reasoning) is not int or not 0 <= reasoning <= out:
            reasoning = 0
        result["reported_reasoning_tokens"] += reasoning
        # An unmatched residual is an assumption, not a provider classification.
        if extra != reasoning:
            result["inferred_output_tokens"] += extra
        rate = rates(model, row.get("started"), inp)
        stage = row["stage"]
        parts[stage] = parts.get(stage, 0) + inp * rate["input"] + out * rate["output"]
    result["by_stage_usd"] = {k: round(v / 1e6, 9) for k, v in parts.items()}
    if parts or not calls:
        result["estimated_usd"] = round(sum(parts.values()) / 1e6, 9)
    return result


def text_tokens(question, pilot):
    # Local approximation. No prompts or abstracts leave the host for a quote.
    return (len((question + (pilot or "")).encode()) + 3) // 4


def forecast(model, question, pilot, protocol, samples, *, probe=False, fixture=False):
    rate = {"input": 0.0, "output": 0.0} if fixture else rates(model)
    if rate is None:
        return None
    n = len(stages(protocol))
    brief = text_tokens(question, pilot)
    # Approximate copies in the evidence pass, native prompts and community turns.
    copies = 16 + n
    if samples:
        inputs = max(
            brief, round(median(i + (brief - size) * copies for i, o, size in samples))
        )
        outputs = round(median(o for i, o, size in samples))
    else:
        # Planning assumptions for six abstracts, four native runners, and
        # a growing discussion history. No claim of tokenizer precision.
        inputs = 78000 + copies * brief + 4200 * n + 350 * n * (n - 1) // 2
        outputs = 18000 + 1100 * n
        if model == "gemini-4-neon":
            # Cold-start planning allowance for reasoning and native tool loops.
            inputs += 200000
            outputs = 200000 + 6000 * n
    if probe:
        inputs += 200
        outputs += 100
    return {
        "model": model,
        "protocol": protocol,
        "brief_tokens": brief,
        "input_tokens": inputs,
        "completion_tokens": outputs,
        "total_tokens": inputs + outputs,
        "model_check": probe,
        "sample_count": len(samples),
        "rates_per_million_usd": rate,
        "estimated_usd": round(
            (inputs * rate["input"] + outputs * rate["output"]) / 1e6, 9
        ),
        "rate_snapshot": SNAPSHOT,
    }


def retry_plan(model, protocol, calls, failed, budget):
    rate = rates(model)
    if not rate:
        return None
    n = len(stages(protocol))
    rows = [r for r in calls if r["stage"] in failed and output_tokens(r) is not None]
    # Repeat failed stages using observed usage with a floor for early cutoffs.
    heavy = model == "gemini-4-neon"
    inputs = max(
        sum(r["prompt_tokens"] for r in rows), len(failed) * (90000 if heavy else 20000)
    )
    outputs = max(
        sum(output_tokens(r) for r in rows), len(failed) * (60000 if heavy else 5000)
    )
    inputs += n * (12000 if heavy else 6000) + 350 * n * (n - 1) // 2
    outputs += n * (6000 if heavy else 1100)
    extend = budget["token_limit"] < 1500000 and (
        "RUN_BUDGET_EXHAUSTED" in failed.values()
        or inputs + outputs > budget["remaining_tokens"]
        or budget["remaining_requests"] < n + 30
    )
    return {
        "input_tokens": inputs,
        "completion_tokens": outputs,
        "stages": n,
        "estimated_usd": round(
            (inputs * rate["input"] + outputs * rate["output"]) / 1e6, 6
        ),
        "token_limit": 1500000 if extend else budget["token_limit"],
        "request_limit": 150 if extend else budget["request_limit"],
        "prior_requests": len(calls),
    }


def community_plan(model, calls, total, done, budget):
    rate = rates(model)
    if not rate:
        return None
    remaining = total - done
    rows = [
        r for r in calls if r["stage"] == "community" and output_tokens(r) is not None
    ]
    # Include truncations and repairs in the effective per-stage cost.
    divisor = max(1, done)
    inp = remaining * max(16000, sum(r["prompt_tokens"] for r in rows) // divisor)
    out = remaining * max(6000, sum(output_tokens(r) for r in rows) // divisor)
    used = budget["token_limit"] - budget["remaining_tokens"]
    return {
        "completed": done,
        "total": total,
        "remaining": remaining,
        "input_tokens": inp,
        "completion_tokens": out,
        "estimated_usd": round((inp * rate["input"] + out * rate["output"]) / 1e6, 6),
        "token_limit": max(budget["token_limit"], used + 2 * (inp + out) + 250000),
        "request_limit": max(budget["request_limit"], len(calls) + remaining * 4 + 10),
    }
