import csv
import itertools
import tempfile
import unittest
from pathlib import Path

import pandas as pd
import choix

from merit.backends.robin.engine import (
    recover_pairwise_games,
    CHOIX_ALPHA,
)


class RankingTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

        self.addCleanup(self.tmp.cleanup)

        self.path = Path(self.tmp.name) / "ranking.csv"

        self.candidates = [
            {"title": "(1+z) scientific hypothesis"},
            {"title": "Alternative hypothesis"},
            {"title": "Third hypothesis"},
            {"title": "Fourth hypothesis"},
            {"title": "Fifth hypothesis"},
        ]

        self.games = list(itertools.combinations(range(5), 2))

        self.rows = []

        for index, (winner, loser) in enumerate(self.games):
            self.rows.append({
                "pair_ids": repr((winner, loser)),
                "pair_index": index,
                "Winner": (
                    f"({self.candidates[winner]['title']}, "
                    f"{winner})"
                ),
                "Loser": (
                    f"({self.candidates[loser]['title']}, "
                    f"{loser})"
                ),
                "Analysis": "Fixture analysis",
                "Reasoning": "Fixture reasoning",
            })

    def recover(self, accepted=()):
        with self.path.open("w", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=list(self.rows[0]),
            )

            writer.writeheader()
            writer.writerows(self.rows)

        processed = pd.DataFrame({
            "Game Score": list(accepted)
        })

        return recover_pairwise_games(
            self.path,
            self.candidates,
            processed,
        )

    def test_complete_recovery(self):
        self.assertEqual(self.recover(), self.games)

    def test_parenthesized_candidate_title(self):
        recovered = self.recover()

        self.assertIn((0, 1), recovered)

    def test_ranking_winner_preserved(self):
        original = choix.ilsr_pairwise(
            5, self.games, alpha=CHOIX_ALPHA
        )

        recovered = choix.ilsr_pairwise(
            5, self.recover(), alpha=CHOIX_ALPHA
        )

        self.assertEqual(
            original.argmax(), recovered.argmax()
        )

        for a, b in zip(original, recovered):
            self.assertAlmostEqual(a, b)

    def test_missing_comparison_rejected(self):
        self.rows.pop()

        with self.assertRaises(RuntimeError):
            self.recover()

    def test_duplicate_pair_rejected(self):
        self.rows[-1] = dict(self.rows[0])

        with self.assertRaises(RuntimeError):
            self.recover()

    def test_invalid_title_rejected(self):
        self.rows[0]["Winner"] = "(Wrong title, 0)"

        with self.assertRaises(RuntimeError):
            self.recover()

    def test_empty_reasoning_rejected(self):
        self.rows[0]["Reasoning"] = ""

        with self.assertRaises(RuntimeError):
            self.recover()

    def test_existing_processor_agreement(self):
        self.assertEqual(
            self.recover(accepted=[(0, 1)]),
            self.games,
        )

    def test_processor_disagreement_rejected(self):
        with self.assertRaises(RuntimeError):
            self.recover(accepted=[(1, 0)])


if __name__ == "__main__":
    unittest.main()
