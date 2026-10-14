import json
import tempfile
import unittest
from pathlib import Path
from run_communication_ablation import run

class AblationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        candidates = [{"proposal_alias": alias, "source_system": system,
                       "candidate": {"hypothesis": f"Test hypothesis {alias}", "mechanism": "Fake"}}
                      for alias, system in zip("ABCD", ["direct", "cosci", "robin", "sakana"])]
        self.candidates = self.root / "candidates.json"
        self.candidates.write_text(json.dumps(candidates))
        self.result = self.root / "result.json"
        self.result.write_text(json.dumps({"goal": "Synthetic test goal"}))
        self.evidence = self.root / "evidence.txt"
        self.evidence.write_text("Synthetic test evidence")

    def test_mock_all_branches(self):
        out = self.root / "test_outputs"
        ret = run(["--candidates", str(self.candidates), "--source-result", str(self.result),
                   "--evidence-file", str(self.evidence), "--output", str(out),
                   "--mode", "all", "--backend", "mock"])
        self.assertEqual(ret, 0)
        self.assertEqual(len(json.loads((out / "c0/portfolio.json").read_text())), 4)
        self.assertEqual(len(json.loads((out / "c2/reviews.json").read_text())), 4)
        self.assertTrue((out / "c1/synthesis.json").exists())
        self.assertEqual(json.loads((out / "c2/summary.json").read_text())["marginal_model_calls"],5)
        self.assertEqual(json.loads((out / "c1/summary.json").read_text())["marginal_model_calls"],1)
        self.assertIsNone(json.loads((out / "c2/summary.json").read_text())["marginal_tokens"])
        self.assertNotIn("BLIND PEER REVIEWS", json.loads((out / "planned_prompts.json").read_text())["c1_synthesis"])
        self.assertEqual(json.loads((out / "manifest.json").read_text())["eligible_for_paper_results"],False)

    def test_replay_c1_is_not_faked(self):
        with self.assertRaises(SystemExit):
            run(["--candidates", str(self.candidates), "--source-result", str(self.result),
                 "--output", str(self.root / "replay"), "--mode", "c1", "--backend", "replay"])

    def test_replay_recorded_c2(self):
        reviews = []
        for alias in "ABCD":
            reviews.append({"focus_alias": alias, **{x: 3 for x in (
                "physical_plausibility", "mechanism_quality", "specificity",
                "falsifiability", "experimental_feasibility")}})
        synth = {"title": "Historical synthetic", "hypothesis": "Synthetic", "mechanism": "Synthetic",
                 "predicted_outcome": "Synthetic", "falsification_test": "Synthetic",
                 "rationale": "Synthetic", "agreements": [], "disagreements": [],
                 "adopted_elements": [], "rejected_elements": []}
        reviews_file = self.root / "reviews.json"
        reviews_file.write_text(json.dumps(reviews))
        synth_file = self.root / "synth.json"
        synth_file.write_text(json.dumps(synth))
        telemetry_file = self.root / "telemetry.jsonl"
        telemetry_file.write_text(json.dumps({"stage": "review", "total_tokens": 42,
                                              "elapsed_seconds": 3.2}) + "\n")
        out = self.root / "replayed"
        self.assertEqual(run(["--candidates", str(self.candidates),
                              "--source-result", str(self.result), "--output", str(out),
                              "--mode", "c2", "--backend", "replay",
                              "--source-reviews", str(reviews_file),
                              "--source-synthesis", str(synth_file),
                              "--source-telemetry", str(telemetry_file)]), 0)
        self.assertEqual(json.loads((out / "c2/summary.json").read_text())["marginal_tokens"], 42)
        self.assertEqual(json.loads((out / "c2/summary.json").read_text())["marginal_model_calls"], 1)

    def test_no_overwriting_runs(self):
        out = self.root / "existing"
        out.mkdir()
        with self.assertRaises(ValueError):
            run(["--candidates", str(self.candidates), "--source-result", str(self.result),
                 "--output", str(out), "--mode", "c0", "--backend", "mock"])

if __name__ == '__main__':
    unittest.main()
