from pathlib import Path
import unittest,tempfile,threading,time,json
from types import SimpleNamespace
from unittest.mock import patch
from native.test_current_menu_reader import Reader as BaseReader, Plan, BUILD
from elite_access.menu_acquisition import CaptureControl
from elite_access.observation_context import ObservationContext,ContextIdentity,ReviewedSource,CurrentContent,FenceRejected
from elite_access.product_provider import ProductContext

class Program:
 def __init__(self,guarded,context,fence):self.guarded,self.context,self.fence=guarded,context,fence;self.retired=False;self.i=0
 def retire(self):self.retired=True;self.fence.retire()
class Ticket:
 def __init__(self,program,request,value,binding,readback,source,host,stop):self.program,self.request,self.value,self.binding,self.readback,self.source,self.host,self.stop=program,request,value,binding,readback,source,host,stop;self.used=False
 def to_record(self):return {'kind':'fixture','product_eligible':False}
 def take(self):
  if self.used or self.stop() or self.source('take') is not True or self.host('take') is not True:raise ValueError('take_invalid')
  self.used=True;return SimpleNamespace(prepared=self.value,binding=self.binding,readback=self.readback)

class Reader(BaseReader):
 def __init__(self,p):
  super().__init__(p);self.prepared_value.scope='supported_help';self.fail_compile=False;self.fail_refresh=False;self.forged=False;self.duplicate=False;self.fast=[]
 def _invented_probe(self,guarded,**kw):
  kw['emit']({'event':'invented_discovery'});plan=Plan(guarded);self.plans.append(plan)
  result={'complete':self.discovery_complete,'product_eligible':False}
  if self.discovery_complete:
   kw['_current_projection_cold_sink'](SimpleNamespace(session=guarded),result,plan);kw['read_fence_sink'](plan)
  return result
 def _load_module(self,name):
  if name in ('native.registered_ui_probe','native.current_menu_content'):return super()._load_module(name)
  if name=='native.current_focus_children_recipe':return SimpleNamespace(_compile_focus_children=self.integrated)
  if name=='native.current_focus_runtime_dependencies':return SimpleNamespace(compile_runtime_dependencies=lambda a,b,c:SimpleNamespace(_original=a))
  if name=='native.current_focus_literal_metadata':return SimpleNamespace(compile_literal_metadata=lambda a,b,c:SimpleNamespace(_runtime=a))
  if name=='native.current_focus_projection_cold':return SimpleNamespace(compile_projection_cold=lambda a,b,context:SimpleNamespace(original=a))
  if name=='native.current_literal_projection':return SimpleNamespace(compile_literal_selected_projection=self.compile,refresh_literal_selected_projection=self.refresh_fast)
  raise AssertionError(name)
 def integrated(self,io,result,*,fence,context):
  assert io.session is self.guarded and context is self.context
  return SimpleNamespace(io=io,fence=fence)
 def compile(self,descriptor,literal,report,*,context):
  if self.fail_compile:raise ValueError('fixture_compile')
  p=Program(self.guarded,context,descriptor.original.fence);self.fast.append(p);return p
 def refresh_fast(self,p,session,context,*,source_gate,host_gate,stop,on_prepared,request,emit,clock):
  if p.retired or p.guarded is not session or p.context is not context:raise ValueError('wrong_identity')
  if self.fail_refresh:
   if isinstance(self.fail_refresh,BaseException):raise self.fail_refresh
   raise ValueError('fixture_refresh_failure')
  for stage in ('before','after'):
   if stop() or source_gate(stage) is not True or host_gate(stage) is not True:raise ValueError('gate_failed')
  text=('Private','Solo','Private')[p.i%3];p.i+=1
  value=SimpleNamespace(content=CurrentContent('screen','control:'+text,label=text,role='button',focused=True),context_fingerprint='c'*64,binding_fingerprint=('d' if text=='Private' else 'e')*64,scope='supported_help')
  binding=SimpleNamespace(named=SimpleNamespace(current=SimpleNamespace(packet_id=700+p.i)));readback=on_prepared(value,binding);emit({'event':'fixture_completed'})
  if self.duplicate:on_prepared(value,binding)
  if self.forged:readback=SimpleNamespace(content=value.content)
  return Ticket(p,request,value,binding,readback,source_gate,host_gate,stop)

