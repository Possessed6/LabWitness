"""A live source may keep appending while a verified report is drafted."""
from pathlib import Path
from unittest.mock import patch
import brief_fixture
import unittest

import test_v35
from v3_fixture import Lab, msg, line, review_all
import core
import delivery
import onboard
import reader
import reports


class Snapshot(Lab):
    def test_multiple_windows_and_native_receipts(self):
        prior=0
        for n in range(5):
            p=self.begin()
            self.assertEqual(p["after"],prior)
            if n:
                self.assertEqual(p["counts"],{"assistant":1,"user":1})
                self.assertIn(f"第{n}轮网格",str(p["evidence"]))
            self.append(f"第{n+1}轮网格正在计算。")
            self.append("请继续整理。","user")
            original=self.log.read_bytes()
            body=self.call("seal",p["token"],"--mobile")["final_text"]
            self.assertIn("又收到 2 条对话",body)
            self.assertNotIn(f"第{n+1}轮网格",body)
            self.assertEqual(reports.status(self.task)["baseline"],prior)
            self.mm.end(body)
            self.assertEqual(delivery.reconcile(self.task)["through"],p["through"])
            prior=p["through"]
            self.assertEqual(original,self.log.read_bytes())
        final,_=self.publish()
        self.assertEqual(final["counts"],{"assistant":1,"user":1})
        self.assertEqual(reports.brief(self.task)["counts"],{})
        self.assertTrue(self.call("audit")["consistent"])

    def test_already_scanned_during_composition(self):
        p=self.begin()
        self.append("网格文件已生成。")
        self.call("scan")
        self.append("第二批仍在整理。")
        body=self.call("seal",p["token"])["final_text"]
        self.assertIn("又收到 2 条对话",body)
        self.mm.end(body+"改动")
        with self.assertRaisesRegex(ValueError,"不一致"):
            self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],0)

    def test_more_than_four_chunks_without_chasing_the_writer(self):
        p=self.begin()
        for i in range(12):
            self.append(f"第{i}组读数整理中。")
        saved=reader.read_chunk
        calls=[]
        def writing(req):
            result=saved(req)
            calls.append(result["until"])
            self.append("检查之后的下一步。")
            return result
        with patch.object(reader,"CHUNK",1),patch.object(reader,"read_chunk",writing):
            body=self.call("seal",p["token"])["final_text"]
        self.assertEqual(len(calls),12)
        self.assertEqual(len(set(calls)),1)
        self.assertIn("又收到 12 条对话",body)
        self.mm.end(body)
        delivery.reconcile(self.task)
        self.assertEqual(self.begin()["counts"]["assistant"],24)

    def test_unchanged_report_has_no_extra_banner(self):
        p=self.begin()
        body=self.call("seal",p["token"])["final_text"]
        self.assertNotIn("留待下轮",body)

    def test_quiet_draft_has_visible_boundary(self):
        self.publish()
        p=self.begin("本轮未见新消息，不能确认是否仍在运行。")
        self.append("第一组求解结束。")
        text=self.call("seal",p["token"],"--mobile")["final_text"]
        self.assertTrue(text.startswith("本报依据北京时间"))
        self.assertIn("又收到 1 条对话",text)
        self.assertNotIn("第一组求解结束",text)

    def test_decision_amid_many_later_messages(self):
        p=self.begin()
        self.append("第一组读数整理中。")
        self.append("改用平均值作为验收标准。")
        for i in range(200):
            self.append(f"整理第{i}组。")
        with self.assertRaisesRegex(ValueError,"证据"):
            self.call("seal",p["token"])
        self.assertFalse(reports.status(self.task)["sealed"])
        self.assertEqual(reports.status(self.task)["baseline"],0)

    def test_change_after_rescan_before_commit(self):
        p=self.begin()
        scan=core.scan
        def overlap(*args,**kw):
            result=scan(*args,**kw)
            self.append("撤回许可。","user")
            scan(self.task)
            return result
        with patch.object(core,"scan",overlap),self.assertRaisesRegex(ValueError,"证据"):
            self.call("seal",p["token"])

    def test_restriction_even_without_keyword_alert(self):
        p=self.begin()
        self.append("必须保留原始测点。","user")
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])

    def test_regression_or_outage(self):
        p=self.begin()
        self.raw(line("event_msg",payload=dict(type="thread_rolled_back",num_turns=1)))
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])

    def test_incomplete_record_does_not_advance(self):
        p=self.begin()
        self.raw('{"type":"response_item"')
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])
        self.assertFalse(reports.status(self.task)["sealed"])

    def test_receipt_cannot_extend_past_frozen_boundary(self):
        p=self.begin()
        self.append("网格尚在生成。")
        self.call("scan")
        with core.connection(self.task,True) as (db,_):
            db.execute("UPDATE reports SET hi=hi+1 WHERE token=?",(p["token"],))
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])

    def test_cannot_release_on_a_stale_draft(self):
        p=self.begin("可以按新方案验收。")
        self.append("新一轮计算已完成。")
        body=self.call("seal",p["token"])["final_text"]
        self.assertIn("留待下轮",body)
        self.assertEqual(self.call("status")["baseline"],0)
        self.mm.end(body)
        self.assertEqual(delivery.reconcile(self.task)["through"],p["through"])
        self.assertEqual(self.begin()["counts"].get("assistant"),1)

    def test_receipt_does_not_ack_a_modified_upper_bound(self):
        p=self.begin()
        self.append("第三组仍在计算。")
        self.mm.end(self.call("seal",p["token"])["final_text"])
        with core.connection(self.task,True) as (db,_):
            db.execute("UPDATE reports SET hi=hi+1 WHERE token=?",(p["token"],))
        with self.assertRaisesRegex(ValueError,"区间"):
            self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],0)

    def test_scheduled_cycle_catches_up_large_append(self):
        self.call("config","--quiet","off")
        with patch.object(reader,"CHUNK",1):
            for i in range(8):
                self.append(f"第{i}组已整理。")
            p=self.begin("仍需核对。",scheduled=True)
        self.assertEqual(p["counts"]["assistant"],9)

    def test_negative_clearance_statement(self):
        p=self.begin("目前无法确认是否通过验收。")
        self.append("另一组已开始计算。")
        self.assertIn("留待下轮",self.call("seal",p["token"])["final_text"])

    def test_claude_interleaved_with_codex(self):
        self.second()
        p=self.begin()
        review_all(self.task,p)
        self.append("第一组已整理。")
        with self.claude.open("a",encoding="utf8") as f:
            f.write(line("assistant",sessionId=self.claude.stem,message={"content":"第二组已整理。"}))
        text=delivery.seal(self.task,p["token"])["final_text"]
        self.mm.end(text)
        delivery.reconcile(self.task)
        q=self.begin()
        self.assertEqual(q["counts"],{"assistant":2})
        self.assertEqual([s["messages"] for s in q["dialogue_scope"]["by_source"]],[1,1])


