from dataclasses import replace
import unittest
from test_current_menu_provider import CurrentMenuProviderTests, prepared

class ProviderContext(unittest.TestCase):
 setUp=CurrentMenuProviderTests.setUp
 wait_for=CurrentMenuProviderTests.wait_for
 start=CurrentMenuProviderTests.start
 finish=CurrentMenuProviderTests.finish
 send=CurrentMenuProviderTests.send
 message=CurrentMenuProviderTests.message
 accept=CurrentMenuProviderTests.accept
 def test_text_change_and_focus_transition_discard_prior_message(self):
  self.start()
  first=replace(prepared("Controls","A",binding="desc1"),scope="supported_options",context_texts=(("description","old description"),))
  old=self.accept(first);self.provider.message_started(old);self.assertIn("old description",old.text)
  changed=replace(prepared("Controls","A",binding="desc2"),scope="supported_options",context_texts=(("description","new description"),))
  new=self.accept(changed);self.assertIn("new description",new.text);self.assertFalse(self.provider.message_is_current(old));self.provider.message_started(new)
  focus=replace(prepared("Audio","B",binding="desc3"),scope="supported_options",context_texts=(("description","audio description"),))
  latest=self.accept(focus);self.assertIn("audio description",latest.text);self.assertNotIn("new description",latest.text);self.assertFalse(self.provider.message_is_current(new))

 def test_help_card_reads_heading_before_description_and_repeat_restarts_both(self):
  self.start()
  card = prepared("Private Group Session", "A", binding="group")
  card = replace(card, scope="supported_help",
   content=replace(card.content, position=2, count=5, position_scope="current_visible_list", enabled=False),
   context_texts=(("description", "Exact description.\r\n\r\nCan't connect to Frontier servers"),))
  completed = {"outcome": "completed", "status_code": 0}
  self.send(card)
  first, = self.wait_for(lambda: self.provider.poll_messages(verified_only=True))
  self.assertEqual(first.text, "Private Group Session, Can't connect to Frontier servers, "
   "사용할 수 없음, 현재 표시 5개 중 2")
  self.provider.message_started(first)
  self.provider.message_finished(first, completed, True)
  next_fence = self.send(card, hold=True)
  self.assertEqual(self.provider.poll_messages(verified_only=True), [])
  next_fence.release.set()
  description, = self.wait_for(lambda: self.provider.poll_messages(verified_only=True))
  self.assertEqual(description.text, "설명: Exact description.")
  self.provider.message_started(description)
  self.provider.message_finished(description, completed, True)

  repeated, = self.provider.repeat_messages()
  self.assertEqual(repeated.text, first.text)
  self.provider.message_started(repeated)
  self.provider.message_finished(repeated, completed, True)
  self.assertEqual(self.accept(card).text, description.text)

 def test_help_card_navigation_invalidates_previous_description(self):
  self.start()
  first = replace(prepared("Open Play", "A"), scope="supported_help",
   context_texts=(("description", "Original visible description"),))
  latest = replace(prepared("Solo Play", "B"), scope="supported_help",
   context_texts=(("description", "New visible description"),))
  completed = {"outcome": "completed", "status_code": 0}
  heading = self.accept(first)
  self.provider.message_started(heading)
  self.provider.message_finished(heading, completed, True)
  stale_description = self.accept(first)
  self.clock.advance(1_500_000_001)
  self.assertFalse(self.provider.message_is_current(stale_description))
  latest_heading = self.accept(latest)
  self.assertFalse(self.provider.message_is_current(stale_description))
  self.assertEqual(latest_heading.text, "Solo Play")

 def test_long_dialog_sequential_complete_uses_new_fences_and_exact_text(self):
  from elite_access.current_menu_provider import focus_text
  self.start()
  value=replace(prepared("Confirm","A",binding="dialog-long"),scope="local_settings_dialog",
   context_texts=(("title","T"*2048),("body","B"*2048)))
  message=self.accept(value);parts=[];keys=[]
  while True:
   parts.append(message.text);keys.append(message.key);self.assertLessEqual(len(message.text),4096)
   self.provider.message_started(message)
   self.provider.message_finished(message,{"outcome":"completed","status_code":0},True)
   if self.provider._batch is None:break
   message=self.accept(value)
  self.assertEqual("".join(parts),focus_text(value));self.assertTrue(parts[0].startswith("Confirm"))
  self.assertEqual(len(keys),len(set(keys)));self.assertGreater(len(parts),1)
 def test_cancel_retries_only_current_chunk_after_fresh_and_focus_change_discards(self):
  self.start();value=replace(prepared("Confirm","A",binding="long"),scope="local_settings_dialog",
   context_texts=(("title","T"*2048),("body","B"*2048)))
  first=self.accept(value);self.provider.message_started(first);self.provider.message_finished(first,{"outcome":"completed","status_code":0},True)
  second=self.accept(value);self.provider.message_started(second);self.provider.message_finished(second,{"outcome":"cancelled","status_code":1223},True)
  retry=self.accept(value);self.assertEqual(retry.text,second.text);self.assertNotEqual(retry.text,first.text)
  self.provider.message_started(retry);new=prepared("New focus","B");self.accept(new)
  self.assertFalse(self.provider.message_is_current(retry));self.assertIsNone(self.provider._batch)
 def test_chunk_boundaries_and_unicode(self):
  from elite_access.current_menu_provider import _speech_chunks
  for text in ("x"*4096,"a"*159+"e\u0301"+"z"*500,"a"*159+"👩\u200d💻"+"z"*500,"a"*159+"🇰🇷"+"z"*500,"a"+" "*2048+"b"+"z"*4096,"a"*158+"e\u0301"+" "*5):
   pieces=_speech_chunks(text);self.assertEqual("".join(pieces),text);self.assertTrue(all(0<len(p)<=4096 and p.strip() for p in pieces))
   self.assertTrue(all(not p.startswith(("\u0301","\u200d","🇷")) and not p.endswith(("\u200d","🇰")) for p in pieces))

 def test_repeat_uses_sequential_path_and_restarts_at_first_chunk(self):
  from elite_access.current_menu_provider import focus_text
  self.start();value=replace(prepared("Confirm","A",binding="long"),scope="local_settings_dialog",
   context_texts=(("title","T"*300),("body","B"*300)))
  first=self.accept(value);parts=[];m=first
  while True:
   parts.append(m.text);self.provider.message_started(m);self.provider.message_finished(m,{"outcome":"completed","status_code":0},True)
   if self.provider._batch is None:break
   m=self.accept(value)
  self.assertEqual("".join(parts),focus_text(value))
  self.provider._pending=None
  repeated=self.provider.repeat_messages();self.assertEqual(len(repeated),1);self.assertEqual(repeated[0].text,first.text)
  self.provider.message_started(repeated[0]);self.provider.message_finished(repeated[0],{"outcome":"completed","status_code":0},True)
  following=self.accept(value);self.assertEqual(following.text,parts[1])
 def test_input_epoch_discards_remaining_and_stale_callback(self):
  from elite_access.input_observation import InputEpochGate
  import threading
  self.reader.block_prepare=threading.Event();self.start()
  self.assertTrue(self.reader.prepared_event.wait(1))
  gate=InputEpochGate(self.host.context,self.host.owner,clock_ns=self.clock)
  # Install before the first fence is requested; no OS hook is used.
  with self.provider._lock:self.provider._input_gate=gate
  gate.bind();gate.foreground(True,neutral=True);self.clock.advance(10)
  self.reader.block_prepare.set()
  value=replace(prepared("Confirm","A",binding="long"),scope="local_settings_dialog",
   context_texts=(("title","T"*300),("body","B"*300)))
  first=self.accept(value);self.provider.message_started(first);self.provider.message_finished(first,{"outcome":"completed","status_code":0},True)
  second=self.accept(value);self.provider.message_started(second);gate.event(39,True);gate.event(39,False)
  self.assertFalse(self.provider.message_is_current(second));self.assertIsNone(self.provider._batch)
  self.provider.message_finished(second,{"outcome":"completed","status_code":0},True)
  self.assertIsNone(self.provider._batch)
  self.clock.advance(10);new=self.accept(value);self.assertEqual(new.text,first.text)

 def test_xml_forbidden_context_is_reported_without_mutating_source(self):
  self.start();value=replace(prepared("Confirm","A",binding="invalid-xml"),scope="local_settings_dialog",
   context_texts=(("title","Title"),("body","alpha\x01omega")))
  message=self.accept(value)
  self.assertTrue(message.text.startswith("Confirm"));self.assertIn("전달할 수 없는",message.text)
  self.assertNotIn("\x01",message.text);self.assertEqual(self.provider._prepared.context_texts,value.context_texts)

 def test_actual_queue_sequential_chunk_and_focus_cancel(self):
  from elite_access.speech_output import ProductSpeechQueue
  from test_speech_output import FakeTransport
  self.start();value=replace(prepared("Confirm","A",binding="long"),scope="local_settings_dialog",
   context_texts=(("title","T"*300),("body","B"*300)))
  transport=FakeTransport();queue=ProductSpeechQueue(transport,is_current=self.provider.message_is_current,
   on_message_started=self.provider.message_started,on_message_finished=self.provider.message_finished)
  try:
   first=self.accept(value);queue.enqueue([first]);c0=transport.call();c0.finish()
   self.wait_for(lambda:self.provider._batch is not None and self.provider._batch["cursor"]==1)
   second=self.accept(value);queue.enqueue([second]);c1=transport.call(1)
   self.assertNotEqual(c0.text,c1.text)
   self.accept(prepared("New focus","B"));queue.refresh()
   self.assertTrue(transport.cancel_entered.wait(1));self.assertFalse(self.provider.message_is_current(second))
  finally:
   queue.stop(0);transport.release_all();queue.stop(1)
   self.assertFalse(queue.status()["worker_alive"])

 def test_large_combining_cluster_keeps_every_codepoint(self):
  from elite_access.current_menu_provider import _speech_chunks
  text="A"+"\u0301"*200+"Z"*200
  parts=_speech_chunks(text)
  self.assertEqual("".join(parts),text);self.assertTrue(parts[0].startswith("A"+"\u0301"*200))
  self.assertTrue(all(len(p)<=4096 and p.strip() for p in parts))
  tail="a"+"\u0301"*200+" "*200
  self.assertEqual(_speech_chunks(tail),(tail,))

 def test_completed_A_then_partial_B_then_A_resets_and_B_restarts(self):
  self.start()
  def value(label,key):
   return replace(prepared(label,key,binding=key),scope="local_settings_dialog",context_texts=(("title",key*300),("body",key*300)))
  a,b=value("A","A"),value("B","B")
  m=self.accept(a); a_first=m.text
  while True:
   self.provider.message_started(m);self.provider.message_finished(m,{"outcome":"completed","status_code":0},True)
   if self.provider._batch is None:break
   m=self.accept(a)
  bm=self.accept(b);b_first=bm.text;self.provider.message_started(bm);self.provider.message_finished(bm,{"outcome":"completed","status_code":0},True)
  bsecond=self.accept(b);self.provider.message_started(bsecond)
  again=self.accept(a);self.assertEqual(again.text,a_first);self.assertFalse(self.provider.message_is_current(bsecond))
  bagain=self.accept(b);self.assertEqual(bagain.text,b_first);self.assertEqual(self.provider._batch['cursor'],0)

 def test_late_success_after_current_age_expiry_does_not_advance(self):
  self.start();value=replace(prepared("Confirm","A",binding="age"),scope="local_settings_dialog",context_texts=(("title","T"*300),("body","B"*300)))
  first=self.accept(value);self.provider.message_started(first);self.clock.advance(1_500_000_001)
  self.assertFalse(self.provider.message_is_current(first))
  self.provider.message_finished(first,{"outcome":"completed","status_code":0},True)
  self.assertEqual(self.provider._batch['cursor'],0)
  retry=self.accept(value);self.assertEqual(retry.text,first.text)

 def test_late_success_does_not_complete_expired_original_lease(self):
  self.start();value=replace(prepared("Confirm","A",binding="long"),scope="local_settings_dialog",context_texts=(("title","T"*300),("body","B"*300)))
  first=self.accept(value);self.provider.message_started(first)
  for seq in range(2,14):
   step=self.send(value,hold=True);self.clock.advance(900_000_000);step.release.set();self.assertTrue(step.returned.wait(1))
   self.wait_for(lambda:self.provider._observations.current().certificate.observation_seq>=seq)
  self.assertFalse(self.provider.message_is_current(first))
  self.provider.message_finished(first,{"outcome":"completed","status_code":0},True)
  self.assertEqual(self.provider._batch['cursor'],0)
  retry=self.accept(value);self.assertEqual(retry.text,first.text)

if __name__=="__main__":unittest.main(verbosity=2)
