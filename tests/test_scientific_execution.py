import hashlib
import json
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from merit.research.execution import (
    execute_session_community,
    revision_store,
    validate_restored_revision,
    ScientificExecutionError,
    SYSTEMS,
)

from merit.research.session import ScientificSessionMixin


class Exchange:
    def __init__(self, folder):
        self.folder = folder

    def read(self, name):
        assert name == "manifest"

        return {
            "run_id": "fixture-run",
            "request_sha256": "a" * 64,
        }

    def api_key(self):
        return "fixture-key"

    def update_status(self, **fields):
        pass


class Session(ScientificSessionMixin):
    def publish(self, state, **fields):
        self.state.update(state=state, **fields)


class ExecutionTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        root = Path(self.tmp.name)

        native = [
            {
                "system": system,
                "text": "Fixture hypothesis " + system,
            }
            for system in sorted(SYSTEMS)
        ]

        (root / "native-provenance.json").write_text(
            json.dumps({"outputs": native})
        )

        pack = {
            "claim": "Fixture research question",
            "papers": [{"id": "fixture-paper"}],
        }

        serialized = json.dumps(pack)

        self.session = Session()

        fields = {
            "scratch": root,
            "pack": pack,
            "pack_text": serialized,
            "pack_sha": hashlib.sha256(
                serialized.encode()
            ).hexdigest(),
            "hypotheses": [
                {
                    "alias": chr(65 + i),
                    "text": item["text"],
                }
                for i, item in enumerate(native)
            ],
            "level": "C4",
            "state": {
                "all_four_native_outputs": True,
                "grounding_executed": True,
            },
            "exchange": Exchange(root),
            "environment": {
                "MERIT_SERVED_MODEL": "fixture",
                "MERIT_MODEL_REVISION": "fixture-revision",
                "MERIT_OPENAI_BASE_URL":
                    "http://127.0.0.1:9999/v1",
            },
            "deadline": 10000,
            "stopped": lambda: False,
            "token_count": lambda x: 100,
            "context_limit": 32768,
            "community_repairs": 3,
        }

        for key, value in fields.items():
            setattr(self.session, key, value)

        self.result = {
            "status": "COMPLETED",
            "result": {
                "hypothesis": "Fixture synthesis",
            },
            "accounting": {
                "fixture_calls": 22,
            },
        }

    def complete(self, result=None):
        with patch(
            "merit.research.execution.run_community",
            return_value=self.result if result is None else result,
        ) as invoke:

            self.session.complete_community()

            return invoke

    def test_revision_published_before_dialogue(self):
        invoke = self.complete()

        invoke.assert_called_once()

        self.assertEqual(
            self.session.state["state"],
            "DIALOGUE_READY",
        )

        revision = revision_store(
            self.session
        ).current()

        self.assertEqual(
            revision["revision_id"],
            self.session.state["scientific_revision_id"],
        )

        self.assertEqual(
            revision["payload"]["hypothesis"],
            self.result["result"],
        )

    def test_incomplete_community_not_published(self):
        self.complete({
            "status": "NEEDS_RETRY",
            "accounting": {},
        })

        self.assertIsNone(
            revision_store(self.session).current()
        )

        self.assertFalse(
            self.session.state["community_executed"]
        )

    def test_missing_native_output_rejected(self):
        self.session.state["all_four_native_outputs"] = False

        with self.assertRaisesRegex(
            ScientificExecutionError,
            "FOUR_NATIVE_OUTPUTS_REQUIRED",
        ):
            self.complete()

    def test_changed_evidence_rejected(self):
        self.session.pack["claim"] = "Changed question"

        with self.assertRaisesRegex(
            ScientificExecutionError,
            "EVIDENCE_PACK_CONTENT_MISMATCH",
        ):
            self.complete()

    def test_changed_blind_hypothesis_rejected(self):
        self.session.hypotheses[0]["text"] = "Changed"

        with self.assertRaisesRegex(
            ScientificExecutionError,
            "BLIND_HYPOTHESIS_CONTENT_MISMATCH",
        ):
            self.complete()

    def test_repeated_completion_is_idempotent(self):
        self.complete()

        first = revision_store(self.session).current()

        self.complete()

        store = revision_store(self.session)

        self.assertEqual(store.current(), first)
        self.assertEqual(len(store.history()), 1)

    def test_restore_binding(self):
        self.complete()

        revision = validate_restored_revision(
            self.session
        )

        self.assertEqual(
            revision["revision_id"],
            self.session.state["scientific_revision_id"],
        )

    def test_changed_restored_revision_rejected(self):
        self.complete()

        self.session.state[
            "scientific_revision_id"
        ] = "invalid"

        with self.assertRaisesRegex(
            ScientificExecutionError,
            "SAVED_CONTEXT_REVISION_MISMATCH",
        ):
            validate_restored_revision(self.session)

    def test_model_and_evidence_forwarded(self):
        invoke = self.complete()

        args = invoke.call_args.kwargs

        self.assertEqual(args["level"], "C4")
        self.assertEqual(args["model"], "fixture")
        self.assertEqual(
            args["evidence_pack"], self.session.pack
        )
        self.assertEqual(set(args["initial"]), set("ABCD"))


if __name__ == "__main__":
    unittest.main()
