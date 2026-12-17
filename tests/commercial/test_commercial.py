import copy
import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from fixture import CORPUS, INFO, MODEL, PACK, QUESTION, transport

from merit.community.protocols.community_selftest import check
from services.commercial import app, evidence, provider

HEADERS = {"x-merit": "1"}


def wait(c, url, condition):
    for _ in range(600):
        result = c.get(url).json()
        if condition(result):
            return result
        assert result["science"]["state"] != "FAILED", result["receipt"]
        time.sleep(0.1)
    pytest.fail("No response within one minute")


def test_native_community_and_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "retrieve", lambda *_: CORPUS)

    def server():
        return app.create(
            tmp_path, MODEL, INFO, backend="test_fixture", transport=transport
        )

    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        data = {"question": QUESTION, "request_id": uuid.uuid4().hex, "protocol": "C1"}
        rid = c.post("/runs", json=data).json()["run_id"]
        assert rid == c.post("/runs", json=data).json()["run_id"]
        assert c.post("/runs", json=dict(data, protocol="C2")).status_code == 409
        url = "/runs/" + rid
        status = wait(c, url, lambda r: r["science"]["state"] == "COMPLETED")
        receipt = status["receipt"]
        assert receipt["scientific_revision_id"]
        assert (
            len(receipt["stages"]) == 5
            and len(status["science"]["stages"][0]["output"]["reviews"]) == 3
        )
        assert set(status["science"]["hypotheses"]) == set("ABCD")
        assert set(receipt["native"]) == {"direct", "cosci", "sakana", "robin"}
        for row in receipt["native"].values():
            assert row["observed_evidence_sha256"] == receipt["evidence_sha256"]
            assert row["validated"] and row["exit_status"] == 0
        assert receipt["native"]["robin"]["usage"]["attempts"] == 11
        assert receipt["native"]["sakana"]["usage"]["attempts"] == 11
        assert receipt["native"]["cosci"]["usage"]["attempts"] >= 3
        assert "owner_id" not in json.dumps(status)
        turn = {"text": "Compare two mechanisms.", "request_id": uuid.uuid4().hex}
        assert c.post(url + "/turns", json=turn).json()["state"] == "PENDING"
        c.post(url + "/turns", json=turn)
        wait(c, url, lambda r: r["turns"][0]["state"] == "ANSWERED")
        cookies = c.cookies
    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        assert c.get(url).status_code == 404
        assert c.post(url + "/turns", json=turn).status_code == 404
        c.cookies.update(cookies)
        assert c.get(url).json()["thread_id"] == receipt["thread_id"]
        assert (
            c.post(url + "/turns", json=dict(turn, text="changed")).status_code == 409
        )
        assert (
            c.post(
                url + "/turns",
                json={
                    "text": "Explain that difference.",
                    "request_id": uuid.uuid4().hex,
                },
            ).status_code
            == 202
        )
        done = wait(c, url, lambda r: r["turns"][-1]["state"] == "ANSWERED")
        assert len(done["turns"]) == 2 and done["turns"][1]["answer"].startswith(
            "Turn 2."
        )
        assert done["receipt"]["usage"]["attempts"] == receipt["usage"]["attempts"] + 2
        assert (
            done["receipt"]["scientific_revision_id"]
            == receipt["scientific_revision_id"]
        )
        assert "Compare two mechanisms" not in json.dumps(done["receipt"])


def test_protocols(tmp_path):
    check(app.native.ROOT / "src", tmp_path)


def test_no_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "retrieve", lambda *_: dict(CORPUS, papers=[]))
    with TestClient(
        app.create(tmp_path, MODEL, INFO, backend="test_fixture", transport=transport),
        headers=HEADERS,
    ) as c:
        c.get("/")
        data = {"question": QUESTION, "request_id": uuid.uuid4().hex, "protocol": "C4"}
        assert (
            c.post(
                "/runs", json=data, headers={"Origin": "https://invalid.example"}
            ).status_code
            == 403
        )
        url = "/runs/" + c.post("/runs", json=data).json()["run_id"]
        result = wait(c, url, lambda r: r["science"]["state"] == "NEEDS_EVIDENCE")
        assert not result["can_chat"] and result["receipt"]["usage"]["attempts"] == 0


