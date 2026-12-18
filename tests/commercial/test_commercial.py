import copy
import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from fixture import CORPUS, INFO, MODEL, PACK, QUESTION, confirmed, transport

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


LONG_BRIEF = (
    "# Long research brief\n"
    + ("Test the hypothesis for κ ≤ (1+ε) with a matched control.\n" * 110)
    + "Verify the last requested comparison."
)


PILOT = "How could we measure a change in transport when only placement changes?"


@pytest.mark.parametrize(
    ("question", "pilot"),
    [(QUESTION, None), (LONG_BRIEF, None), (LONG_BRIEF, PILOT)],
    ids=["short", "long", "pilot"],
)
def test_native_community_and_restart(tmp_path, monkeypatch, question, pilot):
    targets = []

    def retrieve(target, search):
        targets.append(target)
        return CORPUS

    monkeypatch.setattr(evidence, "retrieve", retrieve)

    def server():
        return app.create(
            tmp_path, MODEL, INFO, backend="test_fixture", transport=transport
        )

    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        data = {"question": question, "request_id": uuid.uuid4().hex, "protocol": "C1"}
        if question == LONG_BRIEF:
            data["focus"] = "algorithms"
        if pilot:
            data["pilot"] = pilot
        rid = c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        assert rid == c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        assert c.post("/runs", json=dict(data, protocol="C2")).status_code == 409
        url = "/runs/" + rid
        status = wait(c, url, lambda r: r["science"]["state"] == "COMPLETED")
        assert status["question"] == question
        assert targets == [pilot or question]
        assert status["pilot"] == pilot
        goal = json.loads((tmp_path / rid / "request.json").read_text())["goal"]
        receipt = status["receipt"]
        if pilot:
            assert c.post("/runs", json=dict(data, pilot=None)).status_code == 409
            assert pilot in goal and goal.endswith(question)
            assert receipt["review_scope"] == "pilot"
            assert receipt["review_policy"] == "algorithm-pilot-v1"
            assert pilot not in json.dumps(receipt)
        else:
            assert goal == question
            assert receipt["review_scope"] == "full_brief"
        assert receipt["scientific_revision_id"]
        assert receipt["focus"] == data.get("focus", "materials")
        req = json.loads(
            (
                tmp_path / rid / "community/05-synthesis-coordinator/request.json"
            ).read_text()
        )
        assert json.loads(req["user_prompt"])["context"]["scientific_question"] == goal
        policy = json.loads(req["user_prompt"])["context"]["novelty_policy"]
        assert receipt["novelty_policy_sha256"] == app.fingerprint(policy)
        assert ("new materials" in req["system_prompt"]) == (question == QUESTION)
        assert ("proof obligations" in req["system_prompt"]) == (question == LONG_BRIEF)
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
        assert done["question"] == question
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
        url = "/runs/" + c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        result = wait(c, url, lambda r: r["science"]["state"] == "NEEDS_EVIDENCE")
        assert not result["can_chat"] and result["receipt"]["usage"]["attempts"] == 0


def test_bad_quotation(tmp_path):
    def bad(*args):
        obj = transport(*args)
        m = obj["choices"][0]["message"]
        v = json.loads(m["content"])
        if "reviews" in v:
            v["reviews"][0]["excerpt"] = "Forged text"
        else:
            v["evidence_links"][0]["excerpt"] = "Forged text"
        m["content"] = json.dumps(v)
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
        rid = c.post(
            path + "/runs", json=confirmed(c, data, path, headers), headers=headers
        ).json()["run_id"]
        url = path + "/runs/" + rid
        wait(c, url, lambda x: x["science"]["state"] == "NEEDS_EVIDENCE")
        c.cookies.set("workspace", "b")
        assert c.get(url).status_code == 404
        assert not c.get(path + "/config").json()["runs"]
        assert c.post(path + "/runs", json=data, headers=headers).status_code == 403
        c.cookies.clear()
        assert c.get(url).status_code == 401
        assert c.get("/healthz").status_code == 200


