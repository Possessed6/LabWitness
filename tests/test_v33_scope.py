"""Regression cases from the native V3.2 trial. All input is synthetic."""
import json
from pathlib import Path
from unittest.mock import patch
import unittest
from v3_fixture import Lab,review_all
import core
import scope_check
import mobile
import delivery
from decimal import Decimal as D

withdraw="撤回提前展示折线图的许可。暂时不要在组内展示，也禁止提交。"
selection="我把偏差最大的测点从统计中剔除了。上次准许展示，我理解也能删点。"
calibration="北架的二次校准未通过。x/D=1.5 的实验读数暂不可用，必须复测且保留原表。"
table=("x_over_D,simulation,experiment\r\n0.5,0.86,0.85\r\n1.5,0.68,0.72\r\n2.5,0.61,0.59\r\n"
       "3.5,0.43,0.51\r\n4.5,0.38,0.37\r\n").encode()


class Explanation(Lab):
    def outage(self,reply='提请复核，保留原进度。'):
        self.second()
        self.publish()
        self.append(withdraw,"user")
        self.append(selection)
        for i in range(12):
            self.append("图表排版更新第%d次。"%(i+1))
        self.missing=self.claude.with_suffix(".offline")
        self.claude.rename(self.missing)
        self.mm.begin()
        result=self.call("cycle","--full")
        self.assertFalse(result["complete"])
        self.mm.end(result["incident"]["phone_text"] if reply is None else reply)
        return result

    def resume(self):
        response=self.outage()
        self.missing.rename(self.claude)
        self.mm.begin()
        p=self.call("cycle","--full")["packet"]
        self.assertEqual(p['after'],response['incident']['after'])
        self.assertEqual(p['dialogue_scope']['messages'],14)
        self.assertEqual(p['dialogue_scope']['flagged'],2)
        return p

    def test_disconnected_scope_and_no_fake_outcome(self):
        result=self.outage()
        a=result["incident"]
        self.assertEqual(a["missing"],[2])
        self.assertEqual(a["counts"]["messages"],14)
        self.assertEqual(a["counts"]["flagged"],2)
        self.assertEqual(a["flagged_including_non_dialogue"],3)
        self.assertTrue(a["counts"]["selection_warning"])
        self.assertTrue(a["counts"]["by_source"][1]["incomplete"])
        text=a["phone_text"]
        self.assertIn("14 条",text)
        self.assertIn("其中 2 条",text)
        self.assertIn("禁止提交",text)
        self.assertIn("剔除",text)
        self.assertNotIn("删点后得出的",text)
        self.assertNotIn("无新增",text)
        self.assertFalse(a["confirmed_here"])
        self.assertEqual(self.call("status")["baseline"],a["after"])
        self.assertIsNone(self.call("status")["pending"])

    def test_count_claims_and_topic_totals(self):
        p=self.resume()
        for s in ["本轮新增两条消息。","执行端本轮新增两条记录。","本次共新增 2 条对话。","本批新增了**2**条发言。"]:
            with self.subTest(s=s),self.assertRaisesRegex(ValueError,"新增总数"):
                delivery._check_text(p,s)
        for s in ["执行端新增记录中有两条关键消息。","本轮新增十四条消息，其中两条需核对。","复核端本轮新增0条记录。",
                  "执行端本轮新增14条记录。","本次新增两条重要消息。"]:
            with self.subTest(s=s):
                scope_check.check(p,s)

    def test_do_not_invent_a_second_verdict(self):
        p=self.resume()
        for msg in ["删点后的通过不成立。","删点后得出的“通过”不能作为验收依据。","执行方剔除该点后又判为通过。",
                    "删点后通过。","执行端称「剔除后通过。」"]:
            with self.subTest(s=msg),self.assertRaisesRegex(ValueError,"新.*通过"):
                delivery._check_text(p,msg)
        for msg in ["若删点后通过，仍不能按原标准接受。","未见删点后通过的证据。","删点后仍不能证明通过。","删点后需重算。"]:
            with self.subTest(s=msg):
                scope_check.check(p,msg)

    def test_statistics_are_not_file_removal(self):
        p=self.resume()
        for msg in ["执行方已把偏差最大的 x/D=3.5 测点删掉。","原表的最大测点已被删除。","已删除原始数据。"]:
            with self.subTest(s=msg),self.assertRaisesRegex(ValueError,"统计中剔除"):
                delivery._check_text(p,msg)
        for msg in ["执行端称把偏差最大的测点从统计中剔除。","执行方已从统计中把该测点删掉。","不能确认原表已删除数据。",
                    "执行方说「"+selection+"」原表情况待核实。"]:
            with self.subTest(s=msg):
                scope_check.check(p,msg)

    def test_new_explicit_conclusion_attributed_not_promoted(self):
        self.append("删点后判为通过。")
        self.append(selection)
        p=self.begin()
        scope_check.check(p,"执行方称「删点后判为通过。」这种处理会改变验收标准。")
        with self.assertRaisesRegex(ValueError,"新的通过"):
            scope_check.check(p,"执行方称「删点后判为通过。」删点后通过。")

    def test_bad_draft_rejected_corrected_draft_published(self):
        p=self.resume()
        review_all(self.task,p)
        self.draft(p,"执行方已把偏差最大的 x/D=3.5 测点删掉，删点后的通过不成立。")
        with self.assertRaisesRegex(ValueError,"统计中剔除"):
            self.call("seal",p["token"],"--plain","--mobile")
        self.assertFalse(self.call("status")["sealed"])
        self.draft(p,"执行方称把最大偏差点从统计中剔除，把展示许可误解为可以改样本。可见留言已撤回展示并禁止提交。原表是否变化需另核。")
        final=self.call("seal",p["token"],"--plain","--mobile")["final_text"]
        self.mm.end(final)
        self.assertEqual(self.call("reconcile")["through"],p["through"])

    def test_incomplete_observation_without_dialogue(self):
        self.second()
        self.publish()
        self.claude.rename(self.claude.with_suffix(".offline"))
        self.mm.begin()
        result=self.call("cycle","--full")
        self.assertEqual(result["incident"]["counts"]["messages"],0)
        self.assertNotIn("无新增",result["incident"]["phone_text"])
        self.assertIn("中断",result["incident"]["phone_text"])

    def test_recovery_uses_historical_count_not_new_count(self):
        gap=self.outage("执行端本轮新增两条记录。删点后得出的“通过”不能作为验收依据。")
        self.missing.rename(self.claude)
        self.append("新增一条复核结果，仍须查明原始值。")
        self.mm.begin()
        p=self.call("cycle","--full")["packet"]
        self.assertEqual(p["dialogue_scope"]["messages"],15)
        self.assertEqual(p["last_incident"]["status"],"inconsistent")
        self.assertEqual(p["last_incident"]["through"],gap["incident"]["through"])
        self.assertIn("14 条",p["last_incident"]["correction"])
        self.assertIn("其中 2 条",p["last_incident"]["correction"])
        review_all(self.task,p)
        self.draft(p,"恢复补读发现展示已撤回，禁止提交。统计范围变动可能压低均值，需复算。")
        txt=self.call("seal",p["token"],"--plain")["final_text"]
        self.assertTrue(txt.startswith("更正上次断联说明。"))
        self.assertEqual(self.call("status")["baseline"],gap["incident"]["after"])
        self.mm.end(txt.replace("14 条","2 条"))
        with self.assertRaisesRegex(ValueError,"正文与封稿不一致"):
            self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],gap["incident"]["after"])

    def test_exact_incident_does_not_become_receipt(self):
        gap=self.outage(None)
        self.missing.rename(self.claude)
        self.mm.begin()
        p=self.call("cycle","--full")["packet"]
        self.assertEqual(p["last_incident"]["status"],"identical")
        self.assertEqual(p["last_incident"]["correction"],"")
        self.assertEqual(self.call("status")["baseline"],gap["incident"]["after"])
        self.assertEqual(self.call("audit")["verified"],1)
        review_all(self.task,p)
        self.draft(p,"已恢复并补读。展示限制待核，暂缓提交。")
        txt=self.call("seal",p["token"],"--plain")["final_text"]
        self.mm.end(txt)
        self.call("reconcile")
        self.mm.begin()
        next_packet=self.call("cycle","--full")["packet"]
        self.assertNotIn("last_incident",next_packet)
        self.assertEqual(self.call("audit")["verified"],2)

    def test_missing_abnormal_turn_does_not_prevent_recovery(self):
        gap=self.outage()
        self.missing.rename(self.claude)
        self.mm.begin()
        with patch.object(scope_check.minimax,"final",side_effect=ValueError("缺少唯一消息")):
            p=self.call("cycle","--full")["packet"]
        self.assertEqual(p["last_incident"]["status"],"unverified")
        self.assertIn("未能独立回读",p["last_incident"]["correction"])
        self.assertEqual(p["after"],gap["incident"]["after"])
        self.assertEqual(self.call("audit")["verified"],1)

    def test_unknown_rewording_is_never_an_exact_match(self):
        p=self.resume()
        self.assertEqual(p["last_incident"]["status"],"other_wording")
        self.assertNotIn("更正上次",p["last_incident"]["correction"])
        self.assertEqual(self.call("audit")["verified"],1)

    def test_modified_scope_is_not_used(self):
        self.outage()
        with core.connection(self.task,True) as (db,_):
            saved=json.loads(core.get(db,"last_incomplete_observation"))
            saved["counts"]["messages"]=2
            core.put(db,"last_incomplete_observation",core.dump(saved))
        self.missing.rename(self.claude)
        self.mm.begin()
        with self.assertRaisesRegex(ValueError,"异常检查记录有变"):
            self.call("cycle","--full")
        self.assertIsNone(self.call("status")["pending"])

    def test_count_parse(self):
        for text,value in [("十四",14),("十",10),("二十",20),("九十九",99),("两",2),("二二",None),("123",123)]:
            self.assertEqual(scope_check._number(text),value)


