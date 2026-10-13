import json
import tempfile
import unittest
from pathlib import Path

from prepare_targets import prepare
from ftd_reference_check import auc_rank, load_safe_stats, inspect
from minkpp_glimmer import preflight


class PreflightTests(unittest.TestCase):
    def test_preparation_separates_gold(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / 'gen.jsonl').write_text(json.dumps({'discipline':'Material Science', 'sample_id':'a', 'doi':'10.1111/X', 'gold_hypothesis':'This is a sufficiently long gold hypothesis that is never put into generation prompts.'})+'\n')
            (p / 'papers.jsonl').write_text(json.dumps({'doi':'10.1111/x', 'abstract':'This target paper has a sufficiently long abstract to serve as evaluation-only membership text.'})+'\n')
            rows, audit = prepare(p / 'gen.jsonl', p / 'papers.jsonl', 'Material Science')
            self.assertEqual(len(rows),2)
            self.assertEqual(len(audit),1)
            self.assertTrue(all(x['membership_label'] is None for x in rows))
            self.assertEqual({x['kind'] for x in rows}, {'paper_abstract','gold_hypothesis_proxy'})

    def test_safe_ftd_parser_rejects_code(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/'bad.txt'
            p.write_text("__import__('os').system('echo BAD')")
            with self.assertRaises((ValueError, TypeError)):
                load_safe_stats(p)

    def test_safe_ftd_parser_inf(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/'good.txt'
            p.write_text("[{'label': 1, 'pred': {'ppl': inf}}]")
            r = load_safe_stats(p)
            self.assertEqual(r[0]['pred']['ppl'],1e100)

    def test_auc(self):
        self.assertEqual(auc_rank([.9,.8,.2,.1],[1,1,0,0]),1.0)
        self.assertEqual(auc_rank([.1,.2,.8,.9],[1,1,0,0]),0.0)
        self.assertEqual(auc_rank([1,1],[1,0]),0.5)

    def test_reference(self):
        records=[]
        for label,score in [(1, -3.), (1,-2.), (0,-.1), (0,-1.)]:
            records.append({'label':label,'pred':{k: 2. for k in ('ppl','ppl/lowercase_ppl','ppl/zlib','grad','Min_20% Prob')} | {'Mink++_20% Prob': score}})
        report=inspect(records)
        self.assertEqual(report['minkpp_member_auroc'],1.)
        self.assertFalse(report['fdr_validated'])

    def test_probe_integrity(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'x.jsonl'
            p.write_text(json.dumps({'text':'A sufficiently long string for preflight and hashing.', 'sha256':'bad'})+'\n')
            with self.assertRaisesRegex(ValueError,'SHA256'):
                preflight(p)

if __name__=='__main__':
    unittest.main()
