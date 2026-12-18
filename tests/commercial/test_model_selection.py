import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from fixture import INFO, QUESTION, confirmed

from services.commercial import app, evidence, pricing, provider

DEFAULT = "gemini-3.1-flash-lite"
ALT = "gemini-3.5-flash-lite"


def test_catalog_filters_and_paginates(monkeypatch):
    def page(path):
        def item(name):
            return {
                **INFO,
                "name": "models/" + name,
                "supportedGenerationMethods": ["generateContent"],
            }

        if "pageToken" in path:
            assert path.endswith("pageToken=x%2By")
            return {
                "models": [
                    item(ALT),
                    item("gemini-3.8-flash-tts"),
                    item("gemini-flash-latest"),
                ]
            }
        return {
            "models": [
                item(DEFAULT),
                item(DEFAULT + "-image"),
                dict(
                    item("gemini-3.6-flash"),
                    supportedGenerationMethods=["embedContent"],
                ),
            ],
            "nextPageToken": "x+y",
        }

    monkeypatch.setattr(provider, "google", page)
    assert provider.discover() == {DEFAULT: INFO, ALT: INFO}


def row(i, o):
    return {
        "prompt_tokens": i,
        "completion_tokens": o,
        "total_tokens": i + o,
        "stage": "community",
    }


def test_rate_and_partial_cost():
    calls = [row(110000, 18859), {"stage": "unknown"}]
    cost = pricing.estimate(DEFAULT, calls)
    assert cost["estimated_usd"] == pytest.approx(0.0557885)
    assert cost["by_stage_usd"]["community"] == cost["estimated_usd"]
    assert cost["unpriced_calls"] == 1
    assert pricing.estimate("gemini-unknown", calls)["estimated_usd"] is None
    assert pricing.estimate(DEFAULT, [{"stage": "unknown"}])["estimated_usd"] is None
    assert pricing.estimate(
        "gemini-3.1-pro-preview", [row(200000, 100), row(200001, 100)]
    )["estimated_usd"] == pytest.approx(1.203004)
    assert pricing.rates("gemini-3.8-flash", 1798761599)["input"] == 0.75
    assert pricing.rates("gemini-3.8-flash", 1798761600)["input"] == 1.5


def wait_terminal(c, url):
    for _ in range(100):
        result = c.get(url).json()
        if result["science"]["state"] in ("FAILED", "NEEDS_EVIDENCE"):
            return result
        time.sleep(0.02)
    pytest.fail("No final state")


def test_alternate_model_probed_and_pinned(tmp_path, monkeypatch):
    calls = []

    def send(path, payload, timeout):
        calls.append(payload["model"])
        assert QUESTION not in json.dumps(payload)
        msg = {"content": json.dumps({"label": "opal" if len(calls) == 1 else "opal2"})}
        if "tools" in payload:
            msg = {
                "tool_calls": [
                    {
                        "function": {
                            "name": "record_test",
                            "arguments": '{"label":"opal"}',
                        }
                    }
                ]
            }
        return {
            "model": ALT,
            "choices": [{"message": msg, "finish_reason": "stop"}],
            "usage": row(10, 5),
        }

    monkeypatch.setattr(
        evidence,
        "retrieve",
        lambda *_: {
            "papers": [],
            "candidates": 0,
            "reranker": "fixture",
            "retrieved_at": "fixture",
        },
    )
    with TestClient(
        app.create(tmp_path, DEFAULT, INFO, models={ALT: INFO}, transport=send),
        headers={"x-merit": "1"},
    ) as c:
        c.get("/")
        assert [m["verified"] for m in c.get("/config").json()["models"]] == [
            True,
            False,
        ]
        data = {
            "model": ALT,
            "question": QUESTION,
            "request_id": uuid.uuid4().hex,
            "protocol": "C1",
        }
        assert c.post("/runs", json=dict(data, model="fake")).status_code == 422
        url = "/runs/" + c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        result = wait_terminal(c, url)
        assert result["science"]["state"] == "NEEDS_EVIDENCE"
        assert result["receipt"]["model"] == ALT
        assert result["receipt"]["cost"]["estimated_usd"] == pytest.approx(0.0000465)
        assert calls == [ALT] * 3
        assert c.get("/config").json()["model"] == DEFAULT
        assert c.post("/runs", json=dict(data, model=DEFAULT)).status_code == 409


def test_unavailable_model_never_receives_brief(tmp_path, monkeypatch):
    def denied(path, payload, timeout):
        assert QUESTION not in json.dumps(payload)
        raise provider.Failure("GEMINI_HTTP_404")

    monkeypatch.setattr(
        evidence, "retrieve", lambda *_: pytest.fail("unexpected search")
    )
    with TestClient(
        app.create(tmp_path, DEFAULT, INFO, models={ALT: INFO}, transport=denied),
        headers={"x-merit": "1"},
    ) as c:
        c.get("/")
        data = {
            "model": ALT,
            "question": QUESTION,
            "request_id": uuid.uuid4().hex,
            "protocol": "C1",
        }
        url = "/runs/" + c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        result = wait_terminal(c, url)
        assert result["science"]["error"] == "GEMINI_HTTP_404"
        assert result["receipt"]["cost"]["unpriced_calls"] == 1
        assert [m["id"] for m in c.get("/config").json()["models"]] == [DEFAULT]


