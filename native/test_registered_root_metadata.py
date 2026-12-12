from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
import io, json, sys, unittest
ROOT=Path(__file__).resolve().parents[1]
from native import registered_ui_probe as probe
from native import current_registered_root_metadata as helper
from native.test_registered_dialog_text import RegisteredDialogMemory

class Tests(unittest.TestCase):
 def capture(self, memory, **kwargs):
  with patch.object(helper,'read_current_object_methods',return_value={'fixture':True}) as methods:
   result, requests=memory.capture_registered(root_metadata=True,**kwargs)
   return result, requests, methods
 def test_same_registered_root_and_native_end(self):
  m=RegisteredDialogMemory();result,requests,methods=self.capture(m)
  self.assertTrue(result['complete'],result.get('error')); d=result['root_metadata_research']
  self.assertTrue(d['native_end_verified']);self.assertFalse(d['product_eligible']);self.assertEqual(len(d['nodes']),1)
  methods.assert_called_once();self.assertEqual(methods.call_args.kwargs['method_container_count'],2)
  self.assertEqual(methods.call_args.kwargs['max_reads'],1800);self.assertEqual(methods.call_args.kwargs['max_seconds'],3)
 def test_chain_drift_and_end_rejection_discard(self):
  for field,value in [('root_changes_at_finish',True),('end_override',{'packet_id':2}),('end_override',{'validated':False}),('end_override',{'commands':0})]:
   with self.subTest(field=field,value=value):
    m=RegisteredDialogMemory();setattr(m,field,value);r,_,_=self.capture(m)
    self.assertFalse(r['complete']);self.assertNotIn('root_metadata_research',r)
 def test_absent_unique_and_malformed_flags(self):
  m=RegisteredDialogMemory()
  for args in ({'root_metadata':1},{'root_metadata':True,'dialog_text':True},
               {'root_metadata':True,'details':True},{'root_metadata':True,'read_fence_sink':lambda _:None},
               {'root_metadata_path':['foo']},{'root_metadata':True,'root_metadata_text':True},
               {'root_metadata':True,'root_metadata_path':['x']*9}):
   with self.subTest(args=args),self.assertRaisesRegex(ValueError,'options_invalid'):
    m.capture_registered(**args)
  self.assertIsNone(m.packet_id)
 def test_text_branch_never_calls_method_and_parent_membership(self):
  # Controlled traversal substitutes only the observed graph edges; the failure
  # from ascend must prevent late text registration, not promote a sibling.
  class Session: packet_id=1;module_base=0x100000
  class IO: session=Session();phase='before';pending_late_texts=[]
  g=MagicMock();g.from_display.return_value={'display':100};g.inspect.return_value={};g.reference.return_value={'display':200}
  g.ascend.side_effect=ValueError('not_ancestor')
  c=[{'chain':{'root':'0x1000','root_owner_slot':'0x2000'},'root':{},'root_class':'CreditsApp'}]
  with patch.object(helper,'ControlOptionsPacket',return_value=g),patch.object(helper,'read_current_object_methods') as methods:
   with self.assertRaisesRegex(ValueError,'not_ancestor'):helper.read_current_root_metadata(IO(),c,path=('field',),text=True)
   methods.assert_not_called();self.assertEqual(IO.pending_late_texts,[])
 def test_root_nonunique_is_unknown_without_reading_graph(self):
  class Session: packet_id=1;module_base=0x100000
  class IO: session=Session();phase='before';pending_late_texts=[]
  with patch.object(helper,'ControlOptionsPacket') as graph:
   self.assertEqual(helper.read_current_root_metadata(IO(),[])['state'],'root_absent')
   self.assertEqual(helper.read_current_root_metadata(IO(),[{},{}])['state'],'root_not_unique')
   graph.assert_not_called()
 def test_text_path_defers_owned_leaf_without_methods(self):
  class Session: packet_id=1;module_base=0x100000
  class IO: session=Session();phase='before'
  x=IO();x.pending_late_texts=[]
  g=MagicMock();root={'display':100};leaf={'display':200};g.from_display.return_value=root;g.inspect.return_value={};g.reference.return_value=leaf;g.describe.return_value={}
  c=[{'chain':{'root':'0x1000','root_owner_slot':'0x2000'},'root':{},'root_class':'CreditsApp'}]
  with patch.object(helper,'ControlOptionsPacket',return_value=g),patch.object(helper,'read_current_object_methods') as methods:
   r=helper.read_current_root_metadata(x,c,path=('textField',),text=True)
   self.assertEqual(r['text']['text_state'],'pending_late_text');self.assertEqual(len(x.pending_late_texts),1)
   self.assertIs(x.pending_late_texts[0][1],leaf);g.ascend.assert_called_once_with(200,100);methods.assert_not_called()
 def test_cli_research_only_sources_and_coordinator_fail_closed(self):
  m=RegisteredDialogMemory();completed,_,_=self.capture(m)
  for failure in ('product','sources','coordinator'):
   with self.subTest(failure=failure),TemporaryDirectory() as tmp:
    out=Path(tmp)/'capture';state={'session_id':'fixture','game':m.game,'mode':'product' if failure=='product' else 'research'}
    changes=[(state,None,{})]*3+[({**state,'mode':'product'},None,{})]
    context=MagicMock();context.__enter__.return_value.digest='fixture-only'
    closure=[{'source':'one'},{'source':'two' if failure=='sources' else 'one'}]
    with patch.object(probe,'ROOT',ROOT),patch.object(probe,'state_key',return_value='fixture'), \
         patch.object(probe,'require_current_state',side_effect=changes), \
         patch.object(probe,'ModuleWatchSession',return_value=context) as opened, \
         patch.object(probe,'_root_metadata_source_closure',side_effect=closure), \
         patch.object(probe,'probe_registered_ui',return_value=dict(completed)), \
         redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
     args=['--state','state.json','--collector','fixture.exe','--output',str(out),'--root-metadata']
     if failure=='product':
      with self.assertRaises(SystemExit):probe.main(args)
      opened.assert_not_called();continue
     self.assertEqual(probe.main(args),2);saved=json.loads((out/'summary.json').read_text(encoding='utf8'))
     self.assertNotIn('root_metadata_research',saved)
     self.assertIn('source_closure_changed' if failure=='sources' else 'coordinator_changed',saved['error']['message'])
if __name__=='__main__': unittest.main()