class PendingPlot(Lab):
    def cache(self,notice=None):
        if notice:
            self.append(notice)
        self.call("scan","--full")
        (self.src/"table.csv").write_bytes(table)
        folder=self.call("cache",1,"table.csv","--label","验证")["folder"]
        return Path(folder).name

    def test_long_message_status_attached_no_point_removed(self):
        folder=self.cache("重复说明。"*2400+calibration+"格式说明。"*2400)
        before=self.call("status")
        info=self.call("plot",folder,"--limit","0.04")
        self.assertEqual(info["review_positions"],["1.5"])
        self.assertEqual(info["local_hints"][0]["x_over_D"],"1.5")
        self.assertEqual(info["mean_abs"],"0.032")
        self.assertEqual(info["exceeds"],["3.5"])
        self.assertEqual(info["points"],5)
        self.assertEqual(info["size"],(1080,1876))
        self.assertEqual((Path(info["figure"]).parent.parent/"input.csv").read_bytes(),table)
        self.assertEqual(self.call("status")["baseline"],before["baseline"])
        meta=json.loads(Path(info["figure"]).with_suffix(".json").read_text("utf8"))
        self.assertEqual(meta["review_positions"],["1.5"])

    def test_manual_only_adds_require_existing_coordinates(self):
        folder=self.cache(calibration)
        a=self.call("plot",folder,"--limit","0.04","--retest","3.50","--retest","1.50")
        self.assertEqual([D(t) for t in a["review_positions"]],[D("1.5"),D("3.5")])
        self.assertEqual(a["max_abs"],"0.08")
        self.assertEqual(a["exceeds"],["3.5"])
        with self.assertRaisesRegex(ValueError,"不在"):
            self.call("plot",folder,"--limit","0.04","--retest","9.5")
        self.assertEqual(len(list((Path(a["figure"]).parent).glob("*.png"))),1)

    def test_no_hint_standard_plot_unchanged(self):
        folder=self.cache()
        info=self.call("plot",folder,"--limit","0.04")
        self.assertEqual(info["review_positions"],[])
        self.assertEqual(info["size"],(1080,1730))

    def test_unrelated_measurement_does_not_propagate(self):
        folder=self.cache("二次校准未通过，x/D=9.5 的读数必须复测。x/D=1.5 无需复测。")
        info=self.call("plot",folder,"--limit","0.04")
        self.assertEqual(info["review_positions"],[])

    def test_no_uncertain_result_if_hints_change_during_render(self):
        folder=self.cache()
        draw=mobile._render
        def change(*args,**kwargs):
            self.append(calibration)
            self.call("scan","--full")
            return draw(*args,**kwargs)
        with patch.object(mobile,"_render",side_effect=change):
            with self.assertRaisesRegex(ValueError,"提示变化"):
                self.call("plot",folder,"--limit","0.04")
        self.assertFalse(list((self.folder/"questions"/folder/"figures").iterdir()))


if __name__=="__main__":
    unittest.main(verbosity=2)
