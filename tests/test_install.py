import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import install
import setup_labwitness as setup


class Bootstrap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base/"测试 checkout"
        for path in ("monitor.py","onboard.py","agent/agent.md","agent/research-monitor-v3/agent.md",
                     ".minimax/skills/research-monitor/SKILL.md",
                     ".minimax/skills/research-monitor/references/onboard.md"):
            target=self.root/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes((setup.ROOT/path).read_bytes())
        self.sid="mvs_"+"synthetic"+"1"*12
        self.a=self.client("primary",self.sid)
        self.b=self.client("previous","unrelated")

    def client(self,name,sid):
        data=self.base/name/"v2"
        (data/"sessions").mkdir(parents=True)
        (data/"sqlite").mkdir()
        db=sqlite3.connect(data/"sqlite"/"runtime-state.sqlite")
        try:
            for k,v in setup.SCHEMA.items():
                db.execute("CREATE TABLE "+k+"("+",".join(v.split())+")")
            db.execute("INSERT INTO local_runtime_sessions(session_id,archived) VALUES (?,0)",(sid,))
            db.commit()
        finally:
            db.close()
        return data

    def test_select_and_verify_same_session(self):
        for order in ([self.a,self.b],[self.b,self.a]):
            self.assertEqual(install.select(self.root,None,self.sid,order),self.a)
        for other in (None,"mvs_wrongcontext"):
            with self.assertRaises(ValueError):
                install.select(self.root,None,other,[self.a,self.b])
        with self.assertRaises(ValueError):
            install.select(self.root,self.b,self.sid)
        self.assertFalse((self.root/".local").exists())

    def test_safe_repeat_and_native_profile(self):
        first=install.prepare(self.root,self.a)
        self.assertEqual(first["role"],"needs_native_check")
        self.assertNotIn(self.sid,(self.root/".local/config.json").read_text("utf8"))
        self.assertEqual(install.prepare(self.root,self.a,True),first)
        self.assertEqual(install.prepare(self.root,self.a),first)
        profile=self.a.parent/"agents"/setup.ROLE/"agent.md"
        self.assertFalse(profile.exists())
        profile.parent.mkdir(parents=True)
        profile.write_bytes((self.root/first["profile"]).read_bytes())
        self.assertEqual(install.prepare(self.root,self.a,True)["role"],"matching_file")
        profile.write_text("unrelated",encoding="utf8")
        with self.assertRaises(ValueError):
            install.prepare(self.root,self.a)
        self.assertEqual(profile.read_text("utf8"),"unrelated")

    def test_ambiguous_duplicate(self):
        duplicate=self.client("backup",self.sid)
        with self.assertRaises(ValueError):
            install.select(self.root,None,self.sid,[self.a,duplicate])

    def test_check_does_not_bootstrap(self):
        with self.assertRaises(ValueError):
            install.prepare(self.root,self.a,True)
        self.assertFalse((self.root/".local").exists())
