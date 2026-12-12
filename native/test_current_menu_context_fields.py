import json,unittest
from dataclasses import replace
from native.test_current_menu_content import Fixture,CurrentMenuUnsupported
from native.current_menu_content import _digest
from elite_access.current_menu_provider import focus_text
from native.fixtures.current_selected_projection_test_fixture import projection_fixture
from native.fixtures.current_focus_children_test_fixture import move
from native.current_focus_projection_fresh import refresh_selected_projection,ProjectionFreshUnsupported
from native.current_focus_projection_cold import canonical

class ContextCases(unittest.TestCase):
 def test_card_description_and_dialog_fields_are_in_binding_and_speech(self):
  for scope in ("supported_help","supported_options"):
   with self.subTest(scope=scope):
    f=Fixture(scope);first=f.prepare();self.assertEqual(first.context_texts,(("description","Current description\r"),));self.assertIn("Current description",focus_text(first))
    row=f.details["artifacts"]["renderer-summary.json"]["controls"][0];f.late(row,"description","Revised description",row["description_source"]);second=f.prepare()
    self.assertEqual(first.content,second.content);self.assertNotEqual(first.binding_fingerprint,second.binding_fingerprint);self.assertIn("Revised description",focus_text(second))
  f=Fixture("local_settings_dialog");first=f.prepare();self.assertIn("Are you sure?",focus_text(first));self.assertIn("Discard these changes?",focus_text(first))
  m=f.details["menu"];f.late(m,"body","Changed body",m["body_source"]);second=f.prepare()
  self.assertEqual(first.content,second.content);self.assertNotEqual(first.binding_fingerprint,second.binding_fingerprint);self.assertIn("Changed body",focus_text(second))
 def test_description_foreign_owner_rejected(self):
  f=Fixture("supported_help");row=f.details["artifacts"]["renderer-summary.json"]["controls"][0]
  row["description_source"]["named_path"][0]["binding"]["value"]="0x1"
  with self.assertRaises(CurrentMenuUnsupported):f.prepare()
 def test_same_focus_changed_text_rejected_before_fresh_pair(self):
  s,c,r,p=projection_fixture();f=r._base_recipe._text_refresh.fields[5]
  s.write(f.paragraphs[0].baseline_buffer,b"XX")
  with self.assertRaises(ProjectionFreshUnsupported):
   refresh_selected_projection(p,s,c,source_gate=lambda _:True,host_gate=lambda _:True,stop=lambda:False,clock=lambda:s.now).take()
  self.assertTrue(p._retired)
 def test_current_row_uses_own_fresh_checked_description(self):
  s,c,r,p=projection_fixture();d=p._descriptor;updated=[]
  for row in d._rows:
   envelope=json.loads(row._binding_json);envelope["context_texts"]=[["description",row.description]]
   updated.append(replace(row,_binding_json=canonical(envelope)))
  d._rows=tuple(updated)
  d._cold_prepared=replace(d._cold_prepared,context_texts=(("description",d._rows[0].description),),binding_fingerprint=_digest(json.loads(d._rows[0]._binding_json)))
  move(s,r,index=2)
  ticket=refresh_selected_projection(p,s,c,source_gate=lambda _:True,host_gate=lambda _:True,stop=lambda:False,clock=lambda:s.now)
  pair=ticket.take();self.assertEqual(pair.prepared.context_texts,(("description","D2"),));self.assertEqual(pair.prepared.content.label,"F2");self.assertIn("D2",focus_text(pair.prepared));self.assertEqual(pair.prepared.binding_fingerprint,_digest(json.loads(d._rows[2]._binding_json)))


if __name__=="__main__":unittest.main(verbosity=2)
