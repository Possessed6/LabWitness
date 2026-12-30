"""Offline V3 test environment. Each case has an independent project and client."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import monitor
import core
import delivery
import reports
import minimax
from native_fixture import Replica

A="00000000-2026-4000-8000-000000000131"
B="00000000-2026-4000-8000-000000000132"


def cli(*args):
    return monitor.run(vars(monitor.parser().parse_args(list(map(str,args)))))


def line(typ,**kwargs):
    return core.dump(dict(type=typ,**kwargs))+"\n"


def msg(text,kind="assistant",stamp="2026-12-30T10:00:00+08:00"):
    if kind=="result":
        payload=dict(type="function_call_output",output=text)
    else:
        content=text if isinstance(text,list) else [dict(type="text",text=text)]
        payload=dict(type="message",role=kind,content=content)
    return line("response_item",timestamp=stamp,payload=payload)


def as_v3(mm):
    con=sqlite3.connect(mm.db)
    try:
        con.execute("UPDATE local_runtime_sessions SET agent_name='research-monitor-v3'")
        con.commit()
    finally:
        con.close()


def review_all(task,packet):
    cursor=None
    pages=[]
    if not packet["coverage"]["review_required"]:
        return pages
    for n in range(4096):
        page=reports.review(task,packet["token"],cursor)
        if page["done"]:
            return pages
        pages.append(page)
        cursor=page["after"]
    raise RuntimeError("补读未收敛")


class Lab(unittest.TestCase):
    task="v3-lab"

    def setUp(self):
        home=tempfile.TemporaryDirectory(prefix="v3-isolated-")
        self.addCleanup(home.cleanup)
        self.base=Path(home.name).resolve()
        self.src=self.base/"research"
        self.src.mkdir()
        root=patch.object(core,"ROOT",self.base/"work")
        root.start()
        self.addCleanup(root.stop)
        no_ssh=patch.object(core,"remote_read",side_effect=AssertionError("禁止真实 SSH"))
        no_ssh.start()
        self.addCleanup(no_ssh.stop)
        self.mm=Replica(self)
        as_v3(self.mm)
        self.goal=self.src/"GOAL.md"
        self.goal.write_text("逐个测点判断，绝对差上限为 0.05。",encoding="utf8")
        self.log=self.src/("rollout-v3-"+A+".jsonl")
        self.log.write_bytes((line("session_meta",payload=dict(id=A,cwd=str(self.src),originator="Codex Desktop"))+
                              msg("完成采样。")).encode("utf8"))
        core.create(self.task,"p","sub","校准评测","按初始目标评估")
        core.attach(self.task,"codex","本机合成执行",path=str(self.log),root=str(self.src))
        self.call("config","--session-id",self.mm.sid)
        self.folder=core.task_dir(self.task)

    def second(self):
        self.claude=self.src/(B+".jsonl")
        self.claude.write_bytes(line("user",sessionId=B,cwd=str(self.src),entrypoint="claude-vscode",
                                    message=dict(content="独立核实。")).encode("utf8"))
        core.attach(self.task,"claude","插件合成复核",path=str(self.claude))

    def call(self,cmd,*args):
        return cli(cmd,self.task,*args)

    def raw(self,text):
        with self.log.open("ab") as f:
            f.write(text.encode("utf8") if isinstance(text,str) else text)

    def append(self,text,kind="assistant",stamp="2026-12-30T10:00:00+08:00"):
        self.raw(msg(text,kind,stamp))

    def draft(self,packet,text):
        Path(packet["input"]).write_bytes(text.encode("utf8"))

    def begin(self,text="本轮核对量测记录，仍需要复算。",scheduled=False):
        self.mm.begin()
        packet=delivery.cycle(self.task,scheduled=scheduled)["packet"]
        self.draft(packet,text)
        return packet

    def publish(self,text="本轮复核采样记录。"):
        p=self.begin(text)
        review_all(self.task,p)
        t=delivery.seal(self.task,p["token"])["final_text"]
        self.mm.end(t)
        proof=delivery.reconcile(self.task)
        self.assertEqual(proof["through"],p["through"])
        return p,t

    def query(self,sql,*args):
        with core.connection(self.task) as (db,_):
            return [dict(r) for r in db.execute(sql,args)]

    def answer(self,text):
        self.mm.turn="turn_"+uuid.uuid4().hex
        return self.mm.post("user",text)