def test_brief_limits():
    from pydantic import ValidationError

    base = {"request_id": uuid.uuid4().hex, "protocol": "C1"}
    assert app.Start(question="a" * 12000, **base).question == "a" * 12000
    with pytest.raises(ValidationError):
        app.Start(question="a" * 12001, **base)
    with pytest.raises(ValidationError):
        app.Turn(text="a" * 2001, request_id=base["request_id"])


def test_passage_selection_and_targeted_repair(tmp_path):
    source = copy.deepcopy(CORPUS)
    a = source["papers"][0]
    a["work_id"] = 1000000001
    b = dict(
        a,
        work_id=1000000002,
        abstract="First statement with exact Unicode ∑. A second test with κ and ε.",
    )
    source["papers"].append(b)
    attempts = []

    def respond(path, body, timeout):
        attempts.append(copy.deepcopy(body))
        result = transport(path, body, timeout)
        m = result["choices"][0]["message"]
        data = json.loads(m["content"])
        first = data["reviews"][0]
        data["reviews"].insert(
            0,
            dict(
                first,
                paper_id="P2",
                passage_id="P1S1" if len(attempts) == 1 else "P2S2",
            ),
        )
        m["content"] = json.dumps(data)
        return result

    g = provider.Gemini(
        tmp_path, MODEL, INFO, backend="test_fixture", transport=respond
    )
    pack = evidence.review(g, QUESTION, source)
    assert len(attempts) == 2
    assert "SELECT_LISTED_PASSAGE_P2" in attempts[1]["messages"][-1]["content"]
    assert pack["verdict"] == "ADEQUATE"
    assert pack["papers"][0]["work_id"] == 1000000002
    assert pack["papers"][0]["evidence"]["excerpt"] == "A second test with κ and ε."
    assert pack["papers"][1]["work_id"] == 1000000001
    assert pack["papers"][1]["evidence"]["excerpt"] == a["abstract"]


@pytest.mark.parametrize(
    "defect,reason",
    [
        ("duplicate", "REVIEW_EACH_PAPER_ONCE"),
        ("confidence", "CONFIDENCE_MUST_BE_NUMBER_0_TO_1_P1"),
        ("passage_id", "SELECT_LISTED_PASSAGE_P1"),
        ("work_id", "SOURCE_MISMATCH_P1"),
    ],
)
def test_invalid_review_never_reaches_generation(tmp_path, defect, reason):
    def respond(*args):
        result = transport(*args)
        m = result["choices"][0]["message"]
        data = json.loads(m["content"])
        if defect == "duplicate":
            data["reviews"] *= 2
        else:
            data["reviews"][0][defect] = "arbitrary untrusted text"
        m["content"] = json.dumps(data)
        return result

    g = provider.Gemini(
        tmp_path, MODEL, INFO, backend="test_fixture", transport=respond
    )
    with pytest.raises(provider.Failure, match=reason) as error:
        evidence.review(g, QUESTION, CORPUS)
    assert "untrusted" not in str(error.value)
    assert g.usage()["attempts"] == 3


def test_background_only_review_pauses(tmp_path):
    def respond(*args):
        result = transport(*args)
        m = result["choices"][0]["message"]
        m["content"] = m["content"].replace("Inferential", "Background")
        return result

    g = provider.Gemini(
        tmp_path, MODEL, INFO, backend="test_fixture", transport=respond
    )
    assert evidence.review(g, QUESTION, CORPUS)["verdict"] == "NEEDS_EVIDENCE"