class InterruptedIntake(unittest.TestCase):
    setUp=test_v35.Resume.setUp
    source=test_v35.Resume.source

    def test_continue_pre_upgrade_unsealed_turn(self):
        mm=self.mm
        mm.begin()
        old=delivery.cycle(self.task,full=True)["packet"]
        review_all(self.task,old)
        Path(old["input"]).write_text("中断前原稿。",encoding="utf8")
        with self.src.open("a",encoding="utf8") as f:
            f.write(msg("第二组仍在整理。"))
        core.scan(self.task)
        mm.end("本次未封稿。")
        plan=onboard.resume_first(self.task)
        self.assertEqual(plan["session_id"],mm.sid)
        self.assertEqual(plan["reason"],"unsealed")
        mm.begin()
        step=delivery.cycle(self.task,full=True)
        self.assertTrue(step["retired_unsealed"])
        p=step["packet"]
        self.assertEqual(p["after"],0)
        review_all(self.task,p)
        Path(p["input"]).write_text(brief_fixture.example("第二组仍需核实。"),encoding="utf8")
        with self.src.open("a",encoding="utf8") as f:
            f.write(msg("第三组也已开始。"))
        reply=delivery.seal(self.task,p["token"])["final_text"]
        self.assertIn("留待下轮",reply)
        mm.end(reply)
        self.assertEqual(onboard.check(self.task)["action"],"create_cron")
        self.assertEqual(reports.status(self.task)["baseline"],0)
        self.assertEqual(Path(old["input"]).read_text("utf8"),"中断前原稿。")
        mm.begin()
        next_report=delivery.cycle(self.task)["packet"]
        self.assertEqual(next_report["after"],p["through"])
        self.assertEqual(next_report["counts"],{"assistant":1})
        self.assertIn("第三组也已开始",str(next_report["evidence"]))
