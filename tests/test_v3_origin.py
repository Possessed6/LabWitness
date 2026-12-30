"""Only exact scheduled origin AND cross-turn receipt checks count."""
from contextlib import ExitStack
from datetime import timedelta
from unittest.mock import patch
from v3_fixture import Lab,review_all
from run_fixture import FakeRuns
from soak_v3 import Clock
import core
import delivery
import minimax
import native_fixture
import reader
import reports


class Origin(Lab):
    def setUp(self):
        super().setUp()
        self.sim=FakeRuns(self.mm)
        self.clock=Clock()
        self.clock.at=self.clock.start
        env=ExitStack()
        self.addCleanup(env.close)
        for obj,k,value in ((core,"now",self.clock.now),(reports,"now",self.clock.now),
                            (minimax,"time",self.clock),(native_fixture,"time",self.clock),(reader,"time",self.clock)):
            env.enter_context(patch.object(obj,k,value))
        self.call("config","--quiet","off")

    def turn(self,origin="scheduled",extra=False):
        self.clock.at+=timedelta(hours=1)
        p=self.begin("本轮核查冷却曲线。",scheduled=not extra)
        review_all(self.task,p)
        r=delivery.seal(self.task,p["token"])
        self.mm.end(r["final_text"])
        return self.sim.done(origin)

    def end(self,origin="scheduled"):
        self.clock.at+=timedelta(hours=1)
        self.mm.begin()
        with patch.object(core,"request",side_effect=AssertionError("收尾访问来源")):
            self.call("closeout")
        self.mm.end("核对结束。")
        return self.sim.done(origin)

    def test_exact_automated_chain_including_last_receipt(self):
        for _ in range(3):
            self.turn()
        state=self.call("status")
        self.assertTrue(state["sealed"])
        partial=self.call("trace")
        self.assertEqual(partial["verified_reports"],2)
        self.assertEqual(partial["pending"],1)
        self.assertEqual(partial["scheduled_observations_without_confirmed_report"],1)
        self.assertEqual(partial["longest_confirmed_chain"],2)
        self.end()
        with patch.object(core,"request",side_effect=AssertionError("追溯访问来源")):
            out=self.call("trace")
        self.assertEqual(out["scheduled_runs"],4)
        self.assertEqual(out["matched_observations"],3)
        self.assertEqual(out["scheduled_reports"],3)
        self.assertEqual(out["verified_by_scheduled_cycle"],2)
        self.assertEqual(out["verified_by_scheduled_closeout"],1)
        self.assertEqual(out["longest_confirmed_chain"],3)
        self.assertEqual(out["pending"],0)
        self.assertFalse(out["production_qualified"])
        self.assertNotIn(self.mm.sid,str(out))
        self.assertNotIn("冷却曲线",str(out))
        with self.assertRaises(ValueError):
            self.call("closeout")

    def test_manual_trigger_even_if_program_flag_is_scheduled(self):
        self.turn("manual")
        self.end()
        info=self.call("trace")
        self.assertEqual(info["manual_runs"],1)
        self.assertEqual(info["scheduled_reports"],0)
        self.assertEqual(info["unmatched_observations"],1)
        self.assertEqual(info["longest_confirmed_chain"],0)

    def test_extra_request_with_no_reserved_call_cannot_count(self):
        self.turn(extra=True)
        self.end()
        self.assertEqual(self.call("trace")["scheduled_reports"],0)

    def test_manual_or_explicit_closeout_never_proves_unattended(self):
        self.turn()
        self.end("manual")
        self.turn()
        self.call("reconcile")
        r=self.call("trace")
        self.assertEqual(r["scheduled_reports"],2)
        self.assertEqual(r["manual_or_unmatched_receipts"],2)
        self.assertEqual(r["longest_confirmed_chain"],0)

    def test_near_time_is_not_a_join_key(self):
        self.turn()
        self.end()
        self.sim.alter("UPDATE local_runtime_turn_ingress SET client_request_id=client_request_id||'extra'")
        self.assertEqual(self.call("trace")["exact_scheduled_turns"],0)

    def test_duplicate_entry_never_confirms(self):
        self.turn()
        self.end()
        self.sim.alter("INSERT INTO local_runtime_turn_ingress SELECT * FROM local_runtime_turn_ingress")
        self.assertEqual(self.call("trace")["longest_confirmed_chain"],0)

    def test_different_session_rejected(self):
        self.turn()
        self.end()
        self.sim.alter("UPDATE local_runtime_v2_cron_runs SET session_id='mvs_alternate'")
        self.assertEqual(self.call("trace")["exact_scheduled_turns"],0)

    def test_duplicate_or_unfinished_slots_are_not_evidence(self):
        self.turn()
        self.end()
        self.sim.alter("UPDATE local_runtime_turn_ingress SET status='processing'")
        self.assertEqual(self.call("trace")["exact_scheduled_turns"],0)
        self.sim.alter("UPDATE local_runtime_turn_ingress SET status='completed'")
        self.sim.alter("UPDATE local_runtime_v2_cron_runs SET scheduled_for_ms=10")
        self.assertEqual(self.call("trace")["exact_scheduled_turns"],0)

    def test_origin_not_enough_when_final_was_altered(self):
        self.turn()
        self.end()
        self.mm.log.write_bytes(self.mm.log.read_bytes().replace("冷却曲线".encode(),"加热曲线".encode()))
        with self.assertRaises(ValueError):
            self.call("trace")

    def test_empty_run_table_never_proves_a_chain(self):
        self.assertEqual(self.call("trace")["longest_confirmed_chain"],0)
        self.sim.alter("DROP TABLE local_runtime_turn_ingress")
        with self.assertRaisesRegex(ValueError,"运行来源"):
            self.call("trace")

    def test_stop_does_not_allow_runtime_lookups(self):
        self.turn()
        self.call("stop")
        with patch.object(minimax,"_db",side_effect=AssertionError("停用后读取了应用")):
            for op in ("trace","closeout"):
                with self.assertRaises(ValueError):
                    self.call(op)

    def interrupted_after_receipt(self,origin="scheduled"):
        self.turn()
        self.clock.at+=timedelta(hours=1)
        self.mm.begin()
        item=self.call("cycle","--scheduled")
        self.assertTrue(item["confirmed"])
        self.sim.done(origin,completed=False)
        return item["confirmed"]["through"]

    def test_recheck_after_interrupt_is_independent_of_original_receipt(self):
        base=self.interrupted_after_receipt()
        self.turn()
        self.assertEqual(self.call("status")["baseline"],base)
        self.assertEqual(len(self.query("SELECT * FROM delivered")),1)
        self.assertEqual(len(self.query("SELECT * FROM audit WHERE action='receipt_rechecked'")),1)
        self.end()
        proof=self.call("trace")
        self.assertEqual(proof["verified_after_interruption"],1)
        self.assertEqual(proof["verified_by_scheduled_cycle"],0)
        self.assertEqual(proof["verified_by_scheduled_closeout"],1)
        self.assertEqual(proof["manual_or_unmatched_receipts"],0)
        self.assertEqual(proof["longest_confirmed_chain"],1)

    def test_manual_interruption_cannot_be_upgraded(self):
        self.interrupted_after_receipt("manual")
        self.turn()
        self.end()
        proof=self.call("trace")
        self.assertEqual(proof["verified_after_interruption"],0)
        self.assertEqual(proof["manual_or_unmatched_receipts"],1)

    def test_changed_message_after_interruption_blocks_next_seal(self):
        base=self.interrupted_after_receipt()
        self.mm.log.write_bytes(self.mm.log.read_bytes().replace("冷却曲线".encode(),"加热曲线".encode()))
        self.append("撤回后续实验的批准","user")
        self.clock.at+=timedelta(hours=1)
        self.mm.begin()
        item=self.call("cycle","--scheduled")
        self.assertFalse(item["complete"])
        self.assertIn("复验",item["hold"])
        self.assertIn("撤回",str(item["urgent"]))
        self.assertEqual(self.call("status")["baseline"],base)
        self.assertEqual(len(self.query("SELECT * FROM delivered")),1)
        self.assertFalse(self.call("status")["pending"])
