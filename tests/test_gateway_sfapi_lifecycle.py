import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.gateway.submission import (
    prepare_run,
    submit_prepared_run,
    reconcile_submission,
    submit_run,
)


class DummyRequest:
    def to_compute_request(self):
        return {
            "scientist_prompt": "Regression test only"
        }


class FakeSfapi:
    def __init__(self, status="pending"):
        self.status = status
        self.submitted_path = None

    def submit_job(self, path):
        self.submitted_path = Path(path)
        return "fake-task-123"

    def get_task(self, task_id):
        assert task_id == "fake-task-123"

        return {
            "status": self.status,
            "result": (
                {"jobid": "99999999"}
                if self.status == "completed"
                else None
            ),
        }


class GatewaySfapiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.run_root = Path(tmp.name) / "runs"
        self.remote_root = Path(
            "/global/cfs/cdirs/m5216/merit-gateway/runs"
        )

        env = patch.dict(os.environ, {
            "MERIT_RUN_ROOT": str(self.run_root),
            "MERIT_PERLMUTTER_CONTROL_ROOT":
                str(self.remote_root),
            "MERIT_PERLMUTTER_RUN_ROOT":
                "/pscratch/sd/d/domsoos/merit/runs",
            "MERIT_PERLMUTTER_CODE_ROOT":
                "/global/homes/d/domsoos/merit",
            "MERIT_SLURM_ACCOUNT": "m5216_g",
            "MERIT_SLURM_QOS": "shared",
            "MERIT_SLURM_CONSTRAINT": "gpu&hbm80g",
        })
        env.start()
        self.addCleanup(env.stop)

    def test_successful_submission(self):
        prepared = prepare_run(
            DummyRequest(),
            run_id="regression-success",
        )

        remote = self.remote_root / prepared.run_id

        script = prepared.submit_script_path.read_text()

        self.assertNotIn(str(self.run_root), script)
        self.assertIn(str(remote / "request.json"), script)
        self.assertIn(f"#SBATCH -o {remote}/slurm.out", script)
        self.assertIn(f"#SBATCH -e {remote}/slurm.err", script)
        self.assertIn(
            f"MERIT_CONTROL_DIR='{remote}'",
            script,
        )

        subprocess.run(
            ["bash", "-n", str(prepared.submit_script_path)],
            check=True,
        )

        fake = FakeSfapi()

        submitted = submit_prepared_run(prepared, fake)

        self.assertEqual(submitted["state"], "submitting")
        self.assertEqual(
            fake.submitted_path,
            remote / "submit.slurm",
        )

        pending = reconcile_submission(
            prepared.run_id, fake
        )
        self.assertEqual(pending["state"], "submitting")

        fake.status = "completed"

        queued = reconcile_submission(
            prepared.run_id, fake
        )
        self.assertEqual(queued["state"], "queued")

        job_id = (
            prepared.control_dir / "slurm-job-id.txt"
        ).read_text().strip()

        self.assertEqual(job_id, "99999999")

    def test_terminal_failure_states(self):
        terminal_states = [
            "failed",
            "error",
            "cancelled",
            "canceled",
            "expired",
        ]

        for status in terminal_states:
            with self.subTest(status=status):
                prepared = prepare_run(
                    DummyRequest(),
                    run_id=f"regression-{status}",
                )

                fake = FakeSfapi(status=status)
                submit_prepared_run(prepared, fake)

                result = reconcile_submission(
                    prepared.run_id, fake
                )

                self.assertEqual(result["state"], "failed")
                self.assertEqual(
                    result["stage"],
                    "sfapi_submission",
                )
                self.assertEqual(
                    result["error"],
                    f"SFAPI_TASK_{status.upper()}",
                )

    def test_submission_exception(self):
        class RaisingSfapi:
            def submit_job(self, path):
                raise RuntimeError("Simulated submit error")

        with self.assertRaisesRegex(
            RuntimeError, "Simulated submit error"
        ):
            submit_run(DummyRequest(), RaisingSfapi())

        run_dirs = list(self.run_root.iterdir())
        self.assertEqual(len(run_dirs), 1)

        import json
        status = json.loads(
            (run_dirs[0] / "status.json").read_text()
        )
        self.assertEqual(status["state"], "failed")


if __name__ == "__main__":
    unittest.main()
