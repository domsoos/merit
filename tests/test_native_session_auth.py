import os
import unittest

from unittest.mock import patch

from pathlib import Path
import sys

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / "services/gateway/live_v113"
    ),
)

from runtime_bindings import native_session_environment
from merit.backends.sakana.recovery import resolve_api_key
from merit.backends.sakana import engine

from test_sakana_recovery import (
    Response,
    completion,
    model_card,
)


class SessionAuthenticationTests(unittest.TestCase):

    def client(self):
        return engine.LocalOpenAIClient(
            base_url="http://127.0.0.1:9999/v1",
            model="fixture",
            timeout=10,
        )

    def chat(self, client):
        return client.chat(
            stage="expand",
            messages=[{
                "role": "user",
                "content": "fixture",
            }],
            temperature=0.2,
            max_tokens=1000,
            node_id="fixture-node",
        )

    def test_recovery_authenticates_all_requests(self):
        client = self.client()

        responses = [
            Response(completion()),
            Response(completion()),
            Response(model_card(5000)),
            Response(completion(
                '{"value": 1}', finish="stop"
            )),
        ]

        with patch.dict(os.environ, {
            "MERIT_SAKANA_RECOVERY": "1",
            "MERIT_LIVE_API_KEY": "a" * 64,
            "MERIT_OPENAI_API_KEY": "a" * 64,
            "MERIT_OPENAI_BASE_URL":
                "http://127.0.0.1:9999/v1",
        }), patch(
            "urllib.request.urlopen",
            side_effect=responses,
        ) as transport:

            self.assertEqual(self.chat(client)["value"], 1)

        self.assertEqual(transport.call_count, 4)

        for call in transport.call_args_list:
            request = call.args[0]

            self.assertEqual(
                request.get_header("Authorization"),
                "Bearer " + "a" * 64,
            )

        self.assertTrue(
            transport.call_args_list[2].args[0]
            .full_url.endswith("/models")
        )

    def test_conflicting_credentials_rejected(self):
        client = self.client()

        with patch.dict(os.environ, {
            "MERIT_SAKANA_RECOVERY": "1",
            "MERIT_LIVE_API_KEY": "fixture-session",
            "MERIT_SAKANA_API_KEY": "fixture-conflict",
        }), patch(
            "urllib.request.urlopen"
        ) as transport:

            with self.assertRaisesRegex(
                ValueError, "CONFLICTING_MODEL_CREDENTIALS"
            ):
                self.chat(client)

            transport.assert_not_called()

    def generated_session_key(self):
        import tempfile
        import live_store_v113 as store

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "live"

            store.private(root)

            store.write(
                root / "runtime-config.json",
                {"model": "fixture"},
            )

            rid = "a" * 32

            record = {
                "id": rid,
                "owner_id": "fixture-owner",
                "state": "DRAFT_ONLY",
                "request": {
                    "profile": "open_science",
                    "human_enabled": True,
                    "community_level": "C4",
                    "execution_mode": "warm_session",
                    "question": "Fixture materials question",
                },
            }

            with patch.dict(
                os.environ,
                {"MERIT_LIVE_ROOT": str(root)},
            ):
                store.start(
                    root,
                    record,
                    "fixture-owner",
                    "fixture-start",
                    "fixture",
                )

                exchange = store.Exchange(
                    root / rid / "exchange"
                )

                return exchange.api_key()

    def test_legacy_session_authentication(self):
        key = self.generated_session_key()

        self.assertRegex(key, r"^[0-9a-f]{64}$")

        for mode in ("0", "1"):
            with self.subTest(recovery=mode):
                client = self.client()

                environment = native_session_environment({
                    "MERIT_SAKANA_RECOVERY": mode,
                    "MERIT_OPENAI_BASE_URL":
                        "http://127.0.0.1:9999/v1",
                }, key)

                with patch.dict(
                    os.environ, environment, clear=True
                ), patch(
                    "urllib.request.urlopen",
                    return_value=Response(completion(
                        '{"value": 1}', finish="stop"
                    )),
                ) as transport:

                    self.assertEqual(
                        self.chat(client)["value"], 1
                    )

                request = transport.call_args.args[0]

                self.assertTrue(
                    request.get_header("Authorization")
                    == "Bearer " + key,
                    "Session credential mismatch",
                )

    def test_invalid_legacy_credential_rejected(self):
        client = self.client()

        environment = native_session_environment({
            "MERIT_SAKANA_RECOVERY": "0",
            "MERIT_OPENAI_BASE_URL":
                "http://127.0.0.1:9999/v1",
        }, "invalid-short-fixture")

        with patch.dict(
            os.environ, environment, clear=True
        ), patch(
            "urllib.request.urlopen"
        ) as transport:

            with self.assertRaisesRegex(
                ValueError, "INVALID_WARM_MODEL_KEY"
            ):
                self.chat(client)

            transport.assert_not_called()



    def test_canonical_credential_used_for_recovery(self):
        client = self.client()

        with patch.dict(os.environ, {
            "MERIT_OPENAI_API_KEY": "b" * 64,
            "MERIT_OPENAI_BASE_URL":
                "http://127.0.0.1:9999/v1",
            "MERIT_SAKANA_RECOVERY": "1",
        }), patch(
            "urllib.request.urlopen",
            return_value=Response(completion(
                '{"value": 1}', finish="stop"
            )),
        ) as transport:
            self.chat(client)

        self.assertEqual(
            transport.call_args.args[0]
                .get_header("Authorization"),
            "Bearer " + "b" * 64,
        )

    def test_session_environment_binding(self):
        original = {"OTHER": "unchanged"}

        bound = native_session_environment(
            original, "fixture-session"
        )

        self.assertEqual(
            bound["MERIT_OPENAI_API_KEY"],
            "fixture-session",
        )

        self.assertEqual(
            bound["MERIT_LIVE_API_KEY"],
            "fixture-session",
        )

        self.assertEqual(bound["OTHER"], "unchanged")

        self.assertNotIn(
            "MERIT_OPENAI_API_KEY", original
        )

    def test_session_environment_rejects_conflict(self):
        with self.assertRaisesRegex(
            ValueError, "CONFLICTING_MODEL_CREDENTIALS"
        ):
            native_session_environment({
                "MERIT_SAKANA_API_KEY": "fixture-other",
            }, "fixture-session")

    def test_canonical_and_live_credentials_conflict(self):
        with patch.dict(os.environ, {
            "MERIT_OPENAI_API_KEY": "fixture-one",
            "MERIT_LIVE_API_KEY": "fixture-two",
        }):
            with self.assertRaisesRegex(
                ValueError, "CONFLICTING_MODEL_CREDENTIALS"
            ):
                resolve_api_key()



    def test_recovery_rejects_invalid_key(self):
        client = self.client()

        with patch.dict(os.environ, {
            "MERIT_OPENAI_API_KEY": "invalid-fixture",
            "MERIT_OPENAI_BASE_URL":
                "http://127.0.0.1:9999/v1",
            "MERIT_SAKANA_RECOVERY": "1",
        }, clear=True), patch(
            "urllib.request.urlopen"
        ) as transport:

            with self.assertRaisesRegex(
                ValueError, "INVALID_WARM_MODEL_KEY"
            ):
                self.chat(client)

            transport.assert_not_called()

    def test_recovery_rejects_unbound_origin(self):
        client = self.client()

        with patch.dict(os.environ, {
            "MERIT_OPENAI_API_KEY": "a" * 64,
            "MERIT_OPENAI_BASE_URL":
                "http://127.0.0.1:8888/v1",
            "MERIT_SAKANA_RECOVERY": "1",
        }, clear=True), patch(
            "urllib.request.urlopen"
        ) as transport:

            with self.assertRaisesRegex(
                ValueError, "MODEL_CREDENTIAL_ORIGIN_MISMATCH"
            ):
                self.chat(client)

            transport.assert_not_called()

    def test_recovery_requires_canonical_binding(self):
        client = self.client()

        with patch.dict(os.environ, {
            "MERIT_LIVE_API_KEY": "a" * 64,
            "MERIT_SAKANA_RECOVERY": "1",
        }, clear=True), patch(
            "urllib.request.urlopen"
        ) as transport:

            with self.assertRaisesRegex(
                ValueError, "CANONICAL_MODEL_CREDENTIAL_REQUIRED"
            ):
                self.chat(client)

            transport.assert_not_called()


if __name__ == "__main__":
    unittest.main()
