"""Run via unittest discovery. All databases, logs and sessions are temporary replicas."""
from pathlib import Path
import brief_fixture
import sys
sys.path[:0]=[str(Path(__file__).resolve().parents[1])]
import onboard as ob
import core, delivery, json, sqlite3, time, unittest
from v3_fixture import Replica, as_v3, msg, review_all
import test_v34_onboard as fixture

class Chain(unittest.TestCase):
    setUp=fixture.Onboarding.setUp
    source=fixture.Onboarding.source

    def chain(self, mutate=False):
        src=self.source()
        with src.open("a",encoding="utf8") as f:
            f.write(msg("仍在整理数据。"))
        snapshot=src.read_bytes()
        r=ob.start("codex","目标")
        task=r["task"]
        mm=Replica(self)
        as_v3(mm)
        def update(script,params=()):
            conn=sqlite3.connect(mm.db)
            try:
                conn.execute(script,params)
                conn.commit()
            finally:
                conn.close()
        update("ALTER TABLE local_runtime_sessions ADD COLUMN status DEFAULT 'idle'")
        for col in ("name","agent_name","prompt"):
            update("ALTER TABLE local_runtime_v2_cron_definitions ADD COLUMN "+col)
        update("ALTER TABLE local_runtime_v2_scheduler_jobs ADD COLUMN schedule_json")
        mm.begin()
        mm.end(r["initial"].split()[-1])
        self.assertEqual(ob.bind(task,mm.sid)["action"],"send_once")
        with self.assertRaises(ValueError):
            ob.bind(task,mm.sid)
        with self.assertRaisesRegex(ValueError,"尚无首报"):
            ob.check(task)
        mm.begin()
        p=delivery.cycle(task)["packet"]
        review_all(task,p)
        Path(p["input"]).write_text(brief_fixture.example("当前仍在整理数据，没有依据判定合格。"),encoding="utf8")
        text=delivery.seal(task,p["token"])["final_text"]
        with self.assertRaises(ValueError):
            ob.check(task)
        mm.end(text+"已经合格。" if mutate else text)
        self.assertEqual(src.read_bytes(),snapshot)
        if mutate:
            with self.assertRaisesRegex(ValueError,"不符"):
                ob.check(task, True)
            self.assertEqual(ob.start("codex","目标")["action"],"inspect_first")
            decision=ob.check(task)
            self.assertEqual(decision["action"],"retry_first")
            self.assertEqual(ob.retry(task,decision["token"])["action"],"send_once")
            with self.assertRaises(ValueError):
                ob.retry(task,decision["token"])
            with core.connection(task) as (db,_):
                self.assertEqual(core.get(db,"baseline"),"0")
                self.assertTrue(core.get(db,"rejected_"+decision["token"]))
            mm.begin()
            p=delivery.cycle(task)["packet"]
            review_all(task,p)
            Path(p["input"]).write_text(brief_fixture.example("首报更正，数据仍在整理。"),encoding="utf8")
            mm.end(delivery.seal(task,p["token"])["final_text"])
            self.assertEqual(ob.check(task)["action"],"create_cron")
            return
        plan=ob.check(task)
        self.assertEqual(plan["action"],"create_cron")
        self.assertIn(" --scheduled",plan["prompt"])
        with self.assertRaises(ValueError):
            ob.check(task,True)
        for key in ("a","b"):
            update("INSERT INTO local_runtime_v2_cron_definitions VALUES(?,?,?,NULL,?,?,?,?)",
                   (key,"sessionId",key,mm.sid,plan["name"],ob.ROLE,plan["prompt"]))
            update("INSERT INTO local_runtime_v2_scheduler_jobs VALUES(?,?,?,0,?)",
                   (key,"active",int(time.time()*1000)+60000,json.dumps(
                       dict(kind="cron",timezone=plan["timezone"],expression=plan["cron"]))))
            if key=="a":
                self.assertEqual(ob.check(task,True)["action"],"connected")
                self.assertEqual(ob.check(task)["action"],"connected")
            else:
                with self.assertRaisesRegex(ValueError,"重复"):
                    ob.check(task,True)
        with core.connection(task) as (db,_):
            self.assertEqual(core.get(db,"baseline"),"0")
        self.assertEqual(src.read_bytes(),snapshot)

    def test_chain(self):
        self.chain()

    def test_wrong_message(self):
        self.chain(True)


if __name__=="__main__":
    unittest.main(verbosity=2)