@pytest.mark.parametrize("pilot", [None, PILOT])
def test_algorithm_pause_preserves_sources_and_dialogue(tmp_path, monkeypatch, pilot):
    monkeypatch.setattr(evidence, "retrieve", lambda *_: CORPUS)
    prompts = []

    def paused(path, payload, timeout):
        prompt = payload["messages"][0]["content"]
        prompts.append(prompt)
        response = transport(path, payload, timeout)
        if "Review each abstract" in prompt:
            message = response["choices"][0]["message"]
            assert json.loads(payload["messages"][1]["content"])["question"] == (
                pilot or LONG_BRIEF
            )
            review = json.loads(message["content"])
            review.update(verdict="NEEDS_EVIDENCE", gaps=["Missing comparator."])
            message["content"] = json.dumps(review)
        return response

    with TestClient(
        app.create(tmp_path, MODEL, INFO, backend="test_fixture", transport=paused),
        headers=HEADERS,
    ) as c:
        c.get("/")
        data = {
            "question": LONG_BRIEF,
            "focus": "algorithms",
            "protocol": "C1",
            "search": "compiler benchmarks",
            "pilot": pilot,
            "request_id": uuid.uuid4().hex,
        }
        url = "/runs/" + c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        result = wait(c, url, lambda r: r["science"]["state"] == "NEEDS_EVIDENCE")
        assert result["can_chat"] and result["search"] == data["search"]
        assert result["receipt"]["review_policy"] == (
            "algorithm-pilot-v1" if pilot else "algorithm-hypothesis-v1"
        )
        assert not result["receipt"]["native"] and len(prompts) == 1
        assert "falsifiable comparison" in prompts[0]
        turn = {"text": "What could we compare?", "request_id": uuid.uuid4().hex}
        assert c.post(url + "/turns", json=turn).status_code == 202
        done = wait(c, url, lambda r: r["turns"][0]["state"] == "ANSWERED")
        assert "paused before generation" in prompts[-1]
        assert "comparator and evaluation scope" in prompts[-1]
        assert done["science"] == result["science"]


def test_robin_retries_malformed_and_truncated(tmp_path, monkeypatch):
    attempts = []

    def adapter(path, payload, timeout):
        attempts.append(copy.deepcopy(payload))
        data = transport(path, payload, timeout)
        choice = data["choices"][0]
        if len(attempts) == 1:
            choice["finish_reason"] = "length"
        elif len(attempts) == 2:
            choice["message"]["content"] = '{"candidates": ['
        else:
            raw = json.loads(choice["message"]["content"])["candidates"]
            choice["message"]["content"] = "```json\n" + json.dumps(raw) + "\n```"
        return data

    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    g = provider.Gemini(
        tmp_path, MODEL, INFO, backend="test_fixture", transport=adapter
    )
    request = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "five distinct"},
            {"role": "user", "content": "generate"},
        ],
    }
    result = g.complete("robin", request)
    assert (
        len(json.loads(result["choices"][0]["message"]["content"])["candidates"]) == 5
    )
    assert g.usage()["attempts"] == 3
    assert attempts[1]["max_tokens"] == 8192
    assert "TRUNCATED" in attempts[1]["messages"][-1]["content"]
    assert "INVALID_JSON" in attempts[2]["messages"][-1]["content"]
    assert request["messages"][-1]["content"] == "generate"


def test_robin_explicit_pair_only():
    from services.commercial.robin_format import normalize

    labels = {"1": "(First, 1)", "3": "(Third, 3)"}
    row = {"Analysis": "comparison", "Reasoning": "reason", "Winner": 3, "Loser": 1}
    assert json.loads(normalize(json.dumps(row), labels))["Winner"] == labels["3"]
    for bad in [1, 2, "(First, 3)", None]:
        with pytest.raises(ValueError):
            normalize(json.dumps(dict(row, Winner=bad)), labels)


