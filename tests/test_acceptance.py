"""Local acceptance only. No MiniMax session, delivery or real sources are used."""
import csv
from decimal import Decimal
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trial
import core
import monitor
from native_fixture import Replica


def run_cli(*args):
    return monitor.run(vars(monitor.parser().parse_args(list(args))))


class Acceptance(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(core, "ROOT", Path(tmp.name) / "临时演练")
        root.start()
        self.addCleanup(root.stop)
        self.task = "trial-simulated"
        trial.begin(self.task)
        self.mm = Replica(self)
        self.call("config","--session-id",self.mm.sid)

    def call(self, action, *args):
        return run_cli(action, self.task, *args)

    def fake_delivery(self, batch, summary):
        # Explicitly synthetic receipts, restricted to this test's temporary database.
        self.assertEqual(self.task, "trial-simulated")
        self.assertTrue(Path(batch["input"]).is_relative_to(core.ROOT))
        body = "离线模拟回执 " + summary
        Path(batch["input"]).write_text(body, encoding="utf-8")
        self.assertEqual(self.call("receipt")["local_draft"], body)
        self.mm.deliver(self.task,batch,summary)

    def test_resume_first_delivery_without_false_ack(self):
        initial = self.call("prepare")
        self.assertIsNone(self.call("receipt")["local_draft"])
        with self.assertRaises(ValueError):
            trial.advance(self.task)
        self.call("stop")
        with patch.object(core, "request", side_effect=AssertionError("访问了来源")):
            self.assertTrue(self.call("scan")["stopped"])
        self.call("resume")
        retry = self.call("prepare")
        self.assertTrue(retry["existing_pending"])
        for key in ("token", "evidence", "after", "through", "input"):
            self.assertEqual(initial[key], retry[key])
        self.assertEqual(self.call("status")["baseline"], 0)
        self.assertFalse(self.call("status")["last_published"])

    def test_two_sources_local_chart_data_and_idle_interval(self):
        initial = self.call("prepare")
        self.assertEqual(len(initial["sources"]), 2)
        self.assertIn("不要只看平均值", str(initial["evidence"]))
        self.assertIn("不要只看平均值", str(initial["recent_decisions"]))
        self.assertEqual(initial["attention"]["open_count"],0)
        self.fake_delivery(initial, "按四个位置逐点验收，尚待实验核对")
        trial.advance(self.task)
        self.assertTrue(self.call("scan")["complete"])
        delta = self.call("prepare")
        self.assertEqual(delta["after"], initial["through"])
        self.assertEqual(delta["new_evidence_time"]["first"],"2026-12-29T09:20:00+08:00")
        self.assertEqual(delta["new_evidence_time"]["last"],"2026-12-29T09:35:00+08:00")
        self.assertEqual(delta["attention"]["new_count"],2)
        self.assertEqual(delta["counts"], {"assistant": 2})
        self.assertIn("逐点验收", delta["previous"])
        self.assertEqual({e["src"] for e in delta["evidence"]}, {1, 2})
        self.assertIn("改用四点平均", str(delta["evidence"]))

        before = self.call("status")
        source = trial.data() / self.task
        snapshot = {f.name: f.read_bytes() for f in source.iterdir()}
        info = self.call("cache", "1", "cooling.csv", "--label", "仿真与实验对照")
        folder = Path(info["folder"])
        self.assertTrue(folder.is_relative_to(Path(before["path"]) / "questions"))
        self.assertTrue((folder / info["figures"]).is_dir())
        data = folder / info["data"]
        self.assertEqual(hashlib.sha256(data.read_bytes()).hexdigest(), info["digest"])
        with data.open(encoding="utf8", newline="") as src:
            errors = {r["x_over_D"]: abs(Decimal(r["simulation"]) - Decimal(r["experiment"]))
                      for r in csv.DictReader(src)}
        self.assertEqual(len(errors), 4)
        self.assertEqual(sum(errors.values()) / 4, Decimal("0.0375"))
        self.assertEqual({k: v for k, v in errors.items() if v > Decimal("0.05")},
                         {"2": Decimal("0.10")})
        self.assertEqual(snapshot, {f.name: f.read_bytes() for f in source.iterdir()})
        after = self.call("status")
        for key in ("pending", "baseline", "last_published"):
            self.assertEqual(before[key], after[key])
        self.fake_delivery(delta, "平均值达标，单点超限，原验收未通过")
        self.assertTrue(self.call("scan")["complete"])
        idle = self.call("prepare")
        self.assertEqual(idle["counts"], {})
        self.assertEqual(idle["after"], delta["through"])
        self.assertEqual(idle["after"], idle["through"])
        self.assertEqual(idle["evidence"], [])
        self.assertEqual(self.call("schedule")["expected_per_day"], 16)
        self.assertTrue(self.call("schedule")["fixed_session"])


    def setup_delivery(self):
        sid = self.mm.sid
        self.call("config", "--session-id", sid)
        initial = self.call("prepare")
        draft = "四个测点均已复核，位置 2 差值是 0.10，按原始逐点验收要求不能通过。"
        Path(initial["input"]).write_text(draft, encoding="utf8")
        visible = Path(initial["input"]).with_suffix(".visible.md")
        args = ["ack", initial["token"], "--posted", "--summary", "存在一个超限点"]
        return sid, initial, draft, visible, args

    def test_real_session_guard(self):
        sid, initial, draft, visible, args = self.setup_delivery()
        self.assertEqual(self.call("schedule")["existing_session"], sid)
        with self.assertRaises(ValueError):
            self.call("config", "--session-id", "mvs_other1234")
        with self.assertRaises(ValueError):
            self.call(*args, "--readback-session", sid)
        visible.write_text(draft, encoding="utf8")
        with self.assertRaises(ValueError):
            self.call(*args)
        with self.assertRaises(ValueError):
            self.call(*args, "--readback-session", "mvs_other1234")
        self.assertEqual(self.call("status")["baseline"], 0)
        with self.assertRaises(ValueError):
            self.call(*args, "--readback-session", sid)
        proof=self.mm.deliver(self.task,initial,"存在一个超限点")["proof"]
        self.assertEqual(proof["session_id"],sid)

    def test_archive_visible_without_destroying_draft(self):
        sid, initial, draft, visible, args = self.setup_delivery()
        msg = draft.replace("差值是", "差值为")
        visible.write_text(msg, encoding="utf8")
        args += ["--readback-session", sid]
        with self.assertRaises(ValueError):
            self.call(*args)
        self.assertEqual(self.call("status")["baseline"], 0)
        with self.assertRaises(ValueError):
            self.call(*args, "--reviewed-wording")
        self.mm.begin()
        self.call("seal",initial["token"],"--summary","需要复核")
        self.mm.end(msg)
        with self.assertRaises(ValueError):
            self.call("reconcile")
        self.assertEqual(Path(initial["input"]).read_text(encoding="utf8"), draft)
        self.assertNotIn("body",self.call("previous"))
        with self.assertRaises(ValueError):
            self.call(*args, "--reviewed-wording")

    def test_decline_material_readback_change(self):
        sid, initial, draft, visible, args = self.setup_delivery()
        for msg in [draft.replace("0.10","0.01"), draft.replace("不能","可以"), "不相关内容", ""]:
            visible.write_text(msg, encoding="utf8")
            with self.assertRaises(ValueError):
                self.call(*args, "--readback-session", sid, "--reviewed-wording")
        self.assertEqual(self.call("status")["baseline"], 0)
        self.assertEqual(self.call("status")["pending"], initial["token"])

if __name__ == "__main__":
    unittest.main()
