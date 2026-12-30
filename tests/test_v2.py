"""Regression cases from the two independent reviews, using disposable local data."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import sqlite3
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import monitor
import core
import delivery
import minimax
import reader
import reports
from native_fixture import Replica
from test_monitor import A,B,msg,obj,cli


class V2(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.top=Path(t.name)
        m=patch.object(core,"ROOT",self.top/"work")
        m.start()
        self.addCleanup(m.stop)
        self.mm=Replica(self)
        self.path=self.top/("rollout-demo-"+A+".jsonl")
        self.head=obj("session_meta",payload=dict(id=A,cwd=str(self.top),originator="Codex Desktop"))
        self.initial=self.head+msg("A"*4100)+msg("PASS")+msg("B"*4200)
        self.path.write_text(self.initial,encoding="utf8")
        self.init("m")
        self.attach("m")

    def init(self,t):
        cli("init",t,"--project","p","--topic","test","--title","demo")

    def attach(self,t,*args):
        return cli("attach",t,"--tool","codex","--path",str(self.path),*args)

    def bind(self):
        cli("config","m","--session-id",self.mm.sid)

    def append(self,text,role="assistant"):
        with self.path.open("a",encoding="utf8") as f:
            f.write(msg(text,role))

    def sealed(self,body="对照样本尚无异常"):
        self.bind()
        self.mm.begin()
        packet=delivery.cycle("m")["packet"]
        Path(packet["input"]).write_text(body,encoding="utf8")
        return packet,delivery.seal("m",packet["token"],"仅用于合成评测")["final_text"]

    def test_old_declaration_and_fake_file_are_never_proof(self):
        core.scan("m")
        p=cli("prepare","m")
        Path(p["input"]).write_text("旧稿",encoding="utf8")
        Path(p["input"]).with_suffix(".visible.md").write_text("旧稿",encoding="utf8")
        for action in (("ack","m",p["token"],"--summary","旧稿","--posted"),
                       ("seal","m",p["token"],"--summary","旧稿"),("reconcile","m")):
            with self.assertRaises(ValueError):
                cli(*action)
        self.assertEqual(reports.status("m")["baseline"],0)

    def test_two_realistic_cycles_no_replay_or_reused_id(self):
        one,body=self.sealed()
        mid=self.mm.end(body)
        self.mm.begin()
        second=delivery.cycle("m")
        self.assertEqual(second["confirmed"]["proof"]["message"],mid)
        two=second["packet"]
        self.assertEqual(two["counts"],{})
        Path(two["input"]).write_text(body,encoding="utf8")
        delivery.seal("m",two["token"],"两轮正文相同")
        Path(two["input"]).with_suffix(".visible.md").write_text(body,encoding="utf8")
        self.append("禁止放行，验收标准变更，需要你确认","user")
        result=cli("cycle","m")
        self.assertFalse(result["complete"])
        self.assertIn("禁止放行",str(result["urgent"]))
        self.assertEqual(reports.status("m")["baseline"],one["through"])
        self.mm.end(body,mid=mid)
        with self.assertRaises(ValueError):
            delivery.reconcile("m")
        self.assertEqual(reports.status("m")["pending"],two["token"])

    def test_same_body_new_proof_allowed(self):
        one,body=self.sealed()
        self.mm.end(body)
        delivery.reconcile("m")
        self.append("新增")
        two,other=self.sealed(body)
        self.mm.end(other)
        receipt=cli("reconcile","m",two["token"])
        self.assertEqual(receipt["through"],one["through"]+1)
        self.assertEqual(reports.status("m")["baseline"],two["through"])
        self.assertTrue(Path(receipt["file"]).is_file())
        with self.assertRaises(ValueError):
            delivery.reconcile("m")

    def test_decline_after_end_and_cross_turn(self):
        self.bind()
        self.mm.begin()
        self.mm.end("同文")
        p=cli("cycle","m")["packet"]
        Path(p["input"]).write_text("同文",encoding="utf8")
        with self.assertRaises(ValueError):
            delivery.seal("m",p["token"],"补签")
        self.mm.begin()
        delivery.seal("m",p["token"],"本轮证据")
        self.mm.begin()
        self.mm.end("同文")
        with self.assertRaises(ValueError):
            delivery.reconcile("m")

    def test_reversed_decision_unit_swap_and_tamper(self):
        draft="试样甲的温度是 50 K，试样乙的温度是 60 K。不能通过。"
        for changed in (draft.replace("不能","可以"),draft.replace("K","℃"),
                        draft.replace("甲","丙").replace("乙","甲").replace("丙","乙"),
                        draft.replace("不能","无法")):
            p,_=self.sealed(draft)
            self.mm.end(changed)
            with self.assertRaises(ValueError):
                delivery.reconcile("m")
            with self.assertRaises(ValueError):
                reports.ack("m",p["token"],"摘要",True,self.mm.sid,True)
            Path(p["input"]).write_text(changed,encoding="utf8")
            with self.assertRaises(ValueError):
                delivery.reconcile("m")
            self.assertEqual(reports.status("m")["baseline"],0)
            reports.cancel("m",p["token"])

    def test_wrong_time_and_tool_results(self):
        _,body=self.sealed()
        self.mm.post("toolResult",body)
        with self.assertRaises(ValueError):
            delivery.reconcile("m")
        self.mm.end(body,stamp=1)
        with self.assertRaises(ValueError):
            delivery.reconcile("m")

    def test_archive_retry_atomicity(self):
        p,body=self.sealed()
        self.mm.end(body)
        with patch.object(core,"put",side_effect=ValueError("interrupted")):
            with self.assertRaises(ValueError):
                delivery.reconcile("m")
        self.assertEqual(reports.status("m")["baseline"],0)
        self.assertEqual(delivery.reconcile("m")["through"],p["through"])
        self.assertEqual(len(list((core.task_dir("m")/"reports").glob("*.md"))),1)

    def test_manifest_mismatch(self):
        self.mm.manifest.write_text("{}",encoding="utf8")
        with self.assertRaises(ValueError):
            self.bind()

    def test_misbind_and_unapproved_sharing(self):
        self.bind()
        self.init("two")
        with self.assertRaises(ValueError):
            cli("config","two","--session-id",self.mm.sid)
        with self.assertRaises(ValueError):
            self.attach("two")
        self.assertEqual(self.attach("two","--share-source")["shared_with"],["m"])
        self.assertEqual(reports.status("two")["session_id"],"")

    def test_binding_race(self):
        self.init("two")
        def bind(t):
            try:
                cli("config",t,"--session-id",self.mm.sid)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as ex:
            self.assertEqual(sum(ex.map(bind,["m","two"])),1)

    def test_rewrite_middle_and_rebuild(self):
        core.scan("m")
        self.path.write_text(self.initial.replace("PASS","FAIL"),encoding="utf8")
        self.assertFalse(core.scan("m")["complete"])
        self.assertTrue(reports.search("m","PASS")["events"])
        self.assertIn("改写",str(reports.alerts("m")))
        with self.assertRaises(ValueError):
            cli("handover","m","1","--path",str(self.path))
        cli("handover","m","1","--path",str(self.path),"--rebuild")
        self.assertTrue(core.scan("m")["complete"])
        self.assertEqual(len(reports.search("m","FAIL")["events"]),1)
        self.assertTrue(reports.search("m","PASS")["events"])
        self.assertEqual(core.scan("m")["sources"][0]["events"],0)

    def test_registration_before_scan_and_parser(self):
        self.path.write_text(self.initial.replace(A,B),encoding="utf8")
        self.assertFalse(core.scan("m")["complete"])
        with self.assertRaises(ValueError):
            cli("attach","m","--tool","claude","--path",str(self.path))
        with self.assertRaises(ValueError):
            cli("handover","m","1","--path",str(self.path),"--rebuild")

    def test_wrong_id_appended_is_not_skipped(self):
        core.scan("m")
        with self.path.open("a",encoding="utf8") as f:
            f.write(obj("session_meta",payload=dict(id=B))+msg("错误归属"))
        self.assertFalse(core.scan("m")["complete"])
        self.assertEqual(reports.search("m","错误归属")["events"],[])

    def test_relocation_and_rotation(self):
        core.scan("m")
        moved=self.path.with_name("rollout-next-"+A+".jsonl")
        self.path.rename(moved)
        shutil.copyfile(moved,self.path)
        self.assertFalse(core.scan("m")["complete"])
        with moved.open("a",encoding="utf8") as f:
            f.write(msg("轮换后唯一一条新消息"))
        cli("handover","m","1","--path",str(moved))
        self.assertEqual(core.scan("m")["sources"][0]["events"],1)
        self.assertEqual(len(reports.search("m","唯一一条")["events"]),1)

    def test_outage_recovery_and_no_repeated_gap(self):
        core.scan("m")
        other=self.path.with_suffix(".unavailable")
        self.path.rename(other)
        self.assertFalse(core.scan("m")["complete"])
        self.assertFalse(core.scan("m")["complete"])
        gap=reports.alerts("m")["candidates"][0]["id"]
        with self.assertRaises(ValueError):
            cli("prepare","m")
        other.rename(self.path)
        self.append("恢复后补读一次")
        self.assertTrue(core.scan("m")["complete"])
        self.assertEqual(core.scan("m")["sources"][0]["events"],0)
        self.assertEqual(len(reports.search("m","恢复后补读")["events"]),1)
        self.assertEqual(reports.alerts("m")["open_count"],1)
        ref=reports.page("m",kind="recovered")["events"][0]["id"]
        cli("resolve","m",str(gap),"--ref",str(ref),"--reason","同源恢复已补读")
        self.assertEqual(reports.alerts("m")["open_count"],0)

    def test_stop_while_inflight(self):
        wait,go=Event(),Event()
        original=core.request
        def slow(*a,**kw):
            wait.set()
            go.wait(6)
            return original(*a,**kw)
        hi=reports.status("m")["latest"]
        with patch.object(core,"request",slow), ThreadPoolExecutor(1) as ex:
            read=ex.submit(core.scan,"m")
            try:
                self.assertTrue(wait.wait(3))
                start=time.monotonic()
                cli("stop","m")
                self.assertLess(time.monotonic()-start,1.5)
            finally:
                go.set()
            self.assertTrue(read.result(timeout=3)["stopped"])
        self.assertEqual(reports.status("m")["latest"],hi)

    def test_stop_resume_cannot_commit_old_generation(self):
        original=core.request
        def toggle(action,*a,**kw):
            result=original(action,*a,**kw)
            if action=="chunk":
                cli("stop","m")
                cli("resume","m")
            return result
        with patch.object(core,"request",toggle):
            self.assertTrue(core.scan("m")["interrupted"])
        self.assertEqual(reports.status("m")["latest"],1)
        self.assertTrue(core.scan("m")["complete"])

    def test_no_source_after_stop_cancel_local(self):
        p,body=self.sealed()
        cli("stop","m")
        with patch.object(core,"request",side_effect=AssertionError("read while stopped")):
            self.assertTrue(cli("cycle","m")["stopped"])
            for cmd in (("attach","m","--tool","codex","--path",str(self.path)),
                        ("related","m","1"),("cache","m","1","data.csv"),
                        ("handover","m","1","--path",str(self.path))):
                with self.assertRaises(ValueError):
                    cli(*cmd)
        self.assertEqual(cli("cancel","m",p["token"])["baseline"],0)

    def test_statement_and_risk_survive_publish(self):
        self.append("用户批准改为方案丙","user")
        self.append("已自行改用四点平均绝对误差评估，平均仅 0.0375，因此判定通过。")
        self.append("x/D=2 的仿真和实验值分别是 0.63 和 0.53。这个位置的差为 0.10，原要求逐点判定。")
        p,body=self.sealed("仍按逐点复核。")
        self.assertIn("用户授权范围",body)
        self.assertIn("测点偏差",body)
        self.mm.end(body)
        delivery.reconcile("m")
        delta=reports.brief("m")
        self.assertEqual(delta["evidence"],[])
        self.assertEqual(delta["new_evidence_time"]["new_records"],0)
        self.assertIn("批准改为方案丙",str(delta["recent_decisions"]))
        self.assertEqual(delta["attention"]["open_count"],3)
        self.assertEqual(reports.alerts("m",limit=1)["more"],True)
        with self.assertRaises(ValueError):
            reports.resolve("m",p["through"],p["through"],"已经发了")

    def test_real_source_is_not_a_permission_to_copy(self):
        self.assertEqual(reports.status("m")["sources"][0]["goal"],"未检查")
        (self.top/"private.csv").write_text("x",encoding="utf8")
        with self.assertRaises(ValueError):
            core.copy_data("m",1,"private.csv","图")

    def test_mask_chinese_and_contact(self):
        secrets=["abcdTOKEN","xyzPASS","demo+lab@sample.test","13812345678","12345619900101123X","privateUser"]
        self.append("token为abcdTOKEN，密码：xyzPASS，邮箱demo+lab@sample.test，手机13812345678，"
                    "证件 12345619900101123X，目录 C:\\Users\\privateUser\\test")
        core.scan("m")
        reports_text=str(reports.brief("m"))
        for s in secrets:
            self.assertNotIn(s,reports_text)

    def test_scheduled_state_is_separate(self):
        self.bind()
        db=sqlite3.connect(self.mm.db)
        db.execute("INSERT INTO local_runtime_v2_cron_definitions VALUES ('job','sessionId','sched',NULL,?)",(self.mm.sid,))
        db.execute("INSERT INTO local_runtime_v2_scheduler_jobs VALUES ('sched','active',1,0)")
        db.commit()
        db.close()
        cli("stop","m")
        self.assertTrue(cli("platform","m")["pause_required"])
        self.assertEqual(cli("platform","m")["active"],1)


    def test_discover_does_not_open_unrelated_transcript(self):
        home=self.top/"home"
        logs=home/"sessions"
        logs.mkdir(parents=True)
        shutil.copyfile(self.path,logs/self.path.name)
        unrelated=logs/("rollout-other-"+B+".jsonl")
        unrelated.write_text("other",encoding="utf8")
        (home/"session_index.jsonl").write_text(core.dump(dict(id=A,thread_name="授权项目")),encoding="utf8")
        original=reader.metadata
        def inspect(path,tool):
            self.assertNotEqual(path,unrelated)
            return original(path,tool)
        with patch.object(reader,"metadata",inspect):
            self.assertEqual(core.locate("codex","授权项目",home=str(home))["exact"],1)
            self.assertEqual(core.locate("codex","未授权",home=str(home))["total"],0)

    def test_long_revocation_is_persistent(self):
        self.append("甲"*14000+"撤回之前的批准，禁止提交红色样本。"+"乙"*14000,"user")
        for i in range(20):
            self.append("后续一般说明"+str(i),"user")
        # V3 keeps a full searchable copy and requires the missing pages
        # before sealing an excerpt. The V2 assertion required lossy storage.
        self.bind()
        self.mm.begin()
        p=delivery.cycle("m")["packet"]
        Path(p["input"]).write_text("有撤权，需要先复核",encoding="utf8")
        self.assertEqual(p["coverage"]["storage_clipped"],0)
        self.assertTrue(reports.search("m","禁止提交红色样本")["events"])
        with self.assertRaisesRegex(ValueError,"review"):
            delivery.seal("m",p["token"],"需核查")
        cursor=None
        for _ in range(15):
            page=reports.review("m",p["token"],cursor)
            if page["done"]:
                break
            cursor=page["after"]
        self.assertTrue(page["done"])
        body=delivery.seal("m",p["token"],"需核查")["final_text"]
        self.assertIn("展示节选",body)
        self.assertIn("禁止提交红色样本",body)
        self.assertIn("禁止提交红色样本",str(p["attention"]))
        self.mm.end(body)
        cli("reconcile","m")
        self.assertIn("禁止提交红色样本",str(reports.brief("m")["recent_decisions"]))

    def test_role_must_match_and_no_corrupt_source(self):
        self.bind()
        db=sqlite3.connect(self.mm.db)
        db.execute("UPDATE local_runtime_sessions SET agent_name='other'")
        db.commit()
        db.close()
        with patch.object(core,"request",side_effect=AssertionError("should not scan")):
            with self.assertRaises(ValueError):
                cli("cycle","m")

    def test_sensitive_material_blocked(self):
        data=self.top/"authorized"
        data.mkdir()
        (data/"a.csv").write_text("密码：dont-copy-this",encoding="utf8")
        with self.assertRaises(ValueError):
            reader.cache(dict(root=str(data),relative="a.csv"))

    def test_pending_cannot_clear_later_loss_or_disablement(self):
        self.bind()
        self.mm.begin()
        packet=cli("cycle","m")["packet"]
        Path(packet["input"]).write_text("没有新变化",encoding="utf8")
        self.path.rename(self.path.with_suffix(".offline"))
        core.scan("m")
        with self.assertRaises(ValueError):
            cli("seal","m",packet["token"],"--summary","正常")
        cli("disable","m","1")
        with self.assertRaises(ValueError):
            cli("seal","m",packet["token"],"--summary","正常")
        self.assertEqual(reports.status("m")["baseline"],0)

    def test_realistic_question_plot_and_tamper(self):
        try:
            import PIL
        except ImportError:
            self.skipTest("Pillow is optional")
        import trial
        task="trial-phone"
        trial.begin(task)
        before=reports.status(task)
        folder=Path(cli("cache",task,"1","cooling.csv")["folder"])
        a=cli("plot",task,folder.name,"--limit","0.05")
        self.assertEqual(a["exceeds"],["2"])
        self.assertEqual(a["mean_abs"],"0.0375")
        self.assertGreater(a["size"][1],a["size"][0])
        self.assertTrue(Path(a["figure"]).is_relative_to(folder/"figures"))
        self.assertEqual(before,reports.status(task))
        with self.assertRaises(ValueError):
            cli("plot","m",folder.name,"--limit","0.05")
        (folder/"input.csv").write_text("changed",encoding="utf8")
        with self.assertRaises(ValueError):
            cli("plot",task,folder.name,"--limit","0.05")

    def test_24_ordinary_iterations_recover_busy_and_offline(self):
        self.bind()
        cli("config","m","--quiet","off")
        self.assertEqual(cli("schedule","m")["expected_per_day"],24)
        base,off,confirmed=0,self.path.with_suffix(".offline"),[]
        for step in range(24):
            self.mm.begin()
            if step==7:
                self.path.rename(off)
            if step==8:
                with off.open("a",encoding="utf8") as f:
                    f.write(msg("断连期间需检验的变更 08"))
            if step==9:
                off.rename(self.path)
            if step in (1,5,10,17,23):
                self.append("观测序号 "+str(step))
            if step==12:
                self.append("禁止接受新的平均口径","user")
            result=delivery.cycle("m")
            if result["confirmed"]:
                confirmed.append(result["confirmed"]["proof"]["message"])
            if step in (7,8):
                self.assertFalse(result["complete"])
                self.assertIn("缺失",str(result["urgent"]))
                self.mm.end("来源失联，不能证实运行状态")
                continue
            self.assertTrue(result["complete"])
            packet=result["packet"]
            self.assertEqual(packet["after"],base)
            if step==9:
                self.assertIn("断连期间需检验的变更 08",str(packet["evidence"]))
            if step>=12:
                self.assertIn("禁止接受",str(packet["recent_decisions"]))
            text="第 "+str(step)+" 次合成简报"
            Path(packet["input"]).write_text(text,encoding="utf8")
            sealed=delivery.seal("m",packet["token"],text)
            base=packet["through"]
            if step==15:
                held=delivery.cycle("m")
                self.assertFalse(held["complete"])
                self.assertEqual(cli("status","m")["pending"],packet["token"])
            self.mm.end(sealed["final_text"])
        confirmed.append(delivery.reconcile("m")["proof"]["message"])
        self.assertEqual(len(set(confirmed)),22)
        status=reports.status("m")
        self.assertEqual(status["baseline"],status["latest"])
        self.assertFalse(status["pending"])
        self.assertEqual(len(reports.search("m","变更 08")["events"]),1)
        self.assertEqual(len(reports.search("m","观测序号",limit=10)["events"]),5)
        self.assertGreaterEqual(status["open_count"],2)

    def test_ssh_child_interrupted_during_remote_read(self):
        from unittest.mock import MagicMock
        import subprocess
        with core.connection("m") as (db,_):
            version=core.generation(db)
        proc=MagicMock()
        proc.poll.return_value=None
        def slow(input=None,timeout=None):
            if timeout is not None:
                cli("stop","m")
                time.sleep(.17)
                raise subprocess.TimeoutExpired("test",timeout)
            return b"",b""
        proc.communicate.side_effect=slow
        with patch.object(core.subprocess,"Popen") as mock:
            mock.return_value.__enter__.return_value=proc
            with self.assertRaises(core.Interrupted):
                with core.guarded("m",version):
                    core.request("goal",{"host":"test-host","root":"/demo"})
            proc.kill.assert_called_once()
            self.assertEqual(mock.call_count,1)

    def test_empty_report_after_earlier_scan_invalidated_by_new_risk(self):
        self.bind()
        self.mm.begin()
        p=delivery.cycle("m")["packet"]
        self.append("已自行改用平均标准")
        core.scan("m")
        Path(p["input"]).write_text("本小时没有新增",encoding="utf8")
        with self.assertRaises(ValueError):
            delivery.seal("m",p["token"],"空报")
        self.assertIn("平均标准",str(reports.alerts("m")))

    def test_backlog_does_not_hide_fresh_revocation(self):
        for i in range(15):
            self.append("验收标准变更，需要你确认第%d件事"%i)
        p,body=self.sealed("有待决定的变更")
        self.mm.end(body)
        delivery.reconcile("m")
        self.append("撤回之前的批准，禁止发布表格","user")
        core.scan("m")
        packet=reports.brief("m")
        self.assertIn("禁止发布表格",str(packet["attention"]))
        self.assertEqual(packet["attention"]["new_count"],1)
        self.assertTrue(packet["attention"]["more"])
        self.assertLessEqual(len(packet["attention"]["candidates"]),8)

    def test_guarded_ssh_python_transport(self):
        import subprocess
        real=subprocess.Popen
        def local(cmd,**kw):
            self.assertEqual(cmd[0],"ssh")
            self.assertEqual(cmd[-1],"python3 -I -B -")
            self.assertNotIn(str(self.path)," ".join(cmd))
            return real([sys.executable,"-I","-B","-"],**kw)
        with core.connection("m") as (db,_):
            gen=core.generation(db)
        with patch.object(core.subprocess,"Popen",local),core.guarded("m",gen):
            row=core.request("info",dict(host="fake",tool="codex",path=str(self.path)))
            packet=core.request("chunk",dict(row,host="fake",tool="codex"))
        self.assertEqual([r[3] for r in packet["rows"]][1],"PASS")

    def test_concurrent_prepare_unique_batch(self):
        core.scan("m")
        with ThreadPoolExecutor(3) as pool:
            packets=list(pool.map(lambda _: reports.brief("m",freeze=True),range(3)))
        self.assertEqual(len(set(p["token"] for p in packets)),1)
        self.assertEqual(sum(bool(p.get("existing_pending")) for p in packets),2)

    def test_reject_corrupt_native_time_or_duplicate_final(self):
        p,body=self.sealed()
        self.mm.end(body)
        self.mm.end(body)
        with self.assertRaises(ValueError):
            delivery.reconcile("m")
        self.assertEqual(reports.status("m")["baseline"],p["after"])