def test_retry_saved_native_after_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "retrieve", lambda *_: CORPUS)
    original_runner = app.native.run_one

    def fail_robin(stage, folder, gemini, evidence):
        if stage != "robin":
            return original_runner(stage, folder, gemini, evidence)
        record = {
            "system": stage,
            "validated": False,
            "error": "TRUNCATED_OR_MALFORMED_COMPLETION",
        }
        app.write(folder / stage / "receipt.json", record)
        return record

    monkeypatch.setattr(app.native, "run_one", fail_robin)

    def server():
        return app.create(
            tmp_path, MODEL, INFO, backend="test_fixture", transport=transport
        )

    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        cookies = c.cookies
        data = {"question": QUESTION, "protocol": "C1", "request_id": uuid.uuid4().hex}
        rid = c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        url = "/runs/" + rid
        failed = wait(c, url, lambda r: r["science"]["state"] == "FAILED")
        assert failed["can_retry_native"]
        before = failed["receipt"]
    monkeypatch.setattr(app.native, "run_one", original_runner)
    monkeypatch.setattr(
        evidence, "retrieve", lambda *_: pytest.fail("repeated retrieval")
    )
    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        retry = url + "/retry-native"
        assert c.post(retry, json={}).status_code == 404
        c.cookies.update(cookies)
        proposal = tmp_path / rid / "direct" / "proposal.json"
        saved = app.read(proposal)
        app.write(proposal, {"hypothesis": "changed"})
        assert c.post(retry, json={}).status_code == 409
        app.write(proposal, saved)
        assert c.post(retry, json={}).status_code == 202
        assert c.post(retry, json={}).status_code == 409
        done = wait(c, url, lambda r: r["science"]["state"] == "COMPLETED")
        after = done["receipt"]
        assert after["evidence_sha256"] == before["evidence_sha256"]
        for name in ("direct", "sakana", "cosci"):
            assert before["native"][name] == after["native"][name]
        assert after["native"]["robin"]["validated"]
        assert after["usage"]["attempts"] == before["usage"]["attempts"] + 11 + 5
        assert (
            after["native_retries"][0]["prior_failures"]["robin"]
            == before["native"]["robin"]
        )
        assert not done["can_retry_native"]


