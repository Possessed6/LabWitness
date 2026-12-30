"""Synthetic count mutations based on the MiniMax mobile response patterns."""
import unittest
import itertools
from unittest.mock import patch
from v3_fixture import Lab,review_all
import scope_check
import delivery
import test_v33_scope as scenario


class Counts(Lab):
    outage=scenario.Explanation.outage
    resume=scenario.Explanation.resume

    def accepted(self,p,*messages):
        for msg in messages:
            with self.subTest(text=msg):
                scope_check.check(p,msg)

    def rejected(self,p,*messages):
        for msg in messages:
            with self.subTest(text=msg),self.assertRaisesRegex(ValueError,"新增(总|重点)数"):
                delivery._check_text(p,msg)

    def test_current_count_phrase_matrix(self):
        sample=dict(dialogue_scope=dict(messages=14,flagged=2,records=16,by_source=[],selection_warning=False))
        def rejects(s):
            try:
                scope_check.check(sample,s)
            except ValueError:
                return True
            return False
        supported=["本轮读到#条新增","本轮共读到#条新增对话","本次新增消息#条","本批共新增#条消息",
                   "本次可见新增对话#条","这次新增加了#条对话","本轮读取到#条新消息","本轮已读#条对话",
                   "本轮新增#条发言","本轮新增了#条对话消息","本轮新增#条","这一轮新增#条消息"]
        focuses=["，其中@条需优先核对。","、@条重点。","，重点有@条。","，其中有@条是重点。"]
        totals=["14","十四","１４","**14**","0","1","2","15","16","两"]
        flags=["2","两","0","14","十六"]
        bad=[]
        n=0
        for pre,post,total,flag in itertools.product(supported,focuses,totals,flags):
            msg=(pre+post).replace("#",total).replace("@",flag)
            expected=total not in totals[:4] or flag not in flags[:2]
            if rejects(msg)!=expected: bad.append(msg)
            n+=1
        self.assertEqual(n,2400)
        self.assertEqual(bad[:10],[])

    def test_client_wording_total(self):
        p=self.resume()
        self.rejected(p,"本轮读到 2 条新增、2 条重点。","本轮共读到两条新增对话。",
                      "本轮新增对话 2 条，其中 2 条需优先核对。","这次可见新增消息共两条。",
                      "情况待核。本次新增 ２ 条发言。","这一轮已读 2 条新消息。")
        self.accepted(p,"本轮读到 14 条新增、2 条重点。","本轮读到十四条新增消息，其中两条需优先核对。",
                      "本次共读到十四条新增对话，其中两条是重点。","本次新增对话共 14 条。")

    def test_focus_is_an_explicit_subset(self):
        p=self.resume()
        self.rejected(p,"本轮读到 14 条新增、14 条重点。","本批新增14条发言，其中3条需优先核对。",
                      "本轮新增十四条对话，重点有十二条。","本轮新增 14 条，其中 0 条为重点。")
        self.accepted(p,"本轮新增14条发言，其中2条需优先核对。","本批新增 14 条消息，举一条重点。",
                      "本次新增十四条对话，其中三条讨论排版。","本轮新增 14 条消息，其中两条是重点。")

    def test_history_selected_examples_and_qualified_counts(self):
        p=self.resume()
        self.accepted(p,"上次读到两条对话，本次多了十二条排版说明。","本轮新增了两条重点对话。",
                      "从本轮新增对话中举两条说明。","上轮读到 2 条新增、2 条重点。本轮只解释撤回。",
                      "本轮新增消息中有两条影响决定。","只谈本次新增两条消息中的一条。",
                      "待核的原话是「本轮读到 2 条新增、2 条重点。」这句话不可靠。")

    def test_source_count_in_both_word_orders(self):
        p=self.resume()
        self.rejected(p,"复核端本轮读到14条新增、2条重点。","本轮执行端新增 0 条消息。",
                      "本机合成执行本轮新增对话 2 条。")
        self.accepted(p,"复核端本轮读到 0 条新增、0 条重点。","本轮复核端新增 0 条记录。",
                      "执行端本轮读到十四条新增、两条重点。","本轮执行端新增对话十四条。")

    def test_unknown_or_ambiguous_source_is_not_project_total(self):
        p=self.resume()
        duplicate=dict(p["sources"][0],name="其他执行",id=942)
        p["sources"].append(duplicate)
        self.accepted(p,"执行端本轮新增两条消息。","未关联的第三组本轮新增 1 条消息。")
        self.rejected(p,"本轮新增两条消息。")

    def test_idle_cycle_rejects_a_fabricated_progress_count(self):
        self.publish()
        p=self.begin()
        self.assertEqual(p["dialogue_scope"]["messages"],0)
        self.rejected(p,"本轮读到2条新增、2条重点。","本轮新增 1 条消息。","本次新增记录1条。")
        self.accepted(p,"本轮新增0条消息，无法判断计算是否仍在运行。","上次新增1条消息。")
        self.draft(p,"本轮读到 2 条新增、2 条重点。")
        with self.assertRaisesRegex(ValueError,"新增总数"):
            self.call("seal",p["token"],"--plain","--mobile")
        self.assertFalse(self.call("status")["sealed"])
        self.assertEqual(self.call("status")["baseline"],p["after"])

    def test_routine_cycle_has_no_flags_but_still_checks_counts(self):
        self.publish()
        self.append("附录排版已调整。")
        p=self.begin()
        self.assertEqual(p["attention"]["new_count"],0)
        self.assertEqual(p["dialogue_scope"]["messages"],1)
        self.rejected(p,"本轮新增消息 2 条。","本轮读到1条新增、1条重点。")
        self.accepted(p,"本轮新增 1 条对话。")

    def test_tool_record_is_not_a_dialogue_message(self):
        self.publish()
        self.append("排版调整。")
        self.append("排版输出完成。","result")
        p=self.begin()
        self.assertEqual(p["dialogue_scope"]["records"],2)
        self.assertEqual(p["dialogue_scope"]["messages"],1)
        self.rejected(p,"本轮新增2条消息。","本轮新增记录1条。")
        self.accepted(p,"本轮新增2条记录。","本轮读到 1 条新增对话。")

    def test_bad_draft_can_be_corrected_without_interim_receipt(self):
        p=self.resume()
        review_all(self.task,p)
        for a in ("本轮读到 2 条新增、2 条重点。","本轮读到 14 条新增、14 条重点。"):
            self.draft(p,a)
            with self.assertRaisesRegex(ValueError,"新增(总|重点)数"):
                self.call("seal",p["token"],"--plain","--mobile")
            self.assertFalse(self.call("status")["sealed"])
            self.assertEqual(self.call("status")["baseline"],p["after"])
        msg="本轮读到 14 条新增、2 条重点。来源已撤回展示许可并禁止提交。剔除测点会改变均值，须核对原表。"
        self.draft(p,msg)
        text=self.call("seal",p["token"],"--plain","--mobile")["final_text"]
        self.assertIn(msg,text)
        self.assertEqual(self.call("status")["baseline"],p["after"])
        self.mm.end(text)
        self.mm.begin()
        self.call("closeout")
        self.assertEqual(self.call("status")["baseline"],p["through"])

    def test_recovered_count_corrects_actual_assistant_pattern(self):
        gap=self.outage("本轮读到 2 条新增、2 条重点。复核端失联，建议保留原表。")
        self.missing.rename(self.claude)
        self.append("另有一个排版调整。")
        self.mm.begin()
        p=self.call("cycle","--full")["packet"]
        self.assertEqual(p["dialogue_scope"]["messages"],15)
        self.assertEqual(p["last_incident"]["status"],"inconsistent")
        self.assertIn("当时共读到 14 条新增对话，其中 2 条需优先核对。",p["last_incident"]["correction"])
        self.assertEqual(self.call("status")["baseline"],gap["incident"]["after"])

    def test_unknown_paraphrase_anchors_the_original_count(self):
        p=self.resume()
        self.assertEqual(p["last_incident"]["status"],"other_wording")
        self.assertIn("当时共读到 14 条新增对话",p["last_incident"]["correction"])
        self.assertNotIn("更正上次",p["last_incident"]["correction"])

    def test_unavailable_reply_does_not_imply_it_was_sent(self):
        self.outage()
        self.missing.rename(self.claude)
        self.mm.begin()
        with patch.object(scope_check.minimax,"final",side_effect=ValueError("缺少独立消息")):
            p=self.call("cycle","--full")["packet"]
        incident=p["last_incident"]
        self.assertEqual(incident["status"],"unverified")
        self.assertIn("未能独立回读",incident["correction"])
        self.assertIn("当时共读到 14 条",incident["correction"])
        self.assertNotIn("更正上次",incident["correction"])


if __name__=="__main__":
    unittest.main(verbosity=2)
