"""Bounded recovery for truncated native Sakana expansions."""

import json
import os
import time
import urllib.request


def token_count(value):
    return value if type(value) is int and value >= 0 else None


def expansion_budget(client, prompt_tokens, native_cap, api_key):
    prompt_tokens = token_count(prompt_tokens)

    if prompt_tokens is None or prompt_tokens <= 0:
        raise ValueError("LENGTH_RECOVERY_PROMPT_USAGE_UNKNOWN")

    request = urllib.request.Request(
        client.base_url.rstrip("/") + "/models",
    )
    request.add_unredirected_header(
        "Authorization", "Bearer " + api_key
    )

    with urllib.request.urlopen(
        request, timeout=min(client.timeout, 30)
    ) as response:
        cards = json.loads(response.read())["data"]

    matches = [
        card for card in cards
        if card.get("id") == client.model
    ]

    if (
        len(matches) != 1
        or type(matches[0].get("max_model_len")) is not int
    ):
        raise ValueError(
            "LENGTH_RECOVERY_CONTEXT_LIMIT_UNVERIFIED"
        )

    context = matches[0]["max_model_len"]

    cap = min(
        2 * native_cap,
        context - prompt_tokens - 128,
    )

    if cap <= native_cap:
        raise ValueError("LENGTH_RECOVERY_NO_CONTEXT_HEADROOM")

    return cap, context


def chat_with_recovery(
    client,
    *,
    stage,
    messages,
    temperature,
    max_tokens,
    node_id,
    parser,
    seed,
    api_key,
):
    if api_key != resolve_api_key(client.base_url):
        raise ValueError("MODEL_CREDENTIAL_MISMATCH")

    request_cap = max_tokens
    context_limit = None

    for retry in range(3):
        client.call_index += 1

        payload = {
            "model": client.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": request_cap,
            "seed": seed + client.call_index,
        }

        request = urllib.request.Request(
            client.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )

        request.add_unredirected_header(
            "Authorization", "Bearer " + api_key
        )

        started = time.perf_counter()

        row = {
            "call_index": client.call_index,
            "stage": stage,
            "node_id": node_id,
            "model": client.model,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "response_accepted": False,
            "recovery_retry_index": retry,
            "native_max_tokens": max_tokens,
            "requested_max_tokens": request_cap,
            "verified_context_limit": context_limit,
            "length_budget_recovery": request_cap != max_tokens,
        }

        client.telemetry.append(row)

        try:
            with urllib.request.urlopen(
                request, timeout=client.timeout
            ) as response:
                raw = response.read()

        except Exception as error:
            row["transport_error"] = type(error).__name__
            raise

        finally:
            row["elapsed_seconds"] = (
                time.perf_counter() - started
            )

        try:
            obj = json.loads(raw)
        except (ValueError, UnicodeError):
            row["response_error"] = "invalid_provider_json"
            raise

        usage = obj.get("usage") or {}
        choices = obj.get("choices") or []

        for field in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
        ):
            row[field] = token_count(usage.get(field))

        row["reasoning_tokens"] = token_count(
            (usage.get("completion_tokens_details") or {})
            .get("reasoning_tokens")
        )

        choice = choices[0] if choices else {}
        finish_reason = choice.get("finish_reason")

        row["finish_reason"] = finish_reason

        content = (
            (choice.get("message") or {}).get("content")
            or ""
        )

        content = str(content).strip()

        try:
            if not choices:
                raise ValueError("SAKANA_LLM_NO_CHOICES")

            if not content:
                raise ValueError("SAKANA_LLM_EMPTY_CONTENT")

            result = parser(content)

            row["response_accepted"] = True

            return result

        except ValueError:
            if (
                retry == 1
                and stage == "expand"
                and choices
                and not content
                and finish_reason == "length"
            ):
                request_cap, context_limit = expansion_budget(
                    client,
                    row["prompt_tokens"],
                    max_tokens,
                    api_key,
                )
                continue

            if retry >= 1:
                raise

    raise RuntimeError("SAKANA_RESPONSE_RETRY_EXHAUSTED")


def resolve_api_key(base_url=None):
    """Resolve a credential bound to the allocation-local model."""
    from merit.backends.native_auth import _request_key

    canonical = os.environ.get("MERIT_OPENAI_API_KEY")

    configured = {
        value for value in (
            canonical,
            os.environ.get("MERIT_LIVE_API_KEY"),
            os.environ.get("MERIT_SAKANA_API_KEY"),
        )
        if value
    }

    if len(configured) > 1:
        raise ValueError("CONFLICTING_MODEL_CREDENTIALS")

    if not configured:
        return "merit-local"

    if not canonical:
        raise ValueError("CANONICAL_MODEL_CREDENTIAL_REQUIRED")

    target = base_url or os.environ.get(
        "MERIT_OPENAI_BASE_URL", ""
    )

    key = _request_key(target)

    if key is None:
        raise ValueError("MODEL_CREDENTIAL_ORIGIN_MISMATCH")

    return key