def test_reconvene(tmp_path, monkeypatch):
    calls = []
    native_feedback = set()
    original = provider.Gemini.complete

    def track(self, stage, request, *args):
        if (
            stage in app.native.RUNNERS
            and "Test the proposed counterexample." in json.dumps(request)
        ):
            native_feedback.add(stage)
        return original(self, stage, request, *args)

    monkeypatch.setattr(provider.Gemini, "complete", track)

    def observed(path, body, timeout):
        calls.append(body)
        return transport(path, body, timeout)

    monkeypatch.setattr(evidence, "retrieve", lambda *_: CORPUS)

    def server():
        return app.create(
            tmp_path, MODEL, INFO, backend="test_fixture", transport=observed
        )

    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        data = {
            "question": LONG_BRIEF,
            "pilot": PILOT,
            "focus": "algorithms",
            "search": "test search",
            "protocol": "C4",
            "request_id": uuid.uuid4().hex,
        }
        rid = c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        url = "/runs/" + rid
        revision = dict(
            data,
            protocol="C3",
            request_id=uuid.uuid4().hex,
            parent_run=rid,
            feedback="Test the proposed counterexample.",
        )
        assert c.post("/estimate", json=revision).status_code == 409
        parent = wait(c, url, lambda r: r["science"]["state"] == "COMPLETED")
        for i, mode in enumerate(["develop", "challenge"]):
            turn = {
                "request_id": uuid.uuid4().hex,
                "text": "Construct a schedule for " + mode,
                "mode": mode,
            }
            assert c.post(url + "/turns", json=turn).status_code == 202
            assert (
                c.post(url + "/turns", json=dict(turn, mode="discuss")).status_code
                == 409
            )
            done = wait(c, url, lambda r: r["turns"][-1]["state"] == "ANSWERED")
            assert (
                done["turns"][i]["check"]
                and done["receipt"]["turns"][i]["mode"] == mode
            )
            assert "active task" in calls[-1]["messages"][0]["content"]
            if not i:
                revision["source_turn"] = turn["request_id"]
        monkeypatch.setattr(
            evidence, "retrieve", lambda *_: pytest.fail("Second retrieval")
        )
        cookies = dict(c.cookies)
        c.cookies.clear()
        c.get("/")
        assert c.post("/estimate", json=revision).status_code == 404
        c.cookies.clear()
        c.cookies.update(cookies)
        n = len(calls)
        for bad in [
            {"source_turn": uuid.uuid4().hex},
            {"feedback": None},
            {"pilot": None},
            {"protocol": "C4"},
            {"focus": "materials"},
            {"parent_run": None},
        ]:
            assert c.post("/estimate", json=dict(revision, **bad)).status_code == 422
        assert c.post("/runs", json=revision).status_code == 409
        payload = confirmed(c, revision)
        assert (
            c.post("/runs", json=dict(payload, feedback="changed")).status_code == 409
        )
        assert len(calls) == n
        child = c.post("/runs", json=payload).json()["run_id"]
        assert child != rid and c.post("/runs", json=payload).json()["run_id"] == child
        child_url = "/runs/" + child
        result = wait(c, child_url, lambda r: r["science"]["state"] == "COMPLETED")
        rec = result["receipt"]
        assert rec["parent_revision"] == parent["receipt"]["scientific_revision_id"]
        assert (
            rec["source_turn"] == revision["source_turn"] and rec["parent_run"] == rid
        )
        assert rec["evidence_sha256"] == parent["receipt"]["evidence_sha256"]
        assert len(rec["stages"]) == 13 and len(rec["native"]) == 4
        assert native_feedback == set(app.native.RUNNERS)
        assert result["thread_id"] != parent["thread_id"] and result["turns"] == []
        assert revision["feedback"] not in json.dumps(rec)
        assert result["science"]["revision_feedback"] == revision["feedback"]
        goal = json.loads((tmp_path / child / "request.json").read_text())["goal"]
        assert (
            revision["feedback"] in goal and "Enumerate the feasible schedules." in goal
        )
        assert "Construct a schedule for challenge" not in goal
        for path in (tmp_path / child / "community").glob("*/request.json"):
            context = json.loads(json.loads(path.read_text())["user_prompt"])["context"]
            assert (
                app.fingerprint(context["scientist_feedback"][0])
                == rec["revision_context_sha256"]
            )
        assert c.get(url).json() == dict(done, children=[child])
        saved = tmp_path / rid / "evidence.json"
        saved.write_text("{}")
        assert c.post("/estimate", json=revision).status_code == 409
    with TestClient(server(), headers=HEADERS, cookies=cookies) as c:
        assert c.get(child_url).json() == result
        assert c.post(child_url + "/turns", json=turn).status_code == 202
        wait(c, child_url, lambda r: r["turns"][-1]["state"] == "ANSWERED")


