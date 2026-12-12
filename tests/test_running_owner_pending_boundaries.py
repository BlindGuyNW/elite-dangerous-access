import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
import json, sys, unittest
from elite_access.runtime import ProductWorker, PRODUCT_ACTIVE
import test_running_owner_pending as fixtures

class Independent(fixtures.RunningOwnerPendingTests):
 def test_pending_blocks_nonmenu_output_and_host_acquisition(self):
  obs,_=self.create_observer();self.image_failure()
  from input_fakes import wait_for
  wait_for(lambda:(obs.owner_exit_transition or {}).get('status')=='pending')
  self.worker.controller=Mock();self.worker.state.update(product_running=True,phase=PRODUCT_ACTIVE)
  self.assertFalse(self.worker.message_is_current(SimpleNamespace(lease=None)))
  self.worker.controller.message_is_current.assert_not_called()
  self.worker.acquisition_owner_token='test'
  with self.assertRaisesRegex(RuntimeError,'host_context_changed'):
   self.worker.acquisition_host_check(self.context,self.owner)
 def test_pending_rejects_resume_and_repeat_but_accepts_stop(self):
  obs,_=self.create_observer();self.image_failure()
  from input_fakes import wait_for
  wait_for(lambda:(obs.owner_exit_transition or {}).get('status')=='pending')
  with TemporaryDirectory() as tmp:
   self.worker.session=Path(tmp);(self.worker.session/'commands').mkdir();(self.worker.session/'receipts').mkdir()
   self.worker.handled=set();self.worker.state.update(phase=PRODUCT_ACTIVE,product_running=True)
   self.worker.record=Mock();self.worker.start_cycle=Mock();self.worker.command_messages=Mock()
   self.worker.pause=Mock(return_value=True)
   def issue(ident,kind,command=None):
    d={'id':ident,'mode':'product','session_id':'fixture','generation':1,'kind':kind,'created_at':datetime.now(timezone.utc).isoformat()}
    if command is not None:d['command']=command
    (self.worker.session/'commands'/f'{ident}.json').write_text(json.dumps(d))
    self.worker.process_commands()
    return json.loads((self.worker.session/'receipts'/f'{ident}.json').read_text(encoding='utf8'))
   r=issue('a'*32,'resume');self.assertFalse(r['success'])
   r=issue('b'*32,'announce','repeat');self.assertFalse(r['success']);self.assertIn('product_input_owner_exit_unconfirmed',r['error'])
   r=issue('c'*32,'stop');self.assertTrue(r['success']);self.worker.pause.assert_called_once()
   self.worker.start_cycle.assert_not_called();self.worker.command_messages.assert_not_called()

if __name__=='__main__':
 suite=unittest.TestSuite(Independent(n) for n in ('test_pending_blocks_nonmenu_output_and_host_acquisition','test_pending_rejects_resume_and_repeat_but_accepts_stop'))
 unittest.TextTestRunner(verbosity=2).run(suite)

