"""Isolated replica of only the MiniMax metadata and visible-message fields used in V2."""
import json
import sqlite3
import time
import uuid
from unittest.mock import patch
import core
import minimax
import delivery


class Replica:
    def __init__(self, testcase):
        self.workspace=core.ROOT
        self.root=self.workspace.parent/"MiniMax模拟"
        self.sid="mvs_"+uuid.uuid4().hex
        self.rel="2026/12/30/pre-session_"+uuid.uuid4().hex
        self.folder=self.root/"sessions"/self.rel
        self.folder.mkdir(parents=True)
        self.log=self.folder/"messages.jsonl"
        self.log.touch()
        self.manifest=self.folder/"manifest.json"
        self.manifest.write_text(json.dumps(dict(sessionId=self.sid,schemaVersion=1,
                                 layout="v2-final-dated-session")),encoding="utf8")
        data=self.root/"sqlite"
        data.mkdir()
        self.db=data/"runtime-state.sqlite"
        db=sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE local_runtime_sessions (session_id,workspace_dir,project_workspace_dir,
                history_relative_dir,archived,agent_name);
            CREATE TABLE local_runtime_v2_cron_definitions(cron_id, session_target_mode, scheduler_id,
                deleted_at_ms, target_session_id);
            CREATE TABLE local_runtime_v2_scheduler_jobs(scheduler_id,state,next_run_at_ms,run_count);
        """)
        db.execute("INSERT INTO local_runtime_sessions VALUES (?,?,?,?,0,'research-monitor-v2')",
                   (self.sid,str(self.workspace),str(self.workspace),self.rel))
        db.commit()
        db.close()
        m=patch.object(minimax,"DATA",self.root)
        m.start()
        testcase.addCleanup(m.stop)

    def post(self,role,body,finish=None,mid=None,stamp=None,turn=None):
        data=dict(message_id=mid or "msg-"+uuid.uuid4().hex,turn_id=turn or self.turn,
                  message=dict(role=role,timestamp=stamp if stamp is not None else time.time_ns()//1000000,
                               content=[dict(type="text",text=body)],stopReason=finish))
        with self.log.open("a",encoding="utf8") as f:
            f.write(core.dump(data)+"\n")
        return data["message_id"]

    def begin(self):
        self.turn="turn_"+uuid.uuid4().hex
        self.post("user","合成验收")
        self.post("assistant","仅供工具调用的中间答复","toolUse")

    def end(self,body,**kw):
        return self.post("assistant",body,"stop",**kw)

    def deliver(self,task,batch,summary):
        self.begin()
        text=delivery.seal(task,batch["token"],summary)["final_text"]
        self.end(text)
        return delivery.reconcile(task,batch["token"])
