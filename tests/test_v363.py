"""Periodic sealed batches with paraphrased final replies never jam later cycles."""
from v3_fixture import Lab, review_all
import core
import delivery
import integrity
import reports


class PeriodicMismatchRecovery(Lab):
    def second_with_mismatch(self, suffix="顺手补一句总结说明。"):
        first = self.publish("第一轮读数已完成，仍需后续对照。")
        self.append("第二轮对照数据已经出表。")
        p2 = self.begin("两组对照方向一致，仍待复核。")
        review_all(self.task, p2)
        body = self.call("seal", p2["token"])["final_text"]
        self.mm.end(body + suffix)
        return first, p2, body

    def test_independent_turn_retires_mismatch_and_covers_full_range(self):
        first, p2, body = self.second_with_mismatch()
        base = self.call("status")["baseline"]
        self.assertEqual(str(base), str(p2["after"]))
        self.mm.begin()
        self.append("第三批独立复测也开始整理。")
        r = delivery.cycle(self.task)
        self.assertTrue(r["complete"])
        self.assertTrue(r["retired_mismatched"])
        self.assertIn("这不是覆盖缺口", r.get("recovery_note", ""))
        pkt = r["packet"]
        self.assertEqual(pkt["after"], p2["after"])
        self.assertGreater(pkt["through"], p2["through"])
        self.assertNotEqual(pkt["token"], p2["token"])
        state = self.call("status")
        self.assertEqual(state["baseline"], base)
        self.assertFalse(state["sealed"])
        self.assertTrue(state["pending"])
        with core.connection(self.task) as (db, _):
            archived = core.get(db, "rejected_" + p2["token"])
        self.assertIsNotNone(archived)
        import json
        arch = json.loads(archived)
        self.assertEqual(arch["seal_expected"], body)
        self.assertIn("顺手补一句总结说明", arch["body"])
        self.assertEqual(len(self.query("SELECT * FROM audit WHERE action='retired_mismatched'")), 1)

        review_all(self.task, pkt)
        self.draft(pkt, "本轮重新覆盖全部待核区间，结论仍待验证。")
        final = self.call("seal", pkt["token"])["final_text"]
        self.mm.end(final)
        delivery.reconcile(self.task)
        with core.connection(self.task) as (db, _):
            intervals = [(r["lo"], r["hi"]) for r in db.execute(
                "SELECT lo,hi FROM reports WHERE published IS NOT NULL ORDER BY rowid").fetchall()]
        self.assertEqual(intervals, [(0, p2["after"]), (p2["after"], pkt["through"])])
        self.assertTrue(integrity.audit(self.task, True)["consistent"])

    def test_no_later_turn_keeps_hold_and_batch(self):
        _, p2, _ = self.second_with_mismatch()
        r = delivery.cycle(self.task)
        self.assertFalse(r["complete"])
        self.assertTrue(r.get("hold"))
        state = self.call("status")
        self.assertEqual(state["pending"], p2["token"])
        self.assertTrue(state["sealed"])

    def test_first_report_without_published_uses_existing_flow(self):
        p = self.begin("首报数据仍在整理。")
        review_all(self.task, p)
        body = self.call("seal", p["token"])["final_text"]
        self.mm.end(body + "已合格。")
        self.mm.begin()
        self.append("下一条普通进度。")
        r = delivery.cycle(self.task)
        self.assertFalse(r["complete"])
        self.assertTrue(r.get("hold"))
        self.assertEqual(self.call("status")["pending"], p["token"])

    def test_source_withdrawal_still_surfaces_after_retirement(self):
        _, p2, _ = self.second_with_mismatch()
        self.mm.begin()
        self.append("撤回之前允许改变验收标准的许可，恢复原判据。", "user")
        r = delivery.cycle(self.task)
        self.assertTrue(r["complete"])
        self.assertTrue(r["retired_mismatched"])
        self.assertGreater(r["packet"]["attention"]["new_count"], 0)
        self.assertIn("撤回", str(r["packet"]["attention"]))

    def test_stop_resume_generation_change_is_not_retired(self):
        _, p2, _ = self.second_with_mismatch()
        self.call("stop")
        self.call("resume")
        self.mm.begin()
        self.append("恢复后的普通记录。")
        r = delivery.cycle(self.task)
        self.assertFalse(r["complete"])
        self.assertTrue(r.get("hold"))
        self.assertEqual(self.call("status")["pending"], p2["token"])
