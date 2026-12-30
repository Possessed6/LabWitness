import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

import onboard as ob
import core
import reader
import workflow


class Onboarding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base/"transcripts"
        self.home.mkdir()
        self.enterContext(patch.object(core, "ROOT", self.base/"work"))
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home)))

    def source(self, title="目标", tool="codex"):
        sid = str(uuid.uuid4())
        if tool == "codex":
            path = self.home/"sessions"/("rollout-"+sid+".jsonl")
            with (self.home/"session_index.jsonl").open("a",encoding="utf8") as f:
                print(json.dumps(dict(id=sid,thread_name=title)), file=f)
            record = dict(type="session_meta",payload=dict(id=sid,cwd=str(self.home),originator="vscode"))
        else:
            path = self.home/"projects"/"proj"/(sid+".jsonl")
            path.parent.mkdir(parents=True,exist_ok=True)
            record = dict(type="custom-title",sessionId=sid,customTitle=title,cwd=str(self.home))
            (path.parent/"sessions-index.json").write_text(json.dumps(dict(entries=[record])),encoding="utf8")
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(record)+"\n",encoding="utf8")
        return path

    def test_codex_title(self):
        p = self.source()
        self.source("目标计划")
        with patch.object(reader,"metadata",wraps=reader.metadata) as spy:
            result = ob.start("codex","目标")
            self.assertEqual({c.args[0] for c in spy.call_args_list},{p})
        self.assertEqual(result["minutes"],60)
        self.assertEqual(workflow.schedule(result["task"])["expected_per_day"],16)
        with core.connection(result["task"]) as (db,_):
            self.assertEqual(core.src_cfg(db,1)[1]["root"],"")

    def test_ordinary_claude(self):
        self.source("中文 title","claude")
        r = ob.start("claude","中文 title",minutes=120)
        self.assertEqual(workflow.schedule(r["task"])["expected_per_day"],8)

    def test_duplicate_and_stop(self):
        p = self.source()
        r = ob.start("codex","目标")
        self.assertEqual(ob.start("codex",p.stem[-36:])["action"],"existing")
        with core.connection(r["task"],True) as (db,_):
            core.put(db,"enabled",0)
        self.assertFalse(ob.start("codex","目标")["enabled"])
        self.assertEqual(list(core.other_tasks("")),[r["task"]])

    def test_two_titles(self):
        self.source()
        self.source()
        with self.assertRaisesRegex(ValueError,"匹配 2"):
            ob.start("codex","目标")
        self.assertEqual(list(core.other_tasks("")),[])

    def test_no_fuzzy(self):
        self.source()
        with patch.object(reader,"metadata",side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError,"匹配 0"):
                ob.start("codex","目")

    def test_unexpected_id(self):
        p = self.source()
        original = core.request
        def switched(action, cfg, **kw):
            row = original(action,cfg,**kw)
            if action == "info":
                row["sid"] = "switched"
            return row
        with patch.object(core,"request",switched), self.assertRaisesRegex(ValueError,"不一致"):
            ob.start("codex","目标")
        with core.connection(next(core.other_tasks(""))) as (db,_):
            self.assertEqual(core.get(db,"enabled"),"0")
            self.assertFalse(db.execute("SELECT * FROM sources").fetchall())

    def test_wrong_handshake(self):
        p = self.source()
        r = ob.start("codex","目标")
        with patch.object(ob,"idle",return_value=p), patch.object(ob.minimax,"audit",return_value={"jobs":[]}), \
             patch.object(ob.minimax,"_records",return_value=[dict(role="user",turn=1),dict(role="assistant",turn=1,text="READY")]), \
             self.assertRaisesRegex(ValueError,"握手"):
            ob.bind(r["task"],"wrong")

    def test_wrong_job(self):
        plan=dict(name="绑定",agent_name=ob.ROLE,target_session_id="dedicated",session_target_mode="sessionId",
                  prompt="限定内容",cron="0 * * * *",timezone="Asia/Shanghai")
        job=dict(plan,state="active",next_run_at_ms=time.time()*1000+60000,
                 schedule_json=json.dumps(dict(kind="cron",expression=plan["cron"],timezone=plan["timezone"])))
        self.assertTrue(ob.matches(job,plan))
        for key in ("agent_name","target_session_id","session_target_mode","name","state","prompt","schedule_json","next_run_at_ms"):
            self.assertFalse(ob.matches(dict(job,**{key:None}),plan),key)
