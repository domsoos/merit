"""Append-only scientific revisions.

The execution layer supplies validated scientific results.
This store provides persistence and integrity, not scientific
validation or user authorization.
"""

from contextlib import closing
from pathlib import Path
import hashlib
import json
import sqlite3


class RevisionConflict(RuntimeError):
    pass


class RevisionIntegrityError(RuntimeError):
    pass


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def fingerprint(value):
    return hashlib.sha256(
        canonical(value).encode("utf-8")
    ).hexdigest()


class RevisionStore:
    """One revision journal per authorized research session."""

    def __init__(self, path):
        self.path = Path(path)

        if self.path.is_symlink():
            raise ValueError("Revision store cannot be a symlink")

        with closing(self.connect()) as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS revisions (
                    sequence INTEGER PRIMARY KEY,
                    revision_id TEXT NOT NULL UNIQUE,
                    parent_id TEXT,
                    turn_id TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL
                );

                CREATE TRIGGER IF NOT EXISTS no_revision_update
                BEFORE UPDATE ON revisions
                BEGIN
                    SELECT RAISE(ABORT, 'immutable revision');
                END;

                CREATE TRIGGER IF NOT EXISTS no_revision_delete
                BEFORE DELETE ON revisions
                BEGIN
                    SELECT RAISE(ABORT, 'immutable revision');
                END;
            """)

    def connect(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA synchronous=FULL")
        return con

    def _history(self, con):
        result = []
        parent = None

        rows = con.execute(
            "SELECT * FROM revisions ORDER BY sequence"
        )

        for expected_sequence, row in enumerate(rows):
            payload = json.loads(row["payload"])

            record = {
                "sequence": row["sequence"],
                "parent_id": row["parent_id"],
                "turn_id": row["turn_id"],
                "payload": payload,
            }

            if (
                row["sequence"] != expected_sequence
                or row["parent_id"] != parent
                or fingerprint(record) != row["revision_id"]
            ):
                raise RevisionIntegrityError(
                    "Scientific revision chain is inconsistent"
                )

            record["revision_id"] = row["revision_id"]

            result.append(record)
            parent = row["revision_id"]

        return result

    def history(self):
        with closing(self.connect()) as con:
            return self._history(con)

    def current(self):
        history = self.history()
        return history[-1] if history else None

    def append(
        self,
        *,
        expected_parent,
        turn_id,
        evidence_pack,
        hypothesis,
        receipt,
    ):
        if not isinstance(turn_id, str) or not turn_id.strip():
            raise ValueError("A stable dialogue turn ID is required")

        if not isinstance(receipt, dict):
            raise ValueError("An execution receipt is required")

        if receipt.get("status") != "COMPLETED":
            raise ValueError(
                "Incomplete execution cannot publish a revision"
            )

        if not evidence_pack or not hypothesis:
            raise ValueError(
                "Evidence and hypothesis are required"
            )

        payload = json.loads(canonical({
            "evidence_pack": evidence_pack,
            "hypothesis": hypothesis,
            "receipt": receipt,
        }))

        with closing(self.connect()) as con:
            with con:
                con.execute("BEGIN IMMEDIATE")

                history = self._history(con)

                for previous in history:
                    if previous["turn_id"] == turn_id:
                        if (
                            previous["payload"] == payload
                            and previous["parent_id"] == expected_parent
                        ):
                            return previous

                        raise RevisionConflict(
                            "Dialogue turn already published "
                            "different scientific results"
                        )

                parent = (
                    history[-1]["revision_id"]
                    if history else None
                )

                if expected_parent != parent:
                    raise RevisionConflict(
                        "Scientific state advanced during execution"
                    )

                record = {
                    "sequence": len(history),
                    "parent_id": parent,
                    "turn_id": turn_id,
                    "payload": payload,
                }

                revision_id = fingerprint(record)

                con.execute(
                    """
                    INSERT INTO revisions
                    (
                        sequence, revision_id,
                        parent_id, turn_id, payload
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        record["sequence"],
                        revision_id,
                        parent,
                        turn_id,
                        canonical(payload),
                    ),
                )

                record["revision_id"] = revision_id

                return record
