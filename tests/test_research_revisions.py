import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from merit.research.revisions import (
    RevisionStore,
    RevisionConflict,
)


class RevisionTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "research.sqlite"
        self.store = RevisionStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def publish(self, turn="initial", parent=None, text="H0"):
        return self.store.append(
            expected_parent=parent,
            turn_id=turn,
            evidence_pack={"papers": ["fixture-paper"]},
            hypothesis=text,
            receipt={
                "status": "COMPLETED",
                "backend": "test-fixture",
            },
        )

    def test_initial_revision(self):
        first = self.publish()

        self.assertEqual(first["sequence"], 0)
        self.assertIsNone(first["parent_id"])
        self.assertEqual(self.store.current(), first)

    def test_followup_preserves_original(self):
        first = self.publish()

        second = self.publish(
            turn="followup-1",
            parent=first["revision_id"],
            text="H1",
        )

        self.assertEqual(second["sequence"], 1)
        self.assertEqual(
            second["parent_id"], first["revision_id"]
        )
        self.assertEqual(self.store.history()[0], first)

    def test_restart_restores_history(self):
        first = self.publish()

        reopened = RevisionStore(self.path)

        self.assertEqual(reopened.current(), first)

    def test_idempotent_publication(self):
        first = self.publish()

        self.assertEqual(self.publish(), first)
        self.assertEqual(len(self.store.history()), 1)

    def test_duplicate_turn_conflict(self):
        self.publish()

        with self.assertRaises(RevisionConflict):
            self.publish(text="Different hypothesis")

    def test_stale_parent_rejected(self):
        self.publish()

        with self.assertRaises(RevisionConflict):
            self.publish(turn="followup", text="H1")

    def test_incomplete_result_rejected(self):
        with self.assertRaises(ValueError):
            self.store.append(
                expected_parent=None,
                turn_id="failed",
                evidence_pack={"papers": ["fixture"]},
                hypothesis="H",
                receipt={"status": "FAILED"},
            )

        self.assertIsNone(self.store.current())

    def test_original_revision_immutable(self):
        self.publish()

        con = sqlite3.connect(self.path)

        try:
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(
                    "UPDATE revisions SET payload='{}'"
                )

            with self.assertRaises(sqlite3.IntegrityError):
                con.execute("DELETE FROM revisions")

        finally:
            con.close()

    def test_concurrent_publication(self):
        first = self.publish()

        def attempt(n):
            try:
                self.publish(
                    turn=f"followup-{n}",
                    parent=first["revision_id"],
                    text=f"H{n}",
                )
                return True
            except RevisionConflict:
                return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(attempt, range(4)))

        self.assertEqual(sum(results), 1)
        self.assertEqual(len(self.store.history()), 2)


if __name__ == "__main__":
    unittest.main()
