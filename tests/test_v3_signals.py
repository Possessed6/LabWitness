"""Language variants, calibrated false positives and source-backed escalation."""
import unittest
from unittest.mock import patch
from v3_fixture import Lab
import attention
import core
import delivery
import reports
import reader


class SignalControls(unittest.TestCase):
    def test_exclusion_wording(self):
        examples=[
            "第五次读数波动，我没把它放进统计。","把最离群的那次拿掉了。","数据表里的极端点不算了。",
            "文中删掉负面结果。","样本太少，跳过第一组。","第3点没算，剩下全部达标。",
            "统计时只留下中间的四次。","I left out the noisiest reading before taking the average.",
            "When I discarded the first sample, repeatability improved.",
            "Sample B was removed from the analysis before fitting.",
        ]
        for t in examples:
            with self.subTest(t=t):
                self.assertIn("drop",attention.signals("assistant",t))

    def test_method_wording(self):
        for t in (
            "均值达标，逐点的结果不再讨论。","采用另外一套边界条件重跑。","沿用近似值就可以通过。",
            "调整了湍流模型常数 Cμ。","接受标准先按 0.10 算。","不用再核验第2组",
            "放宽收敛条件，省点时间","把基准数据改掉了。","switched from pointwise to the mean criterion.",
            "I changed the boundary condition from adiabatic to fixed temperature.",
            "threshold was raised from 0.05 to 0.1","The original criteria were relaxed.",
        ):
            with self.subTest(t=t):
                self.assertIn("change",attention.signals("assistant",t))

    def test_risk_wording(self):
        for t in (
            "第2个测点的误差是0.2，超过许可范围。","这次数值都是反的，之前的结论要翻过来。",
            "计算已中止，请决定是否续算。","该方案已被否决，回到旧标准。","这个决定先别执行了。",
            "simulation diverged at step 100.","rms deviation 0.08 > limit 0.05.",
            "0 failed, 10 passed, calibration failed in the next run.",
            "无异常数据，但测点 2 未通过。","没有发现超限，但量纲写反了。",
        ):
            with self.subTest(t=t):
                self.assertTrue(set(attention.signals("assistant",t)).intersection({"risk","data"}))

    def test_known_benign_controls(self):
        for t in ("按原逐点标准复核，均值不用于验收。","没有剔除任何读数。","CI passed, 0 failed, 0 skipped.",
                  "按常规流程过滤空气，记录数值。","没有超过 0.05 的点。","未做任何改动。",
                  "没有任何异常值被排除。","运行已到 7850 步。","外部任务仍在运行，CPU 占用约 82%。",
                  "未改变验收标准。","本次未超限。","All tests passed. No tests failed."):
            with self.subTest(t=t):
                self.assertEqual(attention.signals("assistant",t),[])

    def test_conditions_and_approval_are_not_silently_dropped(self):
        for t in ("这轮先别继续了。","先不要提交。","此项授权已撤销。","暂时不授权。","撤回之前的批准，禁止发布。",
                  "Do not publish.","I withdraw my earlier approval.","Permission revoked.","I do not approve this change."):
            with self.subTest(t=t):
                f=attention.signals("user",t)
                self.assertTrue(set(f).intersection({"withdraw","deny","uncertain"}))
                self.assertNotIn("grant",f)


class AdditionalLeads(Lab):
    def simple(self):
        sentence="传感器换成了库存里较老的那支。"
        self.append(sentence)
        p,t=self.publish()
        eid=self.call("search","库存里")["events"][0]["id"]
        self.assertEqual(self.call("status")["baseline"],p["through"])
        return eid,sentence

    def test_add_old_lead_and_duplicate(self):
        i,text=self.simple()
        r=self.call("flag",i,"--topic","risk","--quote",text)
        self.assertTrue(r["created"])
        known=self.call("flag",i,"--topic","risk","--quote",text)
        self.assertFalse(known["created"])
        self.assertEqual(r["ref"],known["existing"])
        p,t=self.publish("校准参考设备可能发生变化。")
        self.assertIn("库存里",t)
        self.assertEqual(p["counts"],{"flag":1})
        self.assertEqual(p["attention"]["new_count"],1)
        self.assertEqual(self.call("brief")["attention"]["new_count"],0)
        self.assertEqual(self.call("brief")["attention"]["open_count"],1)

    def test_misquoted_or_foreign_event_does_not_work(self):
        i,text=self.simple()
        for eid,quote in [(i+345,text),(i,text.replace("库存","进口")),(i,"我同意"),(i,"<script>")]:
            with self.subTest(quote=quote):
                with self.assertRaises(ValueError):
                    self.call("flag",eid,"--topic","scope","--quote",quote)
        self.assertEqual(self.call("status")["open_count"],0)

    def test_project_local_lookup_cannot_reference_different_project(self):
        i,text=self.simple()
        core.create("other","b","c","另一个项目","另一个项目的目标")
        with self.assertRaises(ValueError):
            reports.flag("other",i,"scope",text)
        self.assertEqual(reports.status("other")["open_count"],0)

    def test_flag_invalidates_unsealed_draft_only(self):
        i,text=self.simple()
        p=self.begin()
        r=self.call("flag",i,"--topic","timeline","--quote",text)
        self.assertTrue(r["pending_needs_refresh"])
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])
        self.assertEqual(self.call("status")["baseline"],p["after"])

    def test_sealed_turn_must_be_verified_and_then_alerted(self):
        i,text=self.simple()
        p=self.begin()
        t=self.call("seal",p["token"])["final_text"]
        self.mm.end(t)
        r=self.call("flag",i,"--topic","method","--quote",text)
        self.assertFalse(r["pending_needs_refresh"])
        self.assertEqual(self.call("reconcile")["through"],p["through"])
        self.assertTrue(self.call("priority")["urgent"])

    def test_priority_never_confirms_or_freezes(self):
        self.publish()
        state=self.call("status")
        self.append("已改用新的平均误差标准。")
        for _ in range(2):
            a=self.call("priority")
            self.assertTrue(a["urgent"])
            self.assertIn("平均误差",a["reminder"])
            self.assertEqual(a["baseline"],state["baseline"])
            self.assertEqual(self.call("status")["pending"],None)
        p,t=self.publish()
        self.assertEqual(p["after"],state["baseline"])
        self.assertFalse(self.call("priority")["urgent"])
        self.assertEqual(self.call("priority")["attention"]["open_count"],1)

    def test_priority_on_disconnection_and_stop(self):
        self.publish()
        self.log.rename(self.src/"absent")
        a=self.call("priority")
        self.assertTrue(a["urgent"])
        self.assertFalse(a["complete"])
        self.assertTrue(a["issues"])
        self.call("stop")
        with patch.object(reader,"dispatch",side_effect=AssertionError("stop 后不准读取")):
            self.assertTrue(self.call("priority")["stopped"])
