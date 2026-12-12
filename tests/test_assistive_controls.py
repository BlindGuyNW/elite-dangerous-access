import hashlib
import unittest
from datetime import datetime, timedelta, timezone

from elite_access.accessibility import AccessibilityEngine, NativeSourceContract
from elite_access.assistive_controls import AssistiveController, HOTKEY_COMMANDS, help_text
from elite_access.i18n import use_language
from elite_access.protocol import Observation


class AssistiveControlsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(use_language("ko"))
        self.now = datetime(2026, 11, 3, 10, tzinfo=timezone.utc)
        self.sequence = 0
        contract = NativeSourceContract("build", "test-native", "a" * 64, "b" * 64, frozenset({"verified-binding"}))
        self.engine = AccessibilityEngine(now=lambda: self.now, trusted_native_sources=[contract])
        self.controller = AssistiveController(self.engine)

    def observation(self, source="status", kind="Status", **payload):
        self.sequence += 1
        if source == "status":
            payload = {"timestamp": self.now.isoformat(), "event": "Status", **payload}
        return Observation("build", "run", self.sequence, self.now.isoformat(), source, kind, payload)

    def native(self):
        label = "이어 하기"
        state = dict(screen_id="main", control_id="continue", role="button", label=label,
                     focused=True, visible=True, enabled=False, selected=None,
                     generation=1, source="native", observed_at=self.now.isoformat())
        proof = dict(producer_id="test-native", producer_sha256="a" * 64,
                     binding_contract_sha256="b" * 64, binding_id="verified-binding",
                     build_id="build", session_id="run", source_kind="runtime-binding",
                     control_id="continue", control_owner="menu", label_owner="localization",
                     generation=1, label_sha256=hashlib.sha256(label.encode()).hexdigest())
        return self.observation("native", "semantic_state", state=state, provenance=proof)

    @staticmethod
    def text(messages):
        return " ".join(message.text for message in messages)

    def test_help_and_callbacks_do_not_claim_stop_or_register_hotkeys(self):
        callbacks = self.controller.command_callbacks()
        self.assertEqual(set(callbacks), {"help", "repeat", "verbosity"})
        self.assertNotIn("Ctrl+Alt+F12", HOTKEY_COMMANDS)
        self.assertIn("F12", self.text(callbacks["help"]()))
        self.assertIn("기존 게임 키", self.text(callbacks["help"]()))

    def test_verbosity_cycles_and_commands_stay_available_in_quiet(self):
        expected = ("verbose", "quiet", "normal")
        for value in expected:
            response = self.controller.handle_command("verbosity")
            self.assertEqual(self.controller.verbosity, value)
            self.assertTrue(response)
        self.controller.verbosity = "quiet"
        self.assertTrue(self.controller.handle_command("help"))
        self.assertTrue(self.controller.handle_command("repeat"))

    def test_quiet_suppresses_routine_info_but_keeps_hazards_and_menu(self):
        self.controller.verbosity = "quiet"
        self.assertEqual(self.controller.consume(self.observation(Flags=0, GuiFocus=6)), [])
        messages = self.controller.consume(self.observation(Flags=(1 << 19) | (1 << 20)))
        self.assertEqual({m.key for m in messages}, {"status:low_fuel", "status:overheating"})
        self.assertTrue(self.controller.consume(self.native()))

    def test_repeat_distinguishes_unreceived_and_expired(self):
        initial = self.text(self.controller.handle_command("repeat"))
        self.assertIn("아직 게임 상태를 받지 못했습니다", initial)
        self.controller.consume(self.observation(Flags=1 << 24, Fuel={"FuelMain": 4.25}))
        fresh = self.text(self.controller.handle_command("repeat"))
        self.assertIn("주 연료 4.25톤", fresh)
        self.now += timedelta(seconds=6)
        expired = self.text(self.controller.handle_command("repeat"))
        self.assertIn("게임 상태 정보가 오래되어", expired)
        self.assertIn("마지막으로 6초 전에 확인한 상태", expired)
        self.assertIn("당시 기록", expired)
        self.assertIn("4.25", expired)
        self.assertIsNone(self.engine.status_snapshot())

    def test_old_status_is_repeated_only_on_request_with_past_tense(self):
        self.controller.verbosity = "verbose"
        self.controller.consume(self.observation(Flags=(1 << 24) | (1 << 20), Fuel={"FuelMain": 2.0}))
        self.now += timedelta(seconds=125)
        # Routine/non-status observations never replay old warnings or details.
        self.assertEqual(self.controller.consume(self.observation("journal", "Music",
            timestamp=self.now.isoformat(), event="Music")), [])
        stale = self.observation(Flags=1 << 20)
        stale.payload["timestamp"] = (self.now - timedelta(seconds=125)).isoformat()
        self.assertEqual(self.controller.consume(stale), [])
        self.controller.verbosity = "quiet"
        messages = self.controller.handle_command("repeat")
        past = next(message for message in messages if message.key == "repeat:status_last_known")
        self.assertIn("마지막으로 125초 전에 확인한 상태", past.text)
        self.assertIn("현재 상태를 확인할 수 없습니다", past.text)
        self.assertIn("당시 과열 경고가 기록되어 있었습니다", past.text)
        self.assertNotIn("과열 상태입니다", self.text(messages))
        self.assertNotIn("repeat:overheating", {message.key for message in messages})
        self.assertTrue(all(message.priority < 80 for message in messages))
        self.assertIsNone(self.engine.status_snapshot())

    def test_reset_exit_and_initial_stale_file_do_not_offer_old_state(self):
        stale = self.observation(Flags=1 << 24, Fuel={"FuelMain": 9.5})
        stale.payload["timestamp"] = (self.now - timedelta(seconds=30)).isoformat()
        self.controller.consume(stale)
        self.assertNotIn("9.5", self.text(self.controller.handle_command("repeat")))
        self.controller.consume(self.observation(Flags=1 << 24, Fuel={"FuelMain": 2.0}))
        self.engine.end_session()
        closed = self.text(self.controller.handle_command("repeat"))
        self.assertIn("세션이 종료되어", closed)
        self.assertNotIn("주 연료", closed)
        self.engine.reset_session("build", "next-run")
        reset = self.text(self.controller.handle_command("repeat"))
        self.assertIn("아직 게임 상태를 받지 못했습니다", reset)
        self.assertNotIn("당시 기록", reset)

    def test_native_repeat_preserves_verified_label_and_then_expires(self):
        self.controller.consume(self.native())
        repeated = self.text(self.controller.handle_command("repeat"))
        self.assertIn("이어 하기", repeated)
        self.assertIn("사용할 수 없음", repeated)
        self.now += timedelta(seconds=6)
        expired = self.text(self.controller.handle_command("repeat"))
        self.assertIn("메뉴 정보가 오래되어", expired)
        self.assertNotIn("이어 하기", expired)

    def test_visual_or_static_label_never_becomes_current_menu(self):
        self.controller.consume(self.observation("visual", "menu", label="이미지로 본 항목"))
        self.controller.consume(self.observation("native", "static_label", label="정적 문자열"))
        repeated = self.text(self.controller.handle_command("repeat"))
        self.assertIn("현재 메뉴 항목은 확인되지 않았습니다", repeated)
        self.assertNotIn("이미지로 본 항목", repeated)
        self.assertNotIn("정적 문자열", repeated)

    def test_manual_repeat_reads_active_warnings_even_after_dedupe(self):
        self.controller.verbosity = "quiet"
        self.controller.consume(self.observation(Flags=1 << 20))
        self.assertEqual(self.controller.consume(self.observation(Flags=1 << 20)), [])
        repeated = self.controller.handle_command("repeat")
        self.assertEqual(repeated[0].key, "repeat:overheating")
        self.assertEqual(repeated[0].priority, 100)

    def test_verbose_has_controls_but_no_continuous_fuel_chatter(self):
        self.controller.verbosity = "verbose"
        initial = self.controller.consume(self.observation(Flags=(1 << 24) | (1 << 2), Pips=[2, 8, 2], Fuel={"FuelMain": 8.4}))
        self.assertIn("착륙 장치 전개", self.text(initial))
        self.assertIn("시스템 1, 엔진 4, 무기 1", self.text(initial))
        second = self.controller.consume(self.observation(Flags=(1 << 24) | (1 << 2), Pips=[2, 8, 2], Fuel={"FuelMain": 8.3}))
        self.assertEqual(second, [])
        changed = self.controller.consume(self.observation(Flags=1 << 24, Pips=[2, 8, 2]))
        self.assertIn("착륙 장치 수납", self.text(changed))

    def test_only_real_valid_scalar_fields_are_formatted(self):
        self.controller.verbosity = "verbose"
        self.controller.consume(self.observation(Flags=0, Fuel={"FuelMain": "9"}, Cargo=-1, Heading=True,
                                                Latitude=20, Longitude=10, Altitude=100,
                                                BodyName="$unresolved;", Destination={"Name": "$unknown;"}))
        text = self.text(self.controller.handle_command("repeat"))
        self.assertNotIn("주 연료", text)
        self.assertNotIn("화물", text)
        self.assertNotIn("방위", text)
        self.assertNotIn("위도", text)
        self.assertNotIn("고도", text)
        self.assertNotIn("$", text)

    def test_foot_health_scalars_need_foot_context(self):
        self.controller.consume(self.observation(Flags=0, Flags2=0, Oxygen=0, Health=0))
        self.assertNotIn("산소", self.text(self.controller.handle_command("repeat")))
        self.controller.consume(self.observation(Flags=0, Flags2=1, Oxygen=0.75, Health=0.5))
        repeated = self.text(self.controller.handle_command("repeat"))
        self.assertIn("산소 75퍼센트", repeated)
        self.assertIn("체력 50퍼센트", repeated)

    def test_replay_commands_never_claim_live_eligibility(self):
        controller = AssistiveController(AccessibilityEngine(live=False))
        for command in ("help", "repeat", "verbosity", "unknown"):
            self.assertTrue(all(not message.live_eligible for message in controller.handle_command(command)))

    def test_unknown_command_and_malformed_observation_fail_without_input(self):
        self.assertIn("알 수 없는", self.text(self.controller.handle_command("stop")))
        self.controller.verbosity = "verbose"
        self.assertEqual(self.controller.consume({"source": "status"}), [])
        self.assertEqual(self.controller.consume([]), [])

    def test_english_parity_help_verbosity_repeat_and_verbose_controls(self):
        with use_language("en"):
            research_help = help_text(mode="research")
            product_help = help_text(mode="product")
            self.assertIn("stop research", research_help)
            self.assertIn("keeping the game running", product_help)
            self.assertNotIn("stop research", product_help)

            product_ctrl = AssistiveController(self.engine, mode="product")
            self.assertEqual(product_ctrl.handle_command("help")[0].text, product_help)
            self.assertEqual(product_ctrl.handle_command("verbosity")[0].text, "Verbosity verbose")
            self.assertIn("Unknown accessibility command", product_ctrl.handle_command("invalid")[0].text)

            self.assertIn("No game status received yet", self.text(self.controller.handle_command("repeat")))

            self.controller.verbosity = "verbose"
            initial = self.controller.consume(self.observation(
                Flags=(1 << 24) | (1 << 2) | (1 << 20), Pips=[2, 8, 2], Fuel={"FuelMain": 4.25},
            ))
            spoken_init = self.text(initial)
            self.assertIn("Controls:", spoken_init)
            self.assertIn("Landing gear deployed", spoken_init)
            self.assertIn("Pips Systems 1, Engines 4, Weapons 1", spoken_init)

            fresh_repeat = self.text(self.controller.handle_command("repeat"))
            self.assertIn("Game state:", fresh_repeat)
            self.assertIn("Main fuel 4.25 tons", fresh_repeat)

            self.now += timedelta(seconds=125)
            expired_msgs = self.controller.handle_command("repeat")
            past = next(m for m in expired_msgs if m.key == "repeat:status_last_known")
            self.assertIn("Game state is stale", past.text)
            self.assertIn("Last verified 125 seconds ago", past.text)
            self.assertIn("warnings recorded at that time: overheating", past.text)


if __name__ == "__main__":
    unittest.main()
