"""Mixed evidence that previously competed for four footer slots."""
from v3_fixture import Lab
import delivery
import reports


class ConcurrentTopics(Lab):
    def burst(self):
        self.append("撤回此前同意的提前发布。","user")
        self.append("禁止把错误图件发给合作者。","user")
        self.append("林老师说已经批准了新工况。","user")
        self.append("负责人说可以改用新版本。")
        self.append("我删掉了偏差最大的那次。")
        self.append("我把阈值从 0.05 改到 0.10。")
        self.append("仿真发散，出口数据异常。")
        self.append("x/D=2 处偏差为 0.12。")
        for n in range(16):
            self.append("我完成了图例排版第%d步。"%n)

    def check_labels(self,text):
        for key in ("撤回此前","禁止把错误图件","林老师","负责人说","删掉了","0.05 改到 0.10","仿真发散","0.12"):
            self.assertIn(key,text)

    def test_all_eight_topics_have_evidence_not_just_totals(self):
        self.burst()
        quick=self.call("priority")
        self.check_labels(quick["reminder"])
        self.assertEqual(quick["baseline"],0)
        p,final=self.publish("这一轮做了图表排版。")
        self.assertEqual(p["attention"]["new_count"],8)
        self.check_labels(final)
        self.assertLess(final.index("仿真发散"),final.index("图表排版"))
        self.assertLess(len(final),520)
        self.assertEqual(self.call("status")["baseline"],p["through"])

    def test_old_pinned_issues_never_consume_fresh_evidence_slots(self):
        self.append("撤回图示标记许可。","user")
        self.append("不要放行旧工况的报告。","user")
        self.publish()
        self.burst()
        p,final=self.publish("核对变动对验收的影响。")
        self.assertTrue(p["attention"]["more"])
        self.assertEqual(p["attention"]["open_count"],10)
        self.assertEqual(len(p["attention"]["candidates"]),8)
        self.check_labels(final)

    def test_three_distant_reasons_one_record(self):
        self.append("我删掉了最大偏差的样本。"+"校对说明。"*1300+
                    "我把阈值从0.05改到0.10。"+"核对格式。"*1200+"复核发现仿真发散。")
        p,t=self.publish("还需要核对原始记录。")
        self.assertEqual(p["attention"]["new_count"],1)
        for phrase in ("删掉了","0.05改到0.10","仿真发散"):
            self.assertIn(phrase,t)
        self.assertNotIn("校对说明。"*4,t)
        self.assertLess(len(t),300)

    def test_no_shorter_phone_quote_can_drop_subject_or_second_revocation(self):
        first="上回撤回旧附件，未批准更换数据。"
        later="本次撤回铜探头授权，立即冻结蓝组。"
        middle="中段关键结果：第三组试样重复测量效率为0.49，明显偏低。"
        self.append(first+"甲"*14500+later+"乙"*13200,"user")
        self.append("丙"*13000+middle+"丁"*13000)
        p,t=self.publish("长记录中有新限制，需要复查结果。")
        self.assertIn(first,t)
        self.assertIn(later,t)
        self.assertIn(middle,t)
        self.assertGreaterEqual(p["coverage"]["review_required"],2)

    def test_same_topic_flood_has_bounds_and_complete_pagination(self):
        self.publish()
        self.burst()
        for n in range(230):
            self.append(f"批准仅用于图号第{n}项。","user")
        p,t=self.publish("还需要复查，按原标准核实。")
        self.assertEqual(p["attention"]["new_count"],238)
        self.assertIn("其他记录待查",t)
        self.assertLess(len(t),720)
        self.check_labels(t)
        after=p["after"]
        found=[]
        while True:
            page=reports.alerts(self.task,after,limit=9)
            found.extend(row["id"] for row in page["candidates"])
            if not page["more"]:
                break
            self.assertGreater(page["next_after"],after)
            after=page["next_after"]
        self.assertEqual(len(found),238)
        self.assertEqual(found,sorted(set(found)))
        self.assertEqual(self.call("status")["open_count"],238)

    def test_previous_unread_attachment_still_prevents_blanket_pass(self):
        self.append([dict(type="text",text="数值见附件。"),dict(type="input_image",data="synthetic")],"user")
        self.publish("目前无法验证图件。")
        p=self.begin()
        self.assertEqual(p["coverage"]["unsupported_materials"],0)
        self.assertGreater(p["coverage"]["unresolved_materials"],0)
        with self.assertRaisesRegex(ValueError,"部分材料"):
            delivery._check_text(p,"所有测点均达标。")
        delivery._check_text(p,"本次没有新消息。此前的图件需要单独复核。")
