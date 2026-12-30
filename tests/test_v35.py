"""V3.5 offline tests. All paths, logs, sessions and scheduler rows are synthetic."""
import json
from pathlib import Path
import sqlite3
import brief_fixture
import unittest
from unittest.mock import patch

import test_v34_onboard as fixture
import onboard
import core
import delivery
import reader
import reports
from v3_fixture import Lab,Replica,as_v3,line,msg,review_all


class Intake(Lab):
    def many(self):
        self.append("仿真发散。"+"甲"*14000,"result")
        for n in range(65):
            self.append(f"步骤{n}。","user")
            if n%5==0:
                self.append("异常，仿真发散。"+"乙"*8950,"result")
        self.append("我把阈值从 0.05 改到 0.10。")
        self.append("代理间转述（不代表用户选择） 需要核实。","result")

    def test_full_dialogue_and_bounded_tool_review(self):
        self.many()
        original=self.log.read_bytes()
        p=self.begin()
        h=p["coverage"]["history_review"]
        self.assertGreater(h["deferred_characters"],65000)
        self.assertEqual(h["through"],p["through"])
        with self.assertRaises(ValueError):
            delivery.seal(self.task,p["token"])
        pages=review_all(self.task,p)
        ids={e["id"] for e in p["evidence"] if not e["cut"]}
        ids.update(e["id"] for page in pages for e in page["evidence"])
        with core.connection(self.task) as (db,_):
            must={r[0] for r in db.execute("""SELECT e.id FROM events e LEFT JOIN signals s ON e.id=s.eid
                    WHERE kind='user' OR (kind='assistant' AND s.eid IS NOT NULL)
                    OR body LIKE '代理间转述（%'""")}
            self.assertTrue(len(must)>=67 and must<=ids)
            for item in h["tool_results_on_demand"].values():
                self.assertTrue(db.execute("SELECT 1 FROM signals WHERE eid=?",(item["first"],)).fetchone())
        self.assertLess(len(pages),10)
        self.mm.end(delivery.seal(self.task,p["token"])["final_text"])
        delivery.reconcile(self.task,p["token"])
        self.assertEqual(original,self.log.read_bytes())
        for _ in range(9):
            self.append("仿真发散。"+"丙"*10000,"result")
        p=self.begin()
        self.assertIsNone(p["coverage"]["history_review"])
        self.assertGreater(p["coverage"]["review_required"],0)
        self.assertGreater(len(review_all(self.task,p)),10)

    def test_short_history_keeps_tool_review(self):
        self.append("异常，仿真发散。"+"丙"*9000,"result")
        p=self.begin()
        self.assertIsNone(p["coverage"]["history_review"])
        self.assertGreater(p["coverage"]["review_required"],0)

    def test_retry_never_expands_history(self):
        self.many()
        p=self.begin()
        self.mm.end("准备中断")
        self.append("仿真发散。"+"丁"*11000,"result")
        q=self.begin()
        self.assertEqual(q["coverage"]["history_review"]["through"],p["through"])
        self.assertTrue(any(e["id"]>p["through"] and e["kind"]=="result"
                        for page in review_all(self.task,q) for e in page["evidence"]))

    def test_identical_command_failures(self):
        for _ in range(160):
            self.raw(line("event_msg",payload=dict(type="item_completed",
                          item=dict(type="CommandExecution",status="failed",exit_code=2))))
        h=self.begin()["coverage"]["history_review"]
        self.assertEqual(h["command_failures"][0]["count"],160)

    def test_claude_tool_output(self):
        self.second()
        with self.claude.open("a",encoding="utf8") as stream:
            for _ in range(10):
                stream.write(line("user",sessionId=self.claude.stem,message=dict(content=[
                    dict(type="tool_result",content="仿真发散。"+"戊"*11000),
                    dict(type="text",text="每个试样单独核对。")])))
        p=self.begin()
        self.assertTrue(p["coverage"]["history_review"])
        self.assertEqual(p["counts"]["user"],11)  # initial Claude user plus ten tool pairs


