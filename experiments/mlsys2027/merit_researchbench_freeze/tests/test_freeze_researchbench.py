import csv
import json
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parents[1]))
from freeze_researchbench import process


class ResearchBenchFreezeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "generation.jsonl"
        self.row = {
            "sample_id": "test_material_01", "discipline": "Material Science", "doi": "10.fake/test",
            "research_question": "How do grain boundaries affect conductivity?",
            "gold_hypothesis": "GOLD_ANSWER_SHOULD_NOT_LEAK_123",
            "gold_inspirations": ["GOLD_INSPIRATION_SHOULD_NOT_LEAK_456"],
            "background_survey": "GOLD_BACKGROUND_SHOULD_NOT_LEAK_789",
        }
        self.data.write_text(json.dumps(self.row) + "\n" + json.dumps({**self.row, "sample_id": "other", "discipline": "Astronomy"}) + "\n")

    def test_questions_and_gold_are_separated(self):
        out = self.root / "out"
        self.assertEqual(process(self.data, out, "Material Science", "muse-glimmer", "revision"), 1)
        text = (out / "task_001/task_input.json").read_text()
        for phrase in ("GOLD_ANSWER", "GOLD_INSPIRATION", "GOLD_BACKGROUND", "10.fake/test"):
            self.assertNotIn(phrase, text)
        ref = json.loads((out / "task_001/sealed_reference.json").read_text())
        self.assertEqual(ref["original_record"]["gold_hypothesis"], self.row["gold_hypothesis"])
        manifest = json.loads((out / "task_001/manifest.json").read_text())
        self.assertFalse(manifest["eligible_for_paper_results"])
        self.assertIsNone(manifest["frozen_evidence_pack"])
        with (out / "registry_proposals.csv").open() as handle:
            entries = list(csv.DictReader(handle))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["model_training_cutoff"], "")

    def test_no_overwrite(self):
        out = self.root / "out"
        out.mkdir()
        with self.assertRaisesRegex(ValueError, "OUTPUT_ALREADY_EXISTS"):
            process(self.data, out, "Material Science", "muse-glimmer", "revision")

    def test_no_matching_disciplines(self):
        with self.assertRaisesRegex(ValueError, "NO_TASKS_FOR_DISCIPLINE"):
            process(self.data, self.root / "out", "Biology", "muse-glimmer", "revision")

    def test_reject_duplicate_ids(self):
        self.data.write_text(json.dumps(self.row) + "\n" + json.dumps(self.row) + "\n")
        with self.assertRaisesRegex(ValueError, "DUPLICATE_SAMPLE_ID"):
            process(self.data, self.root / "out", "Material Science", "muse-glimmer", "revision")

if __name__ == "__main__":
    unittest.main()
