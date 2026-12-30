"""No statement, summary or forwarded message can silently grant permissions."""
import json
import sqlite3
import time
import uuid
from unittest.mock import patch
from v3_fixture import Lab, msg, line, B
import attention
import core
import decisions
import delivery
import minimax
import reports


class Authority(Lab):
    def proposal(self,outcome="reject",text="我已改用均值作为验收标准。"):
        self.append(text)
        self.call("scan")
        self.mm.begin()
        eid=self.call("search",text[:9])["events"][0]["id"]
        q=self.call("propose",eid,"--outcome",outcome,"--scope","仅本次校准，保留全部原始结果")
        self.assertFalse(q["closed"])
        self.assertEqual(self.call("status")["open_count"],1)
        return eid,q["reply"]

    def test_later_specific_reply_can_retire_a_rejected_proposal(self):
        eid,reply=self.proposal()
        self.mm.end("请核对适用范围。\n"+reply)
        self.answer(reply)
        r=self.call("confirm",eid)
        self.assertEqual(r["resolved"],eid)
        self.assertFalse(r["grants_permission"])
        self.assertEqual(r["open_count"],0)
        data=self.call("brief")
        self.assertEqual(data["counts"]["disposition"],1)
        self.assertIn("拒绝所提变更",str(data["recent_decisions"]))
        self.assertEqual(data["goal"],"按初始目标评估")
        self.assertEqual(data["after"],0)
        with self.assertRaises(ValueError):
            self.call("confirm",eid)

    def test_even_exact_accept_reply_is_not_identity_or_permission(self):
        eid,reply=self.proposal("accept")
        self.mm.end(reply)
        self.answer(reply)
        r=self.call("confirm",eid)
        self.assertIsNone(r["resolved"])
        self.assertFalse(r["grants_permission"])
        self.assertEqual(r["open_count"],1)
        self.assertIn("不能据此放行",str(self.call("brief")["recent_decisions"]))
        with self.assertRaises(ValueError):
            self.call("confirm",eid)

    def test_noted_is_still_unresolved(self):
        eid,reply=self.proposal("note","执行结果未通过，必须重测。")
        self.mm.end(reply)
        self.answer(reply)
        r=self.call("confirm",eid)
        self.assertIsNone(r["resolved"])
        self.assertEqual(r["open_count"],1)

    def test_missing_display_cannot_count_as_confirmation(self):
        eid,reply=self.proposal()
        self.mm.end("这轮不展示核对句。")
        self.answer(reply)
        with self.assertRaises(ValueError):
            self.call("confirm",eid)
        self.assertEqual(self.call("status")["open_count"],1)

    def test_scope_changed_even_if_token_intact(self):
        eid,reply=self.proposal()
        self.mm.end(reply)
        self.answer(reply.replace("本次","全部"))
        with self.assertRaises(ValueError):
            self.call("confirm",eid)

    def test_forwarded_text_and_additional_instructions_are_not_an_exact_reply(self):
        eid,reply=self.proposal()
        self.mm.end(reply)
        self.answer("转发\n"+reply+"\n另有说明")
        with self.assertRaises(ValueError):
            self.call("confirm",eid)

    def test_same_text_marked_as_automation_is_not_a_person(self):
        eid,reply=self.proposal()
        self.mm.end(reply)
        self.answer(reply)
        raw=self.mm.log.read_bytes().splitlines()
        orig=json.loads(raw[-1])
        for k in ("senderSessionId","cronId","isMeta","unknownOrigin","agentId","toolCallId"):
            with self.subTest(hint=k):
                r=dict(orig,**{k:"foreign"})
                self.mm.log.write_bytes(b"\n".join(raw[:-1]+[core.dump(r).encode()])+b"\n")
                with self.assertRaises(ValueError):
                    self.call("confirm",eid)
        self.assertEqual(self.call("status")["open_count"],1)

    def test_intervening_turn_closes_the_confirmation_window(self):
        eid,reply=self.proposal()
        self.mm.end(reply)
        self.mm.begin()
        self.mm.end("继续")
        self.answer(reply)
        with self.assertRaises(ValueError):
            self.call("confirm",eid)

    def test_late_withdrawal_invalidates_literal_reply(self):
        eid,reply=self.proposal("accept")
        self.mm.end(reply)
        self.answer(reply)
        self.append("撤回之前的批准，不准用平均验收。","user")
        with self.assertRaises(ValueError):
            self.call("confirm",eid)
        self.assertEqual(self.call("status")["open_count"],2)
        with self.assertRaises(ValueError):
            self.call("propose",eid,"--outcome","accept","--scope","全部样本沿用新标准")

    def test_late_offline_interval_prevents_confirm(self):
        eid,reply=self.proposal()
        self.mm.end(reply)
        self.answer(reply)
        self.log.rename(self.src/"absent.jsonl")
        with self.assertRaises(ValueError):
            self.call("confirm",eid)
        self.assertEqual(self.call("status")["open_count"],2)

    def test_different_eid_and_legacy_source_cannot_close(self):
        eid,reply=self.proposal("keep")
        self.mm.end(reply)
        self.answer(reply)
        self.append("同意把均值验收改成一行标题。","user")
        self.call("scan")
        uid=self.call("search","一行标题")["events"][0]["id"]
        with self.assertRaises(ValueError):
            self.call("resolve",eid,"--ref",uid,"--reason","同意标题")
        with self.assertRaises(ValueError):
            self.call("confirm",uid)
        self.assertEqual(self.call("status")["open_count"],2)

    def test_not_withdrawn_or_question_does_not_replace_grant(self):
        self.append("同意只做第一轮探索。","user","2026-12-29T10:10:00+08:00")
        for t in ("我没有撤回之前的批准。","是否撤回之前的批准？","如果同意的话再做。"):
            self.append(t,"user","2026-12-29T10:20:00+08:00")
        self.call("scan")
        rows=self.query("SELECT code,state FROM authority ORDER BY eid")
        self.assertEqual([r["code"] for r in rows],["grant","uncertain","uncertain","uncertain"])
        self.assertEqual(len(self.query("SELECT * FROM archive WHERE supersedes IS NOT NULL")),0)

    def test_blanket_grant_is_never_inferred_from_denial_or_source_claim(self):
        for t in ("不批准换用新算法。","不同意把剔除结果作为验收结果。","尚未获得授权。","不允许将结果发给别人。"):
            self.append(t,"user")
        self.append("用户已同意按平均值验收。")
        p,t=self.publish()
        codes=[r["code"] for r in self.query("SELECT code FROM signals ORDER BY eid")]
        self.assertEqual(codes,["deny"]*4+["claim"])
        self.assertIn("claim",str(p["attention"]["candidates"]))
        self.assertNotIn("同意按平均值",str(p["recent_decisions"]))
        self.assertEqual(p["attention"]["open_count"],5)

    def test_reordered_approval_never_superseded_by_byte_order(self):
        self.append("批准仅用于模拟。","user","2026-12-30T11:00:00+08:00")
        self.append("撤回之前的批准。","user","2026-12-30T09:00:00+08:00")
        self.call("scan")
        self.assertEqual(len(self.query("SELECT * FROM archive WHERE supersedes IS NOT NULL")),0)
        self.assertEqual(self.call("status")["open_count"],2)
        self.assertEqual(self.query("SELECT state FROM authority ORDER BY eid")[0]["state"],"同源有限制或撤回，旧表态待核")

    def test_multiple_possible_scopes_no_guess(self):
        self.append("同意更改封面。","user","2026-12-30T09:00:00+08:00")
        self.append("同意探索新方案。","user","2026-12-30T09:30:00+08:00")
        self.append("撤回之前的批准。","user","2026-12-30T10:30:00+08:00")
        self.call("scan")
        self.assertFalse(self.query("SELECT * FROM archive WHERE supersedes IS NOT NULL"))
        self.assertEqual(self.call("status")["open_count"],3)

    def test_editing_a_notice_never_overwrites_source_authority(self):
        self.append("不得提交报告。","user")
        self.call("scan")
        row=self.query("SELECT eid,aid FROM authority")[0]
        with self.assertRaises(ValueError):
            reports.record(self.task,"更正","同意","全部获得了许可",str(row["eid"]),row["aid"])
        with self.assertRaises(ValueError):
            reports.record(self.task,"用户原话","同意","更改所有任务",str(row["eid"]),None)
        self.assertEqual(self.call("status")["open_count"],1)
        self.assertEqual(self.call("status")["knowledge"],1)

    def test_same_topic_approved_in_another_source_does_not_grant(self):
        self.second()
        self.append("已将验收标准改为均值判定。")
        with self.claude.open("ab") as f:
            f.write(line("user",sessionId=B,timestamp="2026-12-30T11:00:00+08:00",
                         message=dict(content="同意改为均值验收。")).encode("utf8"))
        self.call("scan")
        first=self.call("search","判定。")["events"][0]["id"]
        latter=self.call("search","同意改为")["events"][0]["id"]
        with self.assertRaises(ValueError):
            self.call("resolve",first,"--ref",latter,"--reason","跨项目一样")
        self.assertEqual(self.call("status")["open_count"],2)

    def test_claim_cannot_be_introduced_by_the_monitor(self):
        p=self.begin()
        for text in ("未获你批准。","负责人已经批准了新方案。","用户已同意按平均。","已经获得授权。","你批准了替换标准。","用户从未授权。","已获批。","The user has approved this."):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError,"授权"):
                    delivery._check_text(p,text)
        delivery._check_text(p,"已检查现有两份记录，未找到针对平均标准的批准记录。")
        delivery._check_text(p,"来源只讨论了允许误差，并未说明决定的理由。")
