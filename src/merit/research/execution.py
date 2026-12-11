"""Scientific execution completion and revision publication.

The native scientific runtime owns literature retrieval
and native execution. This module binds their results to
the canonical community protocol and revision journal.
"""

from collections import Counter
from pathlib import Path
import hashlib
import json

from merit.community.protocols import run_community
from merit.research.revisions import (
    RevisionStore,
    RevisionConflict,
    fingerprint,
)


SYSTEMS = frozenset({
    "direct", "cosci", "robin", "sakana"
})

ALIASES = frozenset({"A", "B", "C", "D"})


class ScientificExecutionError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ScientificExecutionError(message)


def validated_inputs(session):
    require(
        session.state.get("all_four_native_outputs") is True,
        "FOUR_NATIVE_OUTPUTS_REQUIRED",
    )

    require(
        session.state.get("grounding_executed") is True,
        "VALIDATED_GROUNDING_REQUIRED",
    )

    pack = session.pack

    require(
        isinstance(pack, dict)
        and isinstance(pack.get("claim"), str)
        and bool(pack.get("papers")),
        "EVIDENCE_PACK_REQUIRED",
    )

    actual_sha = hashlib.sha256(
        session.pack_text.encode("utf-8")
    ).hexdigest()

    require(
        actual_sha == session.pack_sha,
        "EVIDENCE_PACK_HASH_MISMATCH",
    )

    require(
        json.loads(session.pack_text) == pack,
        "EVIDENCE_PACK_CONTENT_MISMATCH",
    )

    source = Path(session.scratch) / \
        "native-provenance.json"

    require(
        source.is_file() and not source.is_symlink(),
        "NATIVE_PROVENANCE_REQUIRED",
    )

    native = json.loads(source.read_text())["outputs"]

    require(
        len(native) == 4
        and {item["system"] for item in native} == SYSTEMS,
        "NATIVE_SYSTEM_COVERAGE_MISMATCH",
    )

    blinded = session.hypotheses

    require(
        len(blinded) == 4
        and {item["alias"] for item in blinded} == ALIASES,
        "BLIND_ALIAS_COVERAGE_MISMATCH",
    )

    require(
        all(
            isinstance(item["text"], str)
            and item["text"].strip()
            for item in native
        ),
        "EMPTY_NATIVE_HYPOTHESIS",
    )

    require(
        Counter(item["text"] for item in native)
        == Counter(item["text"] for item in blinded),
        "BLIND_HYPOTHESIS_CONTENT_MISMATCH",
    )

    initial = {
        item["alias"]: {
            "hypothesis": item["text"]
        }
        for item in blinded
    }

    manifest = session.exchange.read("manifest")

    binding = {
        "run_id": manifest["run_id"],
        "request_sha256": manifest["request_sha256"],
        "evidence_pack_sha256": actual_sha,
        "native_provenance_sha256": fingerprint(native),
        "blinded_hypotheses_sha256": fingerprint(initial),
        "community_level": session.level,
    }

    return initial, binding


def revision_store(session):
    folder = Path(session.exchange.folder)

    require(
        folder.is_dir() and not folder.is_symlink(),
        "INVALID_RESEARCH_SESSION_DIRECTORY",
    )

    return RevisionStore(
        folder / "scientific-revisions.sqlite"
    )


def execute_session_community(session, **kwargs):
    initial, binding = validated_inputs(session)

    require(
        kwargs["initial"] == initial,
        "COMMUNITY_INITIAL_INPUT_MISMATCH",
    )

    require(
        kwargs["evidence_pack"] == session.pack,
        "COMMUNITY_EVIDENCE_INPUT_MISMATCH",
    )

    require(
        kwargs["goal"] == session.pack["claim"],
        "COMMUNITY_QUESTION_MISMATCH",
    )

    require(
        kwargs["level"] == session.level,
        "COMMUNITY_PROTOCOL_MISMATCH",
    )

    result = run_community(**kwargs)

    if result.get("status") != "COMPLETED":
        return result

    require(
        bool(result.get("result")),
        "COMPLETED_COMMUNITY_RESULT_MISSING",
    )

    require(
        isinstance(result.get("accounting"), dict),
        "COMMUNITY_ACCOUNTING_MISSING",
    )

    receipt = {
        "status": "COMPLETED",
        "execution_binding": binding,
        "model": kwargs["model"],
        "model_revision": kwargs.get("model_revision"),
        "community_accounting": result["accounting"],
        "scientific_validation": {
            "independent_novelty_validated": False,
            "physical_properties_validated": False,
        },
    }

    store = revision_store(session)

    turn_id = "initial:" + binding["request_sha256"]

    history = store.history()

    if history:
        existing = history[0]

        require(
            existing["turn_id"] == turn_id,
            "INITIAL_REVISION_REQUEST_MISMATCH",
        )

        payload = existing["payload"]

        require(
            payload["evidence_pack"] == session.pack
            and payload["hypothesis"] == result["result"]
            and payload["receipt"]["execution_binding"]
                == binding
            and payload["receipt"]["model"]
                == kwargs["model"]
            and payload["receipt"]["model_revision"]
                == kwargs.get("model_revision"),
            "INITIAL_REVISION_CONTENT_MISMATCH",
        )

        revision = existing

    else:
        revision = store.append(
            expected_parent=None,
            turn_id=turn_id,
            evidence_pack=session.pack,
            hypothesis=result["result"],
            receipt=receipt,
        )

    session.state["scientific_revision_id"] = \
        revision["revision_id"]

    session.state["scientific_revision_sequence"] = \
        revision["sequence"]

    return result


def validate_restored_revision(session, *, initial_only=False):
    store = revision_store(session)
    records = store.history() if initial_only else []
    revision = (
        records[0] if records else None
    ) if initial_only else store.current()

    require(
        revision is not None,
        "SAVED_CONTEXT_HAS_NO_SCIENTIFIC_REVISION",
    )

    require(
        revision["revision_id"]
        == session.state.get("scientific_revision_id"),
        "SAVED_CONTEXT_REVISION_MISMATCH",
    )

    payload = revision["payload"]

    manifest = session.exchange.read("manifest")

    require(
        payload["receipt"]["execution_binding"]["request_sha256"]
        == manifest["request_sha256"],
        "SAVED_REVISION_REQUEST_MISMATCH",
    )

    require(
        payload["evidence_pack"] == session.pack
        and payload["hypothesis"]
            == session.community_result["result"],
        "SAVED_REVISION_CONTENT_MISMATCH",
    )

    return revision