def test_bad_quotation(tmp_path):
    def bad(*args):
        obj = transport(*args)
        m = obj["choices"][0]["message"]
        m["content"] = m["content"].replace("Synthetic particles", "Forged text")
        return obj

    g = provider.Gemini(tmp_path, MODEL, INFO, backend="test_fixture", transport=bad)
    with pytest.raises(provider.Failure, match="INVALID_EVIDENCE"):
        evidence.review(g, QUESTION, CORPUS)
    assert g.usage()["attempts"] == 3
    with pytest.raises(provider.Failure, match="INVALID_DIALOGUE"):
        evidence.answer(g, PACK, {}, [], {"text": "ask"})


def test_provider_translation(tmp_path, monkeypatch):
    attempts = []

    def send(path, payload, timeout):
        attempts.append(copy.deepcopy(payload))
        data = transport(path, payload, timeout)
        if len(attempts) == 1:
            data["choices"][0]["finish_reason"] = "length"
        return data

    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    g = provider.Gemini(tmp_path, MODEL, INFO, backend="test_fixture", transport=send)
    g.complete(
        "direct",
        {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": "test"},
                {"role": "user", "content": "question"},
            ],
            "seed": 999,
            "max_completion_tokens": 3000,
            "api_key": "should-never-leave",
        },
    )
    assert attempts[1]["max_tokens"] == 6000
    assert "seed" not in attempts[0] and "api_key" not in attempts[0]
    assert g.usage()["known_tokens"] == 30
    g.deadline = 0
    with pytest.raises(provider.Failure, match="DEADLINE"):
        g.complete("direct", {"model": MODEL, "messages": []})


def test_gateway_login_and_session_ownership(tmp_path, monkeypatch):
    from services.commercial import access

    identities = {"workspace=a": ("alice", "csrf-a"), "workspace=b": ("bob", "csrf-b")}
    monkeypatch.setattr(access, "resolve", identities.get)
    monkeypatch.setattr(evidence, "retrieve", lambda *_: dict(CORPUS, papers=[]))
    site = app.create(
        tmp_path, MODEL, INFO, backend="test_fixture", transport=transport, gateway=True
    )
    path = access.PREFIX
    with TestClient(site, base_url=access.ORIGIN) as c:
        assert "auth/globus/login" in c.get(path + "/").text
        assert (
            c.get(
                path + "/config",
                headers={"Authorization": "Bearer fake", "X-User": "alice"},
            ).status_code
            == 401
        )
        c.cookies.set("workspace", "a")
        assert "investigate" in c.get(path + "/").text
        assert c.get(path + "/config").json()["csrf"] == "csrf-a"
        data = {"question": QUESTION, "protocol": "C1", "request_id": uuid.uuid4().hex}
        assert c.post(path + "/runs", json=data).status_code == 403
        headers = {"origin": access.ORIGIN, "X-MERIT-CSRF": "csrf-a"}
        assert (
            c.post(
                path + "/runs",
                json=data,
                headers={**headers, "origin": "https://example.org"},
            ).status_code
            == 403
        )
        rid = c.post(path + "/runs", json=data, headers=headers).json()["run_id"]
        url = path + "/runs/" + rid
        wait(c, url, lambda x: x["science"]["state"] == "NEEDS_EVIDENCE")
        c.cookies.set("workspace", "b")
        assert c.get(url).status_code == 404
        assert not c.get(path + "/config").json()["runs"]
        assert c.post(path + "/runs", json=data, headers=headers).status_code == 403
        c.cookies.clear()
        assert c.get(url).status_code == 401
        assert c.get("/healthz").status_code == 200