def test_cost_gate_is_bound_to_inputs_user_and_expiry(tmp_path, monkeypatch):
    send_calls = []

    def send(*args):
        send_calls.append(args)
        raise provider.Failure("UNEXPECTED")

    monkeypatch.setattr(
        evidence,
        "retrieve",
        lambda *_: {
            "papers": [],
            "candidates": 0,
            "reranker": "fixture",
            "retrieved_at": "fixture",
        },
    )
    with TestClient(
        app.create(tmp_path, DEFAULT, INFO, models={ALT: INFO}, transport=send),
        headers={"x-merit": "1"},
    ) as c:
        c.get("/")
        data = {
            "model": DEFAULT,
            "question": QUESTION,
            "request_id": uuid.uuid4().hex,
            "protocol": "C1",
        }
        assert c.post("/runs", json=data).status_code == 409
        quote = c.post("/estimate", json=data).json()
        assert quote["forecast"]["estimated_usd"] > 0
        assert not list(tmp_path.glob("*/manifest.json"))
        payload = dict(data, confirmation=quote["confirmation"])
        for k, v in [
            ("model", ALT),
            ("question", "other goal"),
            ("pilot", "new pilot"),
            ("focus", "algorithms"),
            ("protocol", "C4"),
            ("search", "test"),
            ("request_id", uuid.uuid4().hex),
        ]:
            assert c.post("/runs", json={**payload, k: v}).status_code == 409
        cookie = c.cookies.get("merit_local")
        c.cookies.clear()
        c.get("/")
        assert c.post("/runs", json=payload).status_code == 409
        c.cookies.clear()
        c.cookies.set("merit_local", cookie)
        assert not send_calls
        with monkeypatch.context() as local:
            clock = time.monotonic()
            local.setattr(app.time, "monotonic", lambda: clock + 601)
            assert c.post("/runs", json=payload).status_code == 409
        payload = confirmed(c, data)
        first = c.post("/runs", json=payload)
        assert first.status_code == 202
        assert c.post("/runs", json=payload).json() == first.json()
        done = wait_terminal(c, "/runs/" + first.json()["run_id"])
        assert done["receipt"]["forecast"] == quote["forecast"]
        assert not send_calls


def test_quote_history_and_protocol():
    small = pricing.forecast(DEFAULT, "test", None, "C1", [])
    assert (
        pricing.forecast(DEFAULT, "test", None, "C4", [])["estimated_usd"]
        > small["estimated_usd"]
    )
    assert (
        pricing.forecast(DEFAULT, "test" * 100, None, "C1", [])["input_tokens"]
        > small["input_tokens"]
    )
    hist = pricing.forecast(DEFAULT, "test", None, "C1", [(110000, 18859, 1)])
    assert hist["total_tokens"] == 128859
    assert hist["estimated_usd"] == pytest.approx(0.0557885)
    assert pricing.forecast("gemini-unknown", "test", None, "C1", []) is None


def test_legacy_pro_total_with_unclassified_output():
    saved = dict(row(78069, 12075), total_tokens=122764)
    cost = pricing.estimate("gemini-3.1-pro-preview", [saved])
    assert cost["estimated_usd"] == pytest.approx(0.692478)
    assert cost["priced_output_tokens"] == 44695
    assert cost["additional_output_tokens"] == cost["inferred_output_tokens"] == 32620
    assert cost["unpriced_calls"] == 0
    assert saved["completion_tokens"] == 12075


@pytest.mark.parametrize("completion", [5, 12])
def test_reported_reasoning_counts_once(tmp_path, completion):
    def send(*_):
        return {
            "model": DEFAULT,
            "choices": [{"finish_reason": "stop"}],
            "usage": dict(
                row(10, completion),
                total_tokens=22,
                completion_tokens_details={"reasoning_tokens": 7},
            ),
        }

    g = provider.Gemini(tmp_path, DEFAULT, INFO, transport=send)
    g._send("community", {"max_tokens": 100}, 10)
    cost = pricing.estimate(DEFAULT, app.read(tmp_path / "usage.json"))
    assert cost["reported_reasoning_tokens"] == 7
    assert cost["priced_output_tokens"] == 12
    assert cost["inferred_output_tokens"] == 0
    assert cost["estimated_usd"] == pytest.approx(0.0000205)


def test_partial_estimate_excludes_invalid_and_pending_rows():
    calls = [
        dict(row(20, 10), total_tokens=25),
        {"stage": "community", "status": "in_flight"},
        dict(row(10, 5), total_tokens=22),
    ]
    cost = pricing.estimate(DEFAULT, calls)
    assert cost["unpriced_calls"] == 2
    assert cost["priced_output_tokens"] == 12
    assert cost["estimated_usd"] == pytest.approx(0.0000205)
