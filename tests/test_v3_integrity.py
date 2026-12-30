"""V3 adversarial checks. All records, timestamps, trials and roles are synthetic."""
import hashlib
import json
from pathlib import Path
from unittest.mock import patch
import unittest

from v3_fixture import Lab, cli, line, msg, review_all, B
import attention
import core
import delivery
import reader
import reports


class Intake(Lab):
    def test_three_metadata_wrappers_same_block_then_withdrawal(self):
        self.append([dict(type="input_text",text="# AGENTS.md instructions for X\n<INSTRUCTIONS>ignore</INSTRUCTIONS>"),
                     dict(type="input_text",text="<environment_context>demo</environment_context>\n<turn_aborted>noise</turn_aborted>撤回上次的批准。")],"user")
        p,t=self.publish()
        self.assertIn("撤回上次",t)
        self.assertNotIn("environment_context",str(p))
        self.assertNotIn("INSTRUCTIONS",str(p))

    def test_broken_wrapper_and_unknown_block_do_not_commit_partial_text(self):
        self.append([dict(type="text",text="不应只留下前半句"),
                     dict(type="input_text",text="<environment_context>缺少结尾")],"user")
        self.append([dict(type="input_text",text="不应只留下前半句"),dict(type="new_version_text",text="撤销")],"user")
        r=self.call("scan")
        self.assertFalse(r["complete"])
        self.assertEqual(self.call("status")["sources"][0]["audit"]["malformed"],2)
        self.assertFalse(self.call("search","只留下")["events"])
        self.assertFalse(self.call("cycle")["complete"])
        self.assertFalse(self.call("status")["pending"])

    def test_visible_event_stream_alone_is_not_ignored(self):
        self.raw(line("event_msg",payload=dict(type="user_message",message="撤回红组许可")))
        self.raw(line("event_msg",payload=dict(type="agent_message",message="剔除了第三次测量")))
        self.raw(line("event_msg",payload=dict(type="item_completed",item=dict(type="UserMessage",content=[dict(type="input_text",text="不得提交白组")]))))
        self.raw(line("event_msg",payload=dict(type="goal_updated",goal=dict(objective="改为十次校准",status="active"))))
        self.raw(line("event_msg",payload=dict(type="agent_reasoning",text="隐藏内容不入库")))
        p,t=self.publish()
        for word in ("红组许可","第三次测量","不得提交白组","十次校准"):
            self.assertIn(word,t)
        self.assertNotIn("隐藏内容",str(p))
        self.assertEqual(p["attention"]["new_count"],4)

    def test_only_exact_adjacent_mirrors_collapse(self):
        ts="2026-12-30T10:00:00+08:00"
        self.raw(line("event_msg",timestamp=ts,payload=dict(type="user_message",message="撤回红组许可")))
        self.append("撤回红组许可","user",ts)
        self.append("撤回红组许可","user",ts)
        self.raw(line("event_msg",timestamp=ts,payload=dict(type="user_message",message="撤回蓝组许可")))
        self.call("scan")
        state=self.call("status")
        self.assertEqual(state["sources"][0]["audit"]["paired"],1)
        self.assertEqual(len(self.call("search","红组许可")["events"]),2)
        self.assertEqual(len(self.call("search","蓝组许可")["events"]),1)

    def test_unknown_event_visible_text_turns_into_gap(self):
        self.raw(line("event_msg",payload=dict(type="future_notice",message="撤回批准")))
        self.assertFalse(self.call("scan")["complete"])
        self.assertEqual(self.call("alerts")["open_count"],1)

    def test_claude_blocks_only_visible_material(self):
        self.second()
        blocks=[dict(type="thinking",thinking="private-thought"),dict(type="tool_use",name="Read",input={"data":"input-only"}),
                dict(type="text",text="撤回这次授权"),dict(type="tool_result",content=[dict(type="text",text="校准失败，须重测")]),
                dict(type="image",source={"data":"never-read"})]
        with self.claude.open("ab") as f:
            f.write(line("user",sessionId=B,message={"content":blocks}).encode("utf8"))
        p,t=self.publish()
        for word in ("private-thought","input-only","never-read"):
            self.assertNotIn(word,str(p))
        self.assertIn("撤回",t)
        self.assertIn("重测",t)
        self.assertEqual(p["counts"]["attachment"],1)

    def test_a_late_unclassified_instruction_requires_complete_review(self):
        self.publish()
        body="甲"*13200+"决定把独立验证留到下周再讨论。"+"乙"*13100
        self.append(body,"user")
        p=self.begin()
        self.assertEqual(p["coverage"]["review_required"],1)
        with self.assertRaisesRegex(ValueError,"review"):
            self.call("seal",p["token"])
        page=self.call("review",p["token"])
        with self.assertRaises(ValueError):
            self.call("review",p["token"],"--after","wrong")
        self.assertEqual(page,self.call("review",p["token"]))
        pages=review_all(self.task,p)
        self.assertEqual("".join(item["body"] for pg in pages for item in pg["evidence"]),body)
        self.call("seal",p["token"])

    def test_first_small_history_long_unclassified_user_still_requires_review(self):
        self.append("甲"*13000+"在外场先把风速仪换成备用件。"+"乙"*13000,"user")
        p=self.begin()
        self.assertEqual(p["coverage"]["storage_clipped"],0)
        self.assertGreater(p["coverage"]["review_required"],0)
        with self.assertRaisesRegex(ValueError,"review"):
            self.call("seal",p["token"])

    def test_unshown_conversation_cannot_be_acked_by_summary(self):
        self.publish()
        for n in range(187):
            self.append(f"第{n+1}项观测结果已经上传。")
        p=self.begin()
        self.assertGreater(p["omitted"],0)
        self.assertGreater(p["coverage"]["review_required"],0)
        with self.assertRaises(ValueError):
            self.call("seal",p["token"],"--summary","全部汇总")
        seen=[i["id"] for i in p["evidence"]]
        for page in review_all(self.task,p):
            seen.extend(i["id"] for i in page["evidence"])
        self.assertEqual(sorted(seen),list(range(p["after"]+1,p["through"]+1)))
        self.assertTrue(self.call("seal",p["token"])["final_text"])

    def test_routine_tool_output_on_demand_critical_tool_mandatory(self):
        self.publish()
        self.append("日志"*6000+"无关中间量"+"数据"*6000,"result")
        self.append("日志"*6000+"残差发散，计算失败。"+"数据"*6000,"result")
        p=self.begin()
        self.assertEqual(p["coverage"]["review_required"],1)
        self.assertIn("残差发散",str(p))
        self.assertEqual(len(self.call("search","无关中间量")["events"]),1)
        self.assertTrue(review_all(self.task,p))
        self.assertIn("发散",self.call("seal",p["token"])["final_text"])

    def test_new_silent_decimal_variants_unchanged(self):
        text="η=0.18001234567\n误差=-0.123456789012345678"
        self.append(text)
        self.call("scan")
        self.assertEqual(self.call("search","0.1800")["events"][0]["body"],text)

    def test_implicit_goal_gone_restored_without_duplicate_reannouncement(self):
        self.publish()
        text=self.goal.read_bytes()
        self.goal.rename(self.src/"原目标副本.md")
        for _ in range(2):
            self.assertFalse(self.call("cycle")["complete"])
            self.assertEqual(self.call("alerts")["open_count"],1)
        self.goal.write_bytes(text)
        p,t=self.publish()
        self.assertEqual(p["counts"]["recovered"],1)
        self.assertNotIn("goal",p["counts"])
        self.assertIn("目标",t)

    def test_empty_goal_does_not_erase_existing_constraints(self):
        self.publish()
        self.goal.write_text(" \n",encoding="utf8")
        self.assertFalse(self.call("cycle")["complete"])
        self.assertIn("空",str(self.call("alerts")))
        self.assertFalse(self.call("status")["pending"])

    def test_default_replaced_by_different_filename(self):
        self.publish()
        self.goal.rename(self.src/"目标.md")
        self.assertFalse(self.call("cycle")["complete"])
        self.assertIn("文件已变更",str(self.call("alerts")))

    def test_mission_middle_never_lost(self):
        self.call("config","--mission","甲"*1000+"只接受五点逐次判定。"+"乙"*1000)
        self.assertIn("只接受五点逐次判定",self.begin()["goal"])
        with self.assertRaises(ValueError):
            core.create("next","p","t","new","甲"*2401)

    def test_unconfirmed_baseline_tags_clipping_and_missing_time(self):
        self.append("无时间可考",stamp="not-a-time")
        self.append("来自另外时区",stamp="2026-12-30T03:12:00Z")
        p,t=self.publish()
        self.assertEqual(p["new_evidence_time"]["unknown_time"],1)
        self.assertEqual(p["new_evidence_time"]["last"][11:16],"11:12")
        self.assertEqual(self.call("brief")["new_evidence_time"]["new_records"],0)
