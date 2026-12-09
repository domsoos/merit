import json
import os
import unittest
from unittest.mock import patch

from merit.backends.sakana import engine


class Response:
    def __init__(self, value):
        self.raw = json.dumps(value).encode("utf-8")

    def read(self):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def completion(content="", finish="length", prompt=100):
    return {
        "choices": [{
            "message": {"content": content},
            "finish_reason": finish,
        }],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": 100,
            "total_tokens": (
                prompt + 100 if prompt is not None else None
            ),
        },
    }


def model_card(context):
    return {
        "data": [{
            "id": "fixture",
            "max_model_len": context,
        }],
    }


class RecoveryTests(unittest.TestCase):

    def setUp(self):
        self.client = engine.LocalOpenAIClient(
            base_url="http://127.0.0.1:9999/v1",
            model="fixture",
            timeout=10,
        )

        self.env = patch.dict(
            os.environ,
            {
                "MERIT_SAKANA_RECOVERY": "1",
                "MERIT_SAKANA_API_KEY": "a" * 64,
                "MERIT_OPENAI_API_KEY": "a" * 64,
                "MERIT_OPENAI_BASE_URL":
                    "http://127.0.0.1:9999/v1",
            },
        )

        self.env.start()
        self.addCleanup(self.env.stop)

    def execute(self, responses, stage="expand"):
        with patch(
            "urllib.request.urlopen",
            side_effect=responses,
        ):
            return self.client.chat(
                stage=stage,
                messages=[{
                    "role": "user",
                    "content": "fixture",
                }],
                temperature=0.2,
                max_tokens=1000,
                node_id="fixture-node",
            )

    def test_normal_response(self):
        result = self.execute([
            Response(completion(
                '{"value": 1}', finish="stop"
            )),
        ])

        self.assertEqual(result["value"], 1)

        usage = engine.usage_summary(self.client.telemetry)

        self.assertEqual(usage["successful_calls"], 1)
        self.assertEqual(usage["retry_calls"], 0)

    def test_recovery_budget(self):
        result = self.execute([
            Response(completion()),
            Response(completion()),
            Response(model_card(5000)),
            Response(completion(
                '{"value": 2}', finish="stop"
            )),
        ])

        self.assertEqual(result["value"], 2)

        rows = self.client.telemetry

        self.assertEqual(
            [r["requested_max_tokens"] for r in rows],
            [1000, 1000, 2000],
        )

        usage = engine.usage_summary(rows)

        self.assertEqual(usage["llm_calls"], 3)
        self.assertEqual(usage["successful_calls"], 1)
        self.assertEqual(usage["retry_calls"], 2)
        self.assertEqual(usage["total_tokens"], 600)

    def test_context_limit_respected(self):
        self.execute([
            Response(completion()),
            Response(completion()),
            Response(model_card(1500)),
            Response(completion(
                '{"value": 3}', finish="stop"
            )),
        ])

        self.assertEqual(
            self.client.telemetry[-1]["requested_max_tokens"],
            1272,
        )

    def test_no_context_headroom(self):
        with self.assertRaisesRegex(
            ValueError, "NO_CONTEXT_HEADROOM"
        ):
            self.execute([
                Response(completion()),
                Response(completion()),
                Response(model_card(1100)),
            ])

        self.assertEqual(len(self.client.telemetry), 2)

    def test_other_stages_do_not_expand_budget(self):
        with self.assertRaises(ValueError):
            self.execute([
                Response(completion()),
                Response(completion()),
            ], stage="score_children")

        self.assertEqual(len(self.client.telemetry), 2)

    def test_unknown_prompt_usage(self):
        with self.assertRaisesRegex(
            ValueError, "PROMPT_USAGE_UNKNOWN"
        ):
            self.execute([
                Response(completion(prompt=None)),
                Response(completion(prompt=None)),
            ])

        usage = engine.usage_summary(self.client.telemetry)

        self.assertFalse(usage["token_counts_complete"])

    def test_transport_failure_accounting(self):
        with self.assertRaises(OSError):
            self.execute([OSError("fixture failure")])

        usage = engine.usage_summary(self.client.telemetry)

        self.assertEqual(usage["llm_calls"], 1)
        self.assertEqual(usage["successful_calls"], 0)
        self.assertFalse(usage["token_counts_complete"])


if __name__ == "__main__":
    unittest.main()
