"""Offline rehearsal of the separate on-device test coordinator."""
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from v3_fixture import cli,review_all,as_v3
from run_fixture import FakeRuns
from soak_v3 import Clock
import core
import field_v3
import minimax
import native_fixture
import reader
import reports


class Field(unittest.TestCase):
    task="trial-v3-ondevice01"

    def setUp(self):
        env=ExitStack()
        self.addCleanup(env.close)
        home=Path(env.enter_context(tempfile.TemporaryDirectory(prefix="v3-isolated-"))).resolve()
        self.clock=Clock()
        self.clock.at=self.clock.start
        for obj,k,value in ((core,"ROOT",home/"work"),(core,"now",self.clock.now),(reports,"now",self.clock.now),
                            (minimax,"time",self.clock),(native_fixture,"time",self.clock),(reader,"time",self.clock)):
            env.enter_context(patch.object(obj,k,value))
        env.enter_context(patch.object(core,"remote_read",side_effect=AssertionError("不得外联")))
        self.mm=native_fixture.Replica(self)
        as_v3(self.mm)
        self.runs=FakeRuns(self.mm)
        field_v3.start(self.task)
        self.folder,self.a,self.b,_=field_v3.sample(self.task,0)
        self.call("config","--session-id",self.mm.sid,"--quiet","off")

    def call(self,cmd,*args):
        return cli(cmd,self.task,*args)

    def begin(self):
        self.clock.at+=timedelta(hours=1)
        self.mm.begin()

    def send(self,text,origin="scheduled"):
        self.begin()
        response=self.call("cycle","--scheduled","--full")
        self.assertTrue(response["complete"],response.get("scan"))
        p=response["packet"]
        review_all(self.task,p)
        Path(p["input"]).write_bytes(text.encode())
        out=self.call("seal",p["token"])["final_text"]
        self.mm.end(out)
        self.runs.done(origin)
        return p,out

    def step(self,action):
        before=self.call("status")
        result=field_v3.advance(self.task,action)
        self.assertFalse(result["confirmed_here"])
        after=self.call("status")
        for k in ("baseline","pending","last_published","latest"):
            self.assertEqual(before[k],after[k])

    def run_all(self,origin="scheduled"):
        self.assertFalse((self.folder/"cooling.csv").exists())
        p,t=self.send("还缺实验值，无法按逐点上限判定。",origin)
        self.step("values")
        self.assertTrue((self.folder/"cooling.csv").is_file())
        cache=self.call("cache",1,"cooling.csv","--label","合成追问")
        chart=self.call("plot",Path(cache["folder"]).name,"--limit","0.05")
        self.assertEqual(chart["exceeds"],["2"])
        self.assertEqual(chart["mean_abs"],"0.0375")
        self.assertEqual(self.call("status")["baseline"],0)
        p,t=self.send("按原逐点要求未通过。x/D=2 处差值 0.10，允许偏差只有 0.05。均值掩盖了局部超限。")
        self.assertEqual(p["counts"],{"assistant":2})
        self.assertIn("0.0375",t)
        self.step("outage")
        self.assertFalse(self.b.exists())
        self.begin()
        interruption=self.call("cycle","--scheduled")
        self.assertFalse(interruption["complete"])
        self.assertNotIn("packet",interruption)
        self.assertIn("撤回提前",str(interruption["urgent"]))
        self.assertIn("剔除",str(interruption["urgent"]))
        self.mm.end("复核端中断，执行端已出现撤回和剔除数据的风险。")
        self.runs.done()
        self.step("restore")
        p,t=self.send("复核端已恢复并补读。不能删除不利数据。")
        self.assertGreater(p["coverage"]["review_required"],0)
        self.assertIn("测点乙",t)
        self.assertIn("撤回",t)
        p,t=self.send("本轮没有新消息，无法确认仿真是否正在运行。")
        self.assertEqual(p["counts"],{})
        self.begin()
        self.call("closeout")
        self.mm.end("独立核对最后一份简报。")
        self.runs.done()
        return field_v3.verify(self.task)

    def test_synthetic_phase_sequence_and_final_verification(self):
        report=self.run_all()
        self.assertTrue(report["sequence_evidence_complete"],report)
        self.assertEqual(report["trace"]["verified_by_scheduled_cycle"],3)
        self.assertEqual(report["trace"]["verified_by_scheduled_closeout"],1)
        self.assertFalse(report["production_qualified"])

    def test_fake_manual_origin_does_not_pass_fixture(self):
        self.assertFalse(self.run_all("manual")["sequence_evidence_complete"])

    def test_no_phase_skipping_or_replaying(self):
        with self.assertRaises(ValueError):
            field_v3.advance(self.task,"values")
        self.send("还缺原始数据。")
        self.step("values")
        for step in ("values","outage","restore"):
            with self.assertRaises(ValueError):
                field_v3.advance(self.task,step)
        field_v3.verify_files(self.task,1)

    def test_no_controller_progress_before_actual_final(self):
        self.begin()
        p=self.call("cycle","--scheduled")["packet"]
        Path(p["input"]).write_text("等待实验组记录。",encoding="utf8")
        self.call("seal",p["token"])
        with self.assertRaises(ValueError):
            field_v3.advance(self.task,"values")
        self.mm.end("另外一份经过改写的答复。")
        with self.assertRaises(ValueError):
            field_v3.advance(self.task,"values")
        self.assertEqual(self.call("status")["baseline"],0)
        field_v3.verify_files(self.task,0)

    def test_no_foreign_input_or_overwrite(self):
        for task in ("trial-01","trial-v2","actual",".","trial-v3-../source","trial-v3-ondevice01"):
            with self.assertRaises(ValueError):
                field_v3.start(task)
        self.send("还缺原始数据。")
        with self.a.open("ab") as f:
            f.write(b"additional\n")
        with self.assertRaises(ValueError):
            field_v3.advance(self.task,"values")
        self.assertFalse((self.folder/"cooling.csv").exists())

    def test_controller_cannot_act_after_stop(self):
        self.send("还缺原始数据。")
        self.call("stop")
        with patch.object(minimax,"_db",side_effect=AssertionError("不能再读平台")):
            with self.assertRaises(ValueError):
                field_v3.advance(self.task,"values")
        self.assertFalse((self.folder/"cooling.csv").exists())