class Resume(unittest.TestCase):
    source=fixture.Onboarding.source

    def setUp(self):
        fixture.Onboarding.setUp(self)
        self.src=self.source()
        with self.src.open("a",encoding="utf8") as f:
            f.write(msg("禁止改动试验标准。","user")+msg("中间读数。")+msg("批准仅用于图例。","user"))
        self.initial=self.src.read_bytes()
        r=onboard.start("codex","目标",minutes=120)
        self.task=r["task"]
        self.mm=mm=Replica(self)
        as_v3(mm)
        db=sqlite3.connect(mm.db)
        db.executescript("""
            ALTER TABLE local_runtime_sessions ADD COLUMN status DEFAULT 'idle';
            ALTER TABLE local_runtime_v2_cron_definitions ADD COLUMN name;
            ALTER TABLE local_runtime_v2_cron_definitions ADD COLUMN agent_name;
            ALTER TABLE local_runtime_v2_cron_definitions ADD COLUMN prompt;
            ALTER TABLE local_runtime_v2_scheduler_jobs ADD COLUMN schedule_json;
        """)
        db.close()
        mm.begin()
        mm.end(r["initial"].split()[-1])
        onboard.bind(self.task,mm.sid)

    def plan(self):
        return onboard.resume_first(self.task)

    def finish(self):
        self.mm.begin()
        p=delivery.cycle(self.task,full=True)["packet"]
        review_all(self.task,p)
        Path(p["input"]).write_text(brief_fixture.example("首轮仍需核实数据，不能放行。"),encoding="utf8")
        self.mm.end(delivery.seal(self.task,p["token"])["final_text"])
        self.assertEqual(self.plan()["action"],"inspect_first")
        self.assertEqual(onboard.check(self.task)["action"],"create_cron")
        self.assertEqual(self.src.read_bytes(),self.initial)
        self.assertEqual(reports.status(self.task)["baseline"],0)

    def incident(self):
        extract=reader.extract
        def old(row,tool):
            for kind,text in extract(row,tool):
                if text=="中间读数。":
                    raise ValueError("old reader")
                yield kind,text
        self.mm.begin()
        with patch.object(reader,"extract",old):
            p=delivery.cycle(self.task,full=True)
        self.assertFalse(p["complete"])
        self.mm.end(p["incident"]["phone_text"])
        self.assertEqual(reports.status(self.task)["sources"][0]["parse_history"]["lines"],1)

    def test_replay_and_deliver(self):
        self.incident()
        before=reports.status(self.task)
        plan=self.plan()
        self.assertTrue(plan["replayed"])
        self.assertEqual(plan["session_id"],self.mm.sid)
        self.assertEqual((plan["minutes"],plan["quiet"]),("120","01:00-09:00"))
        after=reports.status(self.task)
        self.assertEqual(before["knowledge"],after["knowledge"])
        self.assertGreater(after["knowledge"],0)
        self.assertEqual(after["sources"][0]["parse_history"]["lines"],0)
        self.assertEqual(reports.page(self.task,kind="assistant")["events"][0]["body"],"中间读数。")
        with self.assertRaises(ValueError):
            self.plan()
        self.finish()

    def test_outage_then_retry(self):
        self.mm.begin()
        with patch.object(core,"request",side_effect=OSError("offline")):
            result=delivery.cycle(self.task)
        self.mm.end(result["incident"]["phone_text"])
        self.assertEqual(self.plan()["reason"],"incident")
        with self.assertRaises(ValueError):
            self.plan()
        self.finish()

    def test_unsealed_continuation(self):
        self.mm.begin()
        p=delivery.cycle(self.task)["packet"]
        self.mm.end("中断")
        self.assertEqual(self.plan()["reason"],"unsealed")
        self.assertEqual(reports.status(self.task)["pending"],p["token"])
        self.finish()

    def test_already_sent_after_handshake(self):
        self.assertEqual(self.plan()["reason"],"handshake")
        with self.assertRaises(ValueError):
            self.plan()
        self.mm.begin()
        self.mm.end("新的一轮")
        with self.assertRaises(ValueError):
            self.plan()

    def test_changed_source(self):
        self.incident()
        self.src.write_bytes(self.initial.replace("中间".encode(),"不同".encode()))
        with self.assertRaises(ValueError):
            self.plan()
        self.assertEqual(reports.status(self.task)["sources"][0]["parse_history"]["lines"],1)

    def test_still_malformed(self):
        self.mm.begin()
        with self.src.open("ab") as f:
            f.write(b"{broken-json}\n")
        p=delivery.cycle(self.task)
        self.mm.end(p["incident"]["phone_text"])
        before=reports.status(self.task)
        with self.assertRaisesRegex(ValueError,"缺口"):
            self.plan()
        self.assertEqual(before,reports.status(self.task))

    def test_intervening_turn(self):
        self.incident()
        self.mm.begin()
        self.mm.end("已经有别的请求")
        with self.assertRaisesRegex(ValueError,"后续轮次"),patch.object(core,"request",side_effect=AssertionError):
            self.plan()

    def test_existing_job_or_stopped(self):
        self.incident()
        with patch.object(onboard,"jobs",return_value=[{}]),self.assertRaisesRegex(ValueError,"定时"):
            self.plan()
        with core.connection(self.task,True) as (db,_):
            core.put(db,"enabled",0)
        with self.assertRaises(ValueError),patch.object(core,"request",side_effect=AssertionError):
            self.plan()

    def test_manual_archive_preserved(self):
        self.incident()
        with core.connection(self.task,True) as (db,_):
            db.execute("INSERT INTO archive(category,topic,body,refs) VALUES('事项','原记录','待核对','[]')")
        before=reports.status(self.task)
        with self.assertRaisesRegex(ValueError,"档案"):
            self.plan()
        self.assertEqual(before,reports.status(self.task))

    def test_rollback_on_late_failure(self):
        import first_report
        self.incident()
        before=reports.status(self.task)
        install=first_report.install
        def fail(*args):
            install(*args)
            raise ValueError("模拟提交中断")
        with patch.object(first_report,"install",fail),self.assertRaisesRegex(ValueError,"模拟提交中断"):
            self.plan()
        self.assertEqual(before,reports.status(self.task))
        self.assertEqual(self.plan()["action"],"send_once")

    def test_stop_during_replay(self):
        self.incident()
        request=core.request
        def stop(action,cfg,**kw):
            if action=="chunk":
                with core.connection(self.task,True) as (db,_):
                    core.invalidate(db)
                    core.put(db,"enabled",0)
            return request(action,cfg,**kw)
        with patch.object(core,"request",stop),self.assertRaises(ValueError):
            self.plan()
        state=reports.status(self.task)
        self.assertFalse(state["enabled"])
        self.assertEqual(state["sources"][0]["parse_history"]["lines"],1)

    def test_other_session_after_unsealed(self):
        self.mm.begin()
        delivery.cycle(self.task)
        self.mm.end("首报中断")
        self.mm.begin()
        self.mm.end("新请求")
        with self.assertRaisesRegex(ValueError,"后续轮次"):
            self.plan()
