from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path


class MeshBridge:

    def __init__(self):
        pscratch = os.environ.get(
            "PSCRATCH"
        )

        if not pscratch:
            raise RuntimeError(
                "PSCRATCH_IS_NOT_SET"
            )

        root = Path(
            pscratch
        ) / "mesh"

        self.root = root

        self.python = (
            root
            / "envs"
            / "literature-service-v0"
            / "bin"
            / "python"
        )

        self.service = (
            root
            / "code"
            / "mesh-1a0f1b1"
            / "src"
            / "researchbench_phase2"
            / "scripts"
            / "61_mesh_literature_service.py"
        )

        self.derived = (
            root
            / "data"
            / "openalex"
            / "derived"
        )

        self.router = (
            self.derived
            / "mesh_graph_router_v1"
            / "router.duckdb"
        )

        required = [
            self.python,
            self.service,
            self.router,
        ]

        for path in required:
            if not path.exists():
                raise RuntimeError(
                    f"MESH_REQUIRED_PATH_MISSING={path}"
                )


    def _run_json(
        self,
        args: list[str],
    ) -> dict:

        with tempfile.TemporaryDirectory(
            prefix="merit-mesh-"
        ) as td:

            output = (
                Path(td)
                / "result.json"
            )

            cmd = [
                str(self.python),
                str(self.service),
                *args,
                "--derived-root",
                str(self.derived),
                "--router-db",
                str(self.router),
                "--output",
                str(output),
            ]

            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )

            if proc.returncode != 0:
                raise RuntimeError(
                    "MESH_CALL_FAILED\n"
                    f"RC={proc.returncode}\n"
                    f"STDOUT={proc.stdout}\n"
                    f"STDERR={proc.stderr}"
                )

            return json.loads(
                output.read_text()
            )


    def search_topics(
        self,
        query: str,
        limit: int = 8,
    ) -> dict:

        return self._run_json([
            "search-topics",
            "--query",
            query,
            "--limit",
            str(limit),
        ])


    def route(
        self,
        topic_id: int,
        year: int | None = None,
        limit: int = 12,
    ) -> dict:

        args = [
            "route",
            "--seed-topic-id",
            str(topic_id),
            "--limit",
            str(limit),
        ]

        if year is not None:
            args.extend([
                "--year",
                str(year),
            ])

        return self._run_json(
            args
        )


    def route_goal(
        self,
        goal: str,
        year: int | None = None,
    ) -> dict:

        topics = self.search_topics(
            goal
        )

        if not topics["topics"]:
            return {
                "topics": topics,
                "route": None,
            }

        seed = topics[
            "topics"
        ][0]

        route = self.route(
            seed["topic_id"],
            year=year,
        )

        return {
            "topics": topics,
            "route": route,
        }