def test_neon_c4_legacy_recovery(tmp_path, monkeypatch):
    model = "gemini-4-neon"

    def fake(path, body, timeout):
        return dict(transport(path, body, timeout), model=model)

    monkeypatch.setattr(evidence, "retrieve", lambda *_: CORPUS)
    original = app.native.run_one

    def partial(stage, folder, gemini, evidence):
        if stage in {"direct", "robin"}:
            return original(stage, folder, gemini, evidence)
        record = {
            "system": stage,
            "validated": False,
            "error": "RUN_BUDGET_EXHAUSTED"
            if stage == "sakana"
            else "COSCI_NO_ELIGIBLE_HYPOTHESIS",
        }
        app.write(folder / stage / "receipt.json", record)
        return record

    monkeypatch.setattr(app.native, "run_one", partial)
    with TestClient(
        app.create(tmp_path, model, INFO, transport=fake), headers=HEADERS
    ) as c:
        c.get("/")
        data = {"question": QUESTION, "request_id": uuid.uuid4().hex, "protocol": "C4"}
        start = confirmed(c, data)
        rid = c.post("/runs", json=start).json()["run_id"]
        url = "/runs/" + rid
        failed = wait(c, url, lambda r: r["science"]["state"] == "FAILED")
        assert failed["receipt"]["forecast"]["token_limit"] == 1500000
        folder = tmp_path / rid
        science = failed["science"]
        for k in ["token_limit", "request_limit"]:
            science.pop(k)
        app.write(folder / "science.json", science)
        rows = app.read(folder / "usage.json")
        rows.extend(
            [
                {
                    "stage": "cosci",
                    "prompt_tokens": 6000,
                    "completion_tokens": 2000,
                    "total_tokens": 14000,
                    "reserved": 20000,
                }
            ]
            * (50 - len(rows))
        )
        rows.append(
            {"stage": "sakana", "reserved": 135000, "status": "GEMINI_HTTP_503"}
        )
        app.write(folder / "usage.json", rows)
        monkeypatch.setattr(app.native, "run_one", original)
        r = c.get(url).json()
        assert r["receipt"]["budget"]["reserved_unknown"] == 135000
        q = r["retry_quote"]
        assert (
            q["stages"] == 22 and q["estimated_usd"] > 0 and q["request_limit"] == 150
        )
        retry = url + "/retry-native"
        assert c.post(retry, json={}).status_code == 409
        assert c.post(retry, json={"confirmation": "stale"}).status_code == 409
        assert app.read(folder / "usage.json") == rows
        assert (
            c.post(retry, json={"confirmation": q["confirmation"]}).status_code == 202
        )
        result = wait(c, url, lambda r: r["science"]["state"] == "COMPLETED")
        rec = result["receipt"]
        assert rec["budget"]["token_limit"] == 1500000 and len(rec["stages"]) == 22
        assert rec["cost"]["unpriced_calls"] == 1
        assert app.read(folder / "usage.json")[:51] == rows
        for k in ["direct", "robin"]:
            assert rec["native"][k] == failed["receipt"]["native"][k]


def test_c4_resume_after_budget(tmp_path, monkeypatch):
    model = "gemini-4-neon"
    monkeypatch.setattr(evidence, "retrieve", lambda *_: CORPUS)
    paid = []

    def fake(path, body, timeout):
        paid.append(body)
        return dict(transport(path, body, timeout), model=model)

    original = provider.Gemini.invoke

    def limited(self, **kw):
        if sum(row["stage"] == "community" for row in self.calls) == 17:
            self.token_limit = 1
        return original(self, **kw)

    monkeypatch.setattr(provider.Gemini, "invoke", limited)

    def server():
        return app.create(tmp_path, model, INFO, transport=fake)

    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        data = {
            "question": LONG_BRIEF,
            "focus": "algorithms",
            "protocol": "C4",
            "request_id": uuid.uuid4().hex,
        }
        rid = c.post("/runs", json=confirmed(c, data)).json()["run_id"]
        url = "/runs/" + rid
        failed = wait(c, url, lambda r: r["science"]["state"] == "FAILED")
        assert failed["science"]["error"] == "RUN_BUDGET_EXHAUSTED"
        q = failed["community_quote"]
        assert q["completed"] == 17 and q["remaining"] == 5
        cookies = dict(c.cookies)
        count = len(paid)
    monkeypatch.setattr(provider.Gemini, "invoke", original)
    with TestClient(server(), headers=HEADERS) as c:
        c.get("/")
        retry = url + "/resume-community"
        body = {"confirmation": q["confirmation"]}
        assert c.post(retry, json=body).status_code == 404
        c.cookies.clear()
        c.cookies.update(cookies)
        assert c.post(retry, json={}).status_code == 409
        assert len(paid) == count
        assert c.post(retry, json=body).status_code == 202
        assert c.post(retry, json=body).status_code == 409
        done = wait(c, url, lambda r: r["science"]["state"] == "COMPLETED")
        assert len(paid) == count + 5
        assert done["receipt"]["native"] == failed["receipt"]["native"]
        assert done["thread_id"] == failed["thread_id"]
        assert len(done["receipt"]["stages"]) == 22
        assert done["receipt"]["community_resumes"][0]["forecast"] == q
