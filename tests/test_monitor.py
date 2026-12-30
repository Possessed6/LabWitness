"""Offline tests. No production tasks, network calls or user session contents."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import monitor
import core
import reports
import reader
from native_fixture import Replica

A="12345678-1111-2222-3333-123456789012"
B="12345678-1111-2222-3333-123456789013"


def obj(kind,**fields):
    return json.dumps(dict(type=kind,**fields),ensure_ascii=False)+"\n"


def msg(text,role="assistant"):
    return obj("response_item",payload=dict(type="message",role=role,content=[dict(type="text",text=text)]))


def cli(*words):
    return monitor.run(vars(monitor.parser().parse_args(list(words))))


class Local(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        setting=patch.object(core,"ROOT",self.base/"工作区")
        setting.start()
        self.addCleanup(setting.stop)
        self.source=self.base/"研究 项目"
        self.source.mkdir()
        self.goal=self.source/"GOAL.md"
        self.goal.write_text("比较冷却效率\n禁止改变模型",encoding="utf8")
        self.home=self.base/".codex"
        self.log=self.home/"sessions"/"2026"/("rollout-a-"+A+".jsonl")
        self.log.parent.mkdir(parents=True)
        self.head=obj("session_meta",payload=dict(id=A,cwd=str(self.source),originator="Codex Desktop"))
        self.log.write_text(self.head+msg("比较冷却效率","user")+msg("正在复核"),encoding="utf8")
        self.index=self.home/"session_index.jsonl"
        self.index.write_text(obj("title",id=A,thread_name="试验甲"),encoding="utf8")
        self.cl=self.base/".claude"
        self.clog=self.cl/"projects"/"xx"/(B+".jsonl")
        self.clog.parent.mkdir(parents=True)
        self.clog.write_text(obj("ai-title",aiTitle="测试丙")+obj("custom-title",customTitle="试验乙")+
            obj("user",message={"content":"检验数据"},entrypoint="claude-vscode",sessionId=B,cwd=str(self.source))+
            obj("assistant",message={"content":[dict(type="thinking",thinking="HIDDEN"),dict(type="text",text="未通过"),
             dict(type="tool_use",name="Read",input={"test":"HIDDEN"})]})+
            obj("user",message={"content":[dict(type="tool_result",content="阈值不足",is_error=True)]}),encoding="utf8")
        (self.clog.parent/"sessions-index.json").write_text(json.dumps(
            {"entries":[{"sessionId":B,"customTitle":"试验乙"}]}),encoding="utf8")
        self.init("lab")
        self.attach("lab")
        self.mm=Replica(self)

    def init(self,task):
        cli("init",task,"--project","P","--topic","壁面","--title","壁面复核")

    def attach(self,task):
        cli("attach",task,"--tool","codex","--name","试验甲","--home",str(self.home),
            "--root",str(self.source),*(["--share-source"] if task=="two" else []))

    def append(self,text):
        with self.log.open("a",encoding="utf8") as f:
            f.write(text)

    def test_first_scan(self):
        self.assertTrue(core.scan("lab",0)["complete"])
        pkt=reports.brief("lab")
        self.assertEqual(pkt["counts"]["user"],1)
        self.assertEqual(pkt["counts"]["goal"],1)
        self.assertIn("禁止改变模型",str(pkt))
        self.assertEqual(core.scan("lab")["sources"][0]["events"],0)

    def test_claude_and_codex(self):
        cli("attach","lab","--tool","claude","--home",str(self.cl),"--name","试验乙")
        core.scan("lab")
        pkt=reports.brief("lab")
        self.assertEqual(len(pkt["sources"]),2)
        self.assertIn("claude-vscode",str(pkt))
        self.assertNotIn("HIDDEN",str(pkt))
        self.assertIn("阈值不足",str(pkt))
        cli("disable","lab","2")
        self.assertEqual(len(core.scan("lab")["sources"]),1)

    def test_ssh_without_network(self):
        # Run exactly the bytes normally sent over stdin on a second Python interpreter.
        real_run=subprocess.run
        def remote(argv,**kw):
            self.assertIn("BatchMode=yes",argv)
            self.assertIn("ClearAllForwardings=yes",argv)
            self.assertEqual(argv[-1],"python3 -I -B -")
            self.assertNotIn(str(self.clog)," ".join(argv))
            return real_run([sys.executable,"-I","-B","-"],**kw)
        with patch.object(core.subprocess,"run",side_effect=remote):
            for tool,home,name in [("claude",self.cl,"试验乙"),("codex",self.home,"试验甲")]:
                d=core.locate(tool,name,"host-test",str(home))
                self.assertEqual(d["exact"],1)
                chunk=core.request("chunk",dict(host="host-test",tool=tool,path=d["matches"][0]["path"]))
                self.assertGreater(len(chunk["rows"]),1)
                self.assertNotIn("HIDDEN",str(chunk))

    def test_ambiguous_and_fork(self):
        other=self.log.with_name("rollout-b-"+B+".jsonl")
        other.write_text(self.head+msg("试验甲","user"),encoding="utf8")
        self.assertEqual(core.locate("codex","试验甲",home=str(self.home))["exact"],1)
        with self.index.open("a",encoding="utf8") as f:
            f.write(obj("entry",id=B,thread_name="试验甲"))
        self.assertEqual(core.locate("codex","试验甲",home=str(self.home))["exact"],2)
        self.init("two")
        with self.assertRaises(ValueError):
            self.attach("two")

    def test_claude_related(self):
        nested=self.clog.parent/B/"subagents"
        nested.mkdir(parents=True)
        sub=nested/"agent-c123.jsonl"
        sub.write_text(obj("user",sessionId=B,isSidechain=True,agentId="c123",message=dict(content="单独审阅")),encoding="utf8")
        cli("attach","lab","--tool","claude","--home",str(self.cl),"--name","试验乙")
        hits=cli("related","lab","2")
        self.assertEqual(hits["total"],1)
        self.assertEqual(hits["matches"][0]["parent"],B)
        self.assertNotEqual(hits["matches"][0]["sid"],B)
        cli("attach","lab","--tool","claude","--path",str(sub))
        self.assertEqual(len(reports.status("lab")["sources"]),3)

    def test_pause_resume(self):
        cli("stop","lab")
        with patch.object(core,"request",side_effect=AssertionError()):
            self.assertTrue(core.scan("lab")["stopped"])
            with self.assertRaises(ValueError):
                core.copy_data("lab",1,"GOAL.md","q")
        cli("resume","lab")
        self.assertTrue(core.scan("lab")["complete"])

    def test_separate_templates(self):
        self.init("two")
        self.attach("two")
        cli("config","two","--style","只看热流","--interval","120")
        for task in ("lab","two"):
            core.scan(task)
        self.assertNotIn("只看热流",reports.brief("lab")["style"])
        self.assertEqual(reports.brief("two")["style"],"只看热流")
        self.assertEqual(reports.status("lab")["schedule_minutes"],60)
        self.assertEqual(reports.status("two")["schedule_minutes"],120)

    def test_deferred_receipt(self):
        cli("config","lab","--session-id",self.mm.sid)
        core.scan("lab")
        pkt=cli("prepare","lab")
        Path(pkt["input"]).write_text("第一轮已报告",encoding="utf8")
        self.mm.begin()
        body=cli("seal","lab",pkt["token"],"--summary","上次正在复核")["final_text"]
        self.mm.end(body)
        self.append(msg("追加一轮独立检查"))
        core.scan("lab")
        cli("brief","lab")
        self.assertEqual(cli("prepare","lab")["token"],pkt["token"])
        self.assertEqual(cli("status","lab")["baseline"],0)
        with self.assertRaises(ValueError):
            reports.ack("lab","bad","摘要",True)
        with self.assertRaises(ValueError):
            reports.ack("lab",pkt["token"],"摘要",True)
        with self.assertRaises(ValueError):
            cli("ack","lab",pkt["token"],"--summary","上次正在复核","--posted")
        cli("reconcile","lab",pkt["token"])
        self.assertEqual(reports.status("lab")["baseline"],pkt["through"])
        next_pkt=reports.brief("lab")
        self.assertEqual(next_pkt["counts"],dict(assistant=1))
        self.assertIn("追加一轮",str(next_pkt))
        # V3: the next packet must quote what was actually delivered, not
        # the free-form note used by the old acceptance test.
        self.assertEqual(next_pkt["previous"],body)
        self.assertNotIn("上次正在复核",str(next_pkt))
        with self.assertRaises(ValueError):
            reports.ack("lab",pkt["token"],"摘要",True)

    def test_cancel(self):
        core.scan("lab")
        old=cli("prepare","lab")
        cli("cancel","lab",old["token"])
        new=cli("prepare","lab")
        self.assertEqual(old["through"],new["through"])
        self.assertNotEqual(old["token"],new["token"])

    def test_bad_lines_and_partial(self):
        self.append("corrupt\n"+msg("等完整行")[:-1])
        self.assertFalse(core.scan("lab")["complete"])
        self.assertNotIn("等完整行",str(reports.brief("lab")))
        self.append("\n")
        # A repaired tail cannot silently erase the earlier corrupt line.
        self.assertFalse(core.scan("lab")["complete"])
        self.assertIn("等完整行",str(reports.brief("lab")))
        self.assertTrue(reports.status("lab")["sources"][0]["last_gap"])

    def test_replacement(self):
        core.scan("lab")
        hi=reports.status("lab")["latest"]
        self.log.write_text(msg("已替换"*500),encoding="utf8")
        self.assertFalse(core.scan("lab")["complete"])
        self.assertNotIn("已替换已替换",str(reports.brief("lab")))
        self.assertGreater(reports.status("lab")["latest"],hi)

    def test_missing(self):
        core.scan("lab")
        self.log.rename(self.log.with_suffix(".off"))
        self.assertFalse(core.scan("lab")["complete"])
        self.assertTrue(reports.status("lab")["sources"][0]["issue"])

    def test_no_change(self):
        cli("config","lab","--session-id",self.mm.sid)
        core.scan("lab")
        p=cli("prepare","lab")
        Path(p["input"]).write_text("初次接手",encoding="utf8")
        self.mm.deliver("lab",p,"上次已接手")
        core.scan("lab")
        p=cli("prepare","lab")
        self.assertEqual(p["counts"],{})
        self.assertEqual(p["after"],p["through"])

    def test_growth_and_history_budget(self):
        self.append("".join(msg("第%d项%s"%(i,"字"*500)) for i in range(250)))
        self.append(msg("需要你确认"))
        core.scan("lab",0)
        self.assertEqual(len(reports.page("lab",kind="assistant",limit=40)["events"]),40)
        self.assertGreater(reports.brief("lab")["omitted"],200)
        self.assertTrue(reports.alerts("lab")["candidates"])
        self.assertTrue(reports.search("lab","第29项")["events"])
        before=reports.brief("lab")
        with core.connection("lab",True) as (db,_):
            db.executemany("INSERT INTO archive(category,topic,body) VALUES(?,?,?)",
                            (("决定","无关","不应该自动出现") for _ in range(10000)))
        after=reports.brief("lab")
        self.assertNotIn("不应该自动出现",str(after))
        self.assertEqual(before["evidence"],after["evidence"])
        self.assertEqual(len(reports.search("lab","无关")["memory"]),3)

    def test_archive_correction(self):
        core.scan("lab")
        k=reports.record("lab","决定","网格","加密","2",None)
        reports.record("lab","更正","网格","先复核","3",k["saved"])
        self.assertEqual(reports.search("lab","网格")["memory"][1]["replaced_by"],2)
        with self.assertRaises(ValueError):
            reports.record("lab","目标","试验","坏证据","999",None)

    def test_only_authorized_material(self):
        raw="x,y\n1,2\n"
        p=self.source/"data.csv"
        p.write_bytes(raw.encode())
        first=core.copy_data("lab",1,"data.csv","图")
        second=core.copy_data("lab",1,"data.csv","图")
        self.assertNotEqual(first["folder"],second["folder"])
        self.assertEqual((Path(first["folder"])/"input.csv").read_bytes(),raw.encode())
        for rel in ("../data.csv",".ssh/key.txt","credentials.txt","bad.exe",str(p.resolve())):
            with self.assertRaises(ValueError):
                core.copy_data("lab",1,rel,"图")
        self.assertEqual(p.read_bytes(),raw.encode())

    def test_timeline_and_schedule(self):
        cli("config","lab","--session-id",self.mm.sid)
        self.append(obj("event_msg",timestamp="2026-12-01T02:00:00Z",payload={"type":"task_started"}))
        core.scan("lab",0)
        a=cli("timeline","lab","--days","1")
        self.assertTrue(a["more"])
        b=cli("timeline","lab","--after",str(a["next_after"]))
        self.assertTrue(b["segments"])
        self.assertEqual(cli("schedule","lab")["expected_per_day"],16)
        cli("config","lab","--quiet","off","--interval","120")
        self.assertEqual(cli("schedule","lab")["expected_per_day"],12)
        self.assertFalse(cli("receipt","lab")["pending"])
        cli("prepare","lab")
        self.assertTrue(cli("receipt","lab")["pending"])

    def test_synthetic_two_round_trial(self):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import trial
        trial.begin("trial-lab")
        cli("config","trial-lab","--session-id",self.mm.sid)
        p=cli("prepare","trial-lab")
        Path(p["input"]).write_text("合成演练：首次接手",encoding="utf8")
        self.mm.deliver("trial-lab",p,"首次完成")
        trial.advance("trial-lab")
        core.scan("trial-lab")
        packet=reports.brief("trial-lab")
        self.assertEqual(packet["counts"]["assistant"],2)
        self.assertIn("0.0375",str(packet))
        cache=cli("cache","trial-lab","1","cooling.csv")
        self.assertTrue((Path(cache["folder"])/"figures").is_dir())
        self.assertEqual(cli("previous","trial-lab")["summary"],"首次完成")

    def test_sensitive(self):
        self.append(msg("private","developer")+msg("password=abcd-xyz\nAuthorization: Bearer testSecret"))
        self.append(obj("response_item",payload=dict(type="reasoning",summary="HIDDEN")))
        core.scan("lab")
        text=str(reports.brief("lab"))
        for value in ("private","abcd-xyz","testSecret","HIDDEN"):
            self.assertNotIn(value,text)
        with self.assertRaises(ValueError):
            core.locate("codex","a","-oanything")

    def test_goal_change(self):
        core.scan("lab")
        self.goal.write_text("新的研究目标",encoding="utf8")
        core.scan("lab")
        self.assertEqual(len(reports.page("lab",kind="goal")["events"]),2)
        self.goal.rename(self.source/"moved.md")
        core.scan("lab")
        self.assertIn("未找到",reports.status("lab")["sources"][0]["goal"])


if __name__=="__main__":
    unittest.main()
