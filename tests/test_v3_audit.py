"""Proof continuity and independent review coverage."""
from unittest.mock import patch
from pathlib import Path
import json
from v3_fixture import Lab, review_all
import reports
import core
import minimax
import delivery


class Audit(Lab):
    def test_exact_three_reports_with_interleaved_followup(self):
        self.publish()
        self.append("甲"*14500+"第五组出现测点超限，原要求不能通过。"+"乙"*14300,"assistant")
        self.publish()
        self.mm.begin()
        self.mm.end("只回复追问")
        self.publish()
        st=self.call("status")
        with patch.object(core,"request",side_effect=AssertionError("不允许回源")):
            r=self.call("audit","--native")
        self.assertTrue(r["complete"],r["problems"])
        self.assertEqual((r["reports"],r["verified"],r["native_finals_checked"]),(3,3,3))
        self.assertEqual(r["items_with_review"],1)
        self.assertEqual(r["baseline"],r["latest"])
        self.assertEqual(self.call("status"),st)

    def test_gap_in_review_pages_blocks_seal_even_if_queue_deleted(self):
        self.append("甲"*13400+"撤回之前的批准，不能提交。"+"乙"*12000,"user")
        p=self.begin()
        review_all(self.task,p)
        with core.connection(self.task,True) as (db,_):
            db.execute("DELETE FROM review_log WHERE start=6500")
        with self.assertRaisesRegex(ValueError,"补读"):
            self.call("seal",p["token"])
        self.assertFalse(self.call("status")["sealed"])

    def test_old_archive_edit_is_detected_without_repeating_historical_scan(self):
        first,_=self.publish()
        self.publish()
        (self.folder/"reports"/(first["token"]+".md")).write_text("合成篡改",encoding="utf8")
        self.assertEqual(self.call("brief")["counts"],{})
        r=self.call("audit")
        self.assertFalse(r["complete"])
        self.assertIn("归档",str(r["problems"]))

    def test_last_body_missing_prevents_false_progress(self):
        first,_=self.publish()
        (self.folder/"reports"/(first["token"]+".md")).rename(self.folder/"held.md")
        self.assertFalse(self.call("audit")["consistent"])
        with self.assertRaisesRegex(ValueError,"audit"):
            self.call("prepare")
        self.assertEqual(self.call("status")["baseline"],first["through"])

    def test_packet_after_seal_cannot_change(self):
        p=self.begin()
        text=self.call("seal",p["token"])["final_text"]
        self.mm.end(text)
        with core.connection(self.task,True) as (db,d):
            db.execute("""UPDATE reports SET packet=json_set(packet,'$.goal','新要求') WHERE token=?""",(p["token"],))
        with self.assertRaises(ValueError):
            self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],0)

    def test_packet_before_seal_cannot_change(self):
        p=self.begin()
        with core.connection(self.task,True) as (db,d):
            db.execute("""UPDATE reports SET packet=json_set(packet,'$.goal','未批准的新要求')""")
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])

    def test_unlinked_receipt_blocks_next_brief(self):
        self.publish()
        with core.connection(self.task,True) as (db,d):
            db.execute("UPDATE delivered SET message='not the same message'")
        self.assertFalse(self.call("audit")["complete"])
        with self.assertRaises(ValueError):
            self.call("brief")

    def test_consistency_is_separate_from_native_check(self):
        self.publish()
        self.mm.log.write_bytes(b"")
        self.assertTrue(self.call("audit")["consistent"])
        self.assertFalse(self.call("audit","--native")["complete"])
        self.call("stop")
        with patch.object(minimax,"locate",side_effect=AssertionError("不能访问平台")):
            with self.assertRaises(ValueError):
                self.call("audit","--native")
            self.assertTrue(self.call("audit")["complete"])

    def test_empty_audit_cannot_be_called_proof_of_delivery(self):
        r=self.call("audit")
        self.assertEqual(r["reports"],0)
        self.assertEqual(r["verified"],0)
        self.assertIn("不能证明",r["scope"])

    def test_overwritten_body_in_database_detected(self):
        self.publish()
        with core.connection(self.task,True) as (db,d):
            db.execute("UPDATE reports SET body='本次均值通过。'")
        self.assertFalse(self.call("audit")["complete"])
        with self.assertRaises(ValueError):
            self.call("brief")
