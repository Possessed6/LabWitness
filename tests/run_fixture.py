"""Inert metadata for the miniature local runtime. There is no scheduler.
Never provide any path or database from an application to these fixtures."""
from contextlib import closing
import json
import sqlite3
import tempfile
import uuid
from pathlib import Path
from native_fixture import Replica


class FakeRuns:
    def __init__(self, mm):
        if (not isinstance(mm,Replica) or mm.root.name!="MiniMax模拟" or
                mm.db.resolve()!=mm.db.absolute() or mm.db.parent.parent!=mm.root
                or not mm.db.is_relative_to(Path(tempfile.gettempdir()).resolve())
                or not mm.root.parent.name.startswith(("v3-isolated-","v3-week-"))):
            raise AssertionError("数据只允许写入合成临时库")
        self.mm=mm
        self.key="synthetic-"+uuid.uuid4().hex
        with closing(sqlite3.connect(mm.db)) as db:
            if "agent_name" not in [r[1] for r in db.execute("PRAGMA table_info(local_runtime_v2_cron_definitions)")]:
                db.execute("ALTER TABLE local_runtime_v2_cron_definitions ADD COLUMN agent_name")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS local_runtime_v2_cron_runs(
                    run_id,cron_id,trigger_source,scheduler_trigger_id,manual_request_id,scheduled_for_ms,
                    status,failed_at_ms,created_at_ms,delivered_at_ms,session_id);
                CREATE TABLE IF NOT EXISTS local_runtime_turn_ingress(
                    turn_id,accepted_at_ms,completed_at_ms,source,status,session_id,client_request_id);
            """)
            db.execute("INSERT INTO local_runtime_v2_cron_definitions VALUES(?, 'sessionId', ?, NULL, ?, ?)",
                       (self.key,"none",mm.sid,"research-monitor-v3"))
            db.commit()

    def done(self,origin="scheduled",scheduled=None,completed=True):
        rows=[json.loads(line) for line in self.mm.log.read_bytes().splitlines()]
        selected=[r for r in rows if r["turn_id"]==self.mm.turn]
        if len(selected)<2 or selected[0]["message"]["role"]!="user":
            raise AssertionError("没有合成的请求和响应")
        a=selected[0]["message"]["timestamp"]
        b=selected[-1]["message"]["timestamp"]
        if scheduled is None:
            scheduled=a-20
        run="fixture-"+uuid.uuid4().hex
        manual=origin=="manual"
        with closing(sqlite3.connect(self.mm.db)) as db:
            db.execute("INSERT INTO local_runtime_v2_cron_runs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (run,self.key,origin,None if manual else "trigger-"+run,run if manual else None,
                        None if manual else scheduled,"delivered",None,a-10,a+1,self.mm.sid))
            db.execute("INSERT INTO local_runtime_turn_ingress VALUES (?,?,?,?,?,?,?)",
                       (self.mm.turn,a,b+5,"turn","completed" if completed else "interrupted",self.mm.sid,"steer:cron:"+self.key+"\x00"+run))
            db.commit()
        return run

    def alter(self,query,params=()):
        with closing(sqlite3.connect(self.mm.db)) as db:
            db.execute(query,params)
            db.commit()
