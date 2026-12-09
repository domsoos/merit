import tempfile, unittest, json, hashlib
from pathlib import Path
from merit_oct19_blind_packet import build
class Blind(unittest.TestCase):
 def test_two_models_blinded(self):
  with tempfile.TemporaryDirectory() as d:
   d=Path(d); inputs=[]
   for i in range(2):
    c=d/f'c{i}';c.mkdir(); cif=c/'x.cif';cif.write_text('mock')
    h=hashlib.sha256(cif.read_bytes()).hexdigest()
    m={'structure_roundtrip':'PASS','physics_validated':False,
        'problem_id':'NTE_50_1800','hypothesis_origin':'MODEL_GENERATED_DEVELOPMENT',
        'cif_filename':'x.cif','cif_sha256':h,'raw_model_sha256':f'unique{i}',
        'hypothesis':f'h{i}','mechanism':'m','falsification':'f','formula':'X',
        'inferred_space_group':'P1'}
    (c/'manifest.json').write_text(json.dumps(m));inputs.append(c/'manifest.json')
   out=d/'review';x=build(inputs,out)
   public=(out/'blind_review_packet.json').read_text()
   self.assertNotIn('manifest_file',public)
   self.assertNotIn('hypothesis_origin',public)
   self.assertEqual(len(json.loads(public)['cards']),2)
   with self.assertRaises(ValueError):build(inputs,out)
if __name__=='__main__':unittest.main(verbosity=2)
