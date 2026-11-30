import unittest, sys, json, copy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import check
class ValidationTests(unittest.TestCase):
 def test_uncalibrated_scale_is_pending_not_resolved(self):
  from reasoning import compare_results
  d=self.scene();baseline=check.run_data(d)
  d['meta']['scale_estimated']=True
  current=check.run_data(d)
  self.assertEqual(len([v for v in current['skipped'] if v['rule_id'] not in ('FS-BED-004','FS-LIV-003','FS-DIN-002')]),24)
  diff=compare_results(baseline,current)
  self.assertFalse(diff['resolved'])
  self.assertTrue(diff['unassessed'])
  d['meta']['scale_estimated']=False
  self.assertEqual(check.run_data(d)['violations'],baseline['violations'])
 def scene(self): return json.loads((ROOT/'assets/demo_scene.json').read_text(encoding='utf-8'))
 def test_empty_input_never_passes(self):
  r=check.run_data({});self.assertEqual(r['summary']['passed'],0);self.assertEqual(r['summary']['skipped'],27)
 def test_missing_collections(self):
  for key in ['walls','doors','furniture']:
   d=self.scene();del d[key];self.assertGreater(check.run_data(d)['summary']['skipped'],0)
 def test_low_filter_count(self):
  r=check.run_data(self.scene(),include_low=False);s=r['summary'];self.assertEqual(r['rule_count'],s['violated_rules']+s['passed']+s['skipped']);self.assertLess(r['rule_count'],27)
 def test_unknown_rule(self):
  with self.assertRaises(ValueError):check.run_data(self.scene(),only={'typo'})
 def test_invalid_values(self):
  for val in [float('nan'),float('inf'),True,-1,0]:
   d=self.scene();d['furniture'][0]['rect']['len']=val
   with self.assertRaises(ValueError):check.run_data(d)
 def test_duplicate(self):
  d=self.scene();d['doors'][0]['id']=d['walls'][0]['id']
  with self.assertRaises(ValueError):check.run_data(d)
 def test_unit(self):
  d=self.scene();d['meta']['unit']='mm'
  with self.assertRaises(ValueError):check.run_data(d)
 def test_no_mutation(self):
  d=self.scene();original=copy.deepcopy(d);check.run_data(d);self.assertEqual(d,original)

 def test_unknown_entry_never_defaults_or_passes(self):
  d=self.scene()
  for door in d['doors']: door['is_entry']=False
  self.assertIsNone(check.Scene(d).entry())
  rules={'FS-ENT-001','FS-ENT-002','FS-ENT-003','FS-GEN-002','FS-LIV-002'}
  result=check.run_data(d,only=rules)
  self.assertEqual({r['rule_id'] for r in result['skipped']},rules)
  self.assertEqual(result['summary']['passed'],0)
  self.assertFalse(result['violations'])

 def test_vision_door_uncertainty_survives_scale_calibration(self):
  d=self.scene();d['meta']['scale_estimated']=False
  d['meta']['door_directions_confirmed']=False
  r=check.run_data(d,only={'FS-BED-002','FS-GEN-003'})
  self.assertEqual(r['summary']['passed'],0)
  self.assertEqual(len(r['skipped']),2)
  self.assertFalse(r['violations'])