class Tests(unittest.TestCase):
 def setUp(self):
  self.proc=patch('subprocess.Popen',side_effect=AssertionError('process forbidden'));self.proc.start();self.addCleanup(self.proc.stop)
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.r=Reader(Path(self.tmp.name));self.addCleanup(self.r.close)
  self.c=ProductContext(BUILD,'fixture',1,9,99,'C:/fixture/game.exe');self.ctrl=CaptureControl(threading.Event(),threading.Event(),time.monotonic()+60);self.channel=object();self.host=lambda:None
  self.o=ObservationContext(ContextIdentity(BUILD,'fixture','run'),ReviewedSource('fixture','e'*64,'f'*64,'current'),channel=self.channel,verify_fence=lambda q:self.r.verify(q,self.ctrl,host_check=self.host),ttl_ns=10_000_000_000,max_fence_span_ns=1_500_000_000)
  self.r.bind_observation_context(self.o)
 def prepare(self):return self.r.prepare(self.c,self.ctrl,host_check=self.host)
 def prepare_fast(self):
  prepared=self.prepare();first=self.validate()
  self.assertTrue(first.accepted);self.assertIs(first.current.content,prepared.content)
  self.assertEqual(self.r.plans[-1].checks,1);self.assertEqual(self.r.fast[-1].i,0)
  return prepared
 def validate(self):return self.o.validate(self.o.begin_observation(channel=self.channel),channel=self.channel)
 def test_fast_three_focus_pairs_same_request(self):
  self.prepare();self.assertIsNone(self.o.current());self.assertIs(self.r.fast[0].guarded,self.r.guarded)
  self.assertTrue(self.validate().accepted);self.assertEqual(self.r.plans[0].checks,1)
  for name in ('Private','Solo','Private'):
   result=self.validate();self.assertTrue(result.accepted,result);self.assertEqual(result.current.content.label,name);self.assertIs(result.current.content,self.r.prepared.content)
 def reject_after_source_hash(self):
  control = self.ctrl
  revoked = False
  def source_checked(count):
   nonlocal revoked
   revoked = True
  def check_input():
   if revoked:
    raise FenceRejected('input_changed_before_packet')
  self.r.after_pins = source_checked
  self.ctrl = CaptureControl(control.cancel, control.host_cancel, control.deadline, before_packet=check_input)
  try:
   result = self.validate()
  finally:
   self.ctrl = control
   self.r.after_pins = lambda count: None
  self.assertEqual(result.reason, 'input_changed_before_packet')
  self.assertIsNone(self.o.current())
 def test_obsolete_input_after_source_hash_preserves_the_unused_first_check(self):
  prepared = self.prepare()
  plan = self.r.plan
  self.reject_after_source_hash()
  self.assertEqual(plan.checks, 0)
  self.assertFalse(self.r._initial_focus.used)
  self.assertFalse(plan.retired)
  self.assertIs(self.validate().current.content, prepared.content)
  self.assertEqual(plan.checks, 1)
 def test_obsolete_input_before_first_projection_keeps_prior_verified_preparation(self):
  self.prepare_fast()
  program = self.r._projection_program
  self.assertIsNone(self.r._initial_focus.accepted)
  self.reject_after_source_hash()
  self.assertFalse(program.retired)
  self.assertEqual(program.i, 0)
  self.assertEqual(self.validate().current.content.label, 'Private')
  self.assertIs(self.r._projection_program, program)
  self.assertEqual(program.i, 1)
 def test_non_help_uses_old_fence(self):
  for scope in ('supported_home','supported_options','supported_horizontal_back','supported_session_list',
                'supported_session_action','local_settings_focus','local_settings_choice_list','local_settings_dialog'):
   with self.subTest(scope=scope):
    self.r.prepared_value.scope=scope;self.prepare();self.assertIsNone(self.r._projection_program)
    self.assertEqual(self.validate().current.content.label,'Cancel');self.assertEqual(self.r.plans[-1].checks,1)
 def test_fast_failure_retires_old_and_no_slow_fallback(self):
  self.prepare_fast();self.assertTrue(self.validate().accepted);old=self.r.fast[0];self.r.fail_refresh=True;result=self.validate()
  self.assertFalse(result.accepted);self.assertIsNone(self.o.current());self.assertIsNone(self.r.prepared);self.assertTrue(old.retired);self.assertEqual(self.r.plans[0].checks,1)
 def test_fast_compile_error_never_uses_slow_path(self):
  self.r.fail_compile=True
  with self.assertRaises(Exception):self.prepare_fast()
  self.assertIsNone(self.r.prepared);self.assertIsNone(self.r._projection_program)
 def test_wrong_request_rejected_and_retired(self):
  self.prepare_fast();old=self.r.fast[0]
  with self.assertRaises(Exception):self.r.verify(object(),self.ctrl,host_check=self.host)
  self.assertTrue(old.retired);self.assertIsNone(self.r.prepared)
 def test_pair_mismatch_rejected(self):
  self.prepare_fast();self.r.forged=True;result=self.validate();self.assertFalse(result.accepted);self.assertIsNone(self.r.prepared);self.assertTrue(self.r.fast[0].retired)
 def test_post_source_failure_discards_new_pair(self):
  self.prepare_fast();self.assertTrue(self.validate().accepted);old=self.r.fast[0];cutoff=self.r.pin_calls+3;self.r.after_pins=lambda n: (_ for _ in ()).throw(ValueError('source')) if n>=cutoff else None
  result=self.validate();self.assertFalse(result.accepted);self.assertIsNone(self.o.current());self.assertIsNone(self.r.prepared);self.assertTrue(old.retired)
 def test_post_artifact_failure_retire(self):
  self.prepare_fast();old=self.r.fast[0];self.r._save=lambda name,value: (_ for _ in ()).throw(OSError('write'))
  result=self.validate();self.assertFalse(result.accepted);self.assertIsNone(self.r.prepared);self.assertTrue(old.retired)
 def test_host_after_failure_revokes_previous(self):
  self.prepare_fast();first=self.validate();self.assertTrue(first.accepted);old=self.r.fast[0];calls=[]
  def host():
   calls.append(1)
   if len(calls)==3:raise ValueError('host_after')
  self.host=host;result=self.validate()
  self.assertFalse(result.accepted);self.assertFalse(self.o.lease_is_current(first.current.lease));self.assertIsNone(self.r.prepared);self.assertTrue(old.retired)
 def test_changed_guarded_session_rejected(self):
  self.prepare_fast();old=self.r.fast[0];self.r.guarded=object();result=self.validate()
  self.assertFalse(result.accepted);self.assertIsNone(self.r.prepared);self.assertTrue(old.retired)
 def test_close_retires_fast_and_owned_session(self):
  self.prepare_fast();old=self.r.fast[0];session=self.r.session;proof=self.r.close()
  self.assertTrue(proof.complete);self.assertTrue(old.retired);self.assertTrue(session.closed);self.assertIsNone(self.r.prepared)
 def test_duplicate_callback_rejected_and_retired(self):
  self.prepare_fast();self.r.duplicate=True;result=self.validate()
  self.assertFalse(result.accepted);self.assertIsNone(self.r.prepared);self.assertTrue(self.r.fast[0].retired)
 def test_stop_after_staging_retires_pair(self):
  self.prepare_fast();old=self.r.fast[0];save=self.r._save
  def save_and_stop(name,value):save(name,value);self.ctrl.cancel.set()
  self.r._save=save_and_stop;result=self.validate()
  self.assertFalse(result.accepted);self.assertIsNone(self.o.current());self.assertIsNone(self.r.prepared);self.assertTrue(old.retired)
 def test_pair_diagnostic_matches_exact_accepted_certificate(self):
  self.prepare_fast();result=self.validate();self.assertTrue(result.accepted);cert=result.current.certificate
  data=json.loads((self.r.output/'fence-000002-pair.json').read_text(encoding='utf8'))
  self.assertEqual(data['native_packet_id'],701);self.assertIs(data['authority'],False)
  for key in ('context_epoch','observation_seq','context_fingerprint','binding_fingerprint','content_digest','completed_ns'):
   self.assertEqual(data[key],getattr(cert,key))
 def test_original_failure_record_is_saved_without_masking_error(self):
  class Failure(ValueError):pass
  self.prepare_fast();error=Failure('original');error.record={'error':{'phase':'fixture','message':'changed'},'phase_seconds':{'fixed':0.1},'collector_cleanup_required':True}
  self.r.fail_refresh=error;seen=[];verify=self.o._verify
  def wrapped(request):
   try:return verify(request)
   except BaseException as actual:seen.append(actual);raise
  self.o._verify=wrapped;result=self.validate();self.assertFalse(result.accepted);self.assertIs(seen[0],error)
  self.assertEqual(json.loads((self.r.output/'fence-000002-failure.json').read_text(encoding='utf8')),error.record)
  self.assertTrue(self.r.fast[0].retired);self.assertIsNone(self.r.prepared)
 def test_failed_failure_artifact_does_not_mask_original(self):
  class Failure(ValueError):pass
  self.prepare_fast();error=Failure('original');error.record={'error':{'phase':'fixture'}};self.r.fail_refresh=error;save=self.r._save
  def broken(name,value):
   if name.endswith('-failure.json'):raise OSError('diagnostic_write_failed')
   return save(name,value)
  self.r._save=broken;seen=[];verify=self.o._verify
  def wrapped(request):
   try:return verify(request)
   except BaseException as actual:seen.append(actual);raise
  self.o._verify=wrapped;result=self.validate();self.assertFalse(result.accepted);self.assertIs(seen[0],error)
  self.assertEqual(self.r.last_failure['artifact_error']['type'],'OSError');self.assertTrue(self.r.fast[0].retired);self.assertIsNone(self.r.prepared)
 def test_pair_artifact_failure_never_commits(self):
  self.prepare_fast();save=self.r._save
  def broken(name,value):
   if name.endswith('-pair.json'):raise OSError('pair_write_failed')
   return save(name,value)
  self.r._save=broken;result=self.validate();self.assertFalse(result.accepted);self.assertIsNone(self.o.current());self.assertIsNone(self.r.prepared);self.assertTrue(self.r.fast[0].retired)
 def test_unserializable_failure_record_preserves_original(self):
  class Failure(ValueError):pass
  self.prepare_fast();error=Failure('original');error.record={'not_json':object()};self.r.fail_refresh=error;seen=[];verify=self.o._verify
  def wrapped(request):
   try:return verify(request)
   except BaseException as actual:seen.append(actual);raise
  self.o._verify=wrapped;result=self.validate();self.assertFalse(result.accepted);self.assertIs(seen[0],error)
  self.assertEqual(self.r.last_failure['artifact_error']['type'],'TypeError');self.assertTrue(self.r.fast[0].retired);self.assertIsNone(self.r.prepared)

if __name__=='__main__':unittest.main(verbosity=2)
