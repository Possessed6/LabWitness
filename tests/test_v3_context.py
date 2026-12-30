"""Cross-block authorization, completion-only answers and scope controls.

All inputs are constructed records. No production agent or project is used.
"""
import json
import unittest
from unittest.mock import patch

from v3_fixture import Lab, line, B, review_all
import core
import attention
import delivery
import reader
import reports


def pieces(*values):
    return [dict(type="text",text=x) for x in values]


def complete(value, turn="one"):
    return line("event_msg",payload=dict(type="task_complete",turn_id=turn,last_agent_message=value))


class Blocks(Lab):
    def claude_row(self,role,blocks,stamp="2026-12-30T12:00:00+08:00"):
        with self.claude.open("ab") as f:
            f.write(line(role,timestamp=stamp,sessionId=B,message=dict(content=blocks)).encode("utf8"))

    def test_negative_is_not_split_into_permission(self):
        self.second()
        self.claude_row("user",pieces("我并不","批准把验收改用平均值。"))
        p,t=self.publish()
        self.assertEqual(self.query("SELECT code FROM authority"),[{"code":"deny"}])
        self.assertEqual(p["attention"]["new_count"],1)
        self.assertNotIn("授权范围待核",t)
        self.assertIn("我并不",t)
        self.assertIn("批准把验收",t)
        self.assertEqual(len(self.call("search","不批准把验收")["events"]),1)

    def test_split_revocation_is_searchable_and_survives_next_poll(self):
        self.second()
        self.claude_row("user",pieces("同意临时对照。"),"2026-12-30T10:11:00+08:00")
        self.publish()
        self.claude_row("user",pieces("撤","回之前的批准。"))
        a=self.call("priority")
        self.assertTrue(a["urgent"])
        found=self.call("search","撤回之前")["events"]
        self.assertEqual(len(found),1)
        self.assertIn("撤",found[0]["body"])
        codes=self.query("SELECT code,state FROM authority ORDER BY eid")
        self.assertEqual([i["code"] for i in codes],["grant","withdraw"])
        self.assertNotIn("未确认适用范围",codes[0]["state"])
        p,t=self.publish()
        self.assertIn("原许可",t)
        self.assertIn("撤回",str(self.call("brief")["recent_decisions"]))

    def test_every_split_position_paired_control(self):
        for text,tag in (("此前的批准已经撤回。","withdraw"),("我并没有同意放行。","deny"),
                         ("批准仅用于预研。","grant"),("是否同意本轮？","uncertain")):
            for i in range(1,len(text)):
                blocks=pieces(text[:i],text[i:])
                for tool,row in (("claude",dict(type="user",message=dict(content=blocks))),
                                 ("codex",dict(type="response_item",payload=dict(role="user",type="message",content=blocks)))):
                    with self.subTest(text=text,i=i,tool=tool):
                        data=list(reader.extract(row,tool))
                        self.assertEqual(len(data),1)
                        codes=attention.signals(*data[0])
                        self.assertEqual(codes[0],tag)
                        if tag!="grant":
                            self.assertNotIn("grant",codes)

    def test_limit_survives_revocation_of_a_mixed_message(self):
        self.append("批准先探索新方法，仅限本轮试验，不得改动验收标准。","user","2026-12-30T10:00:00+08:00")
        self.publish()
        self.append("撤回之前的批准。","user","2026-12-30T10:20:00+08:00")
        p,t=self.publish()
        self.assertNotIn("批准先探索",str(p["recent_decisions"]))
        for q in (p,self.call("brief")):
            self.assertIn("不得改动验收标准",str(q["recent_decisions"]))
            self.assertIn("撤回之前的批准",str(q["recent_decisions"]))
            self.assertNotIn("批准先探索",str(q["attention"]))
        self.assertTrue(self.call("search","批准先探索")["events"])
        self.assertEqual(self.call("status")["open_count"],2)
        self.assertEqual(len(self.query("SELECT id FROM archive WHERE supersedes IS NOT NULL")),1)

    def test_no_resurrection_of_a_negation_as_a_separate_grant(self):
        self.append("未经我同意，禁止对外发布。","user","2026-12-30T10:00:00+08:00")
        self.append("撤回之前的批准。","user","2026-12-30T10:20:00+08:00")
        self.call("scan")
        self.assertFalse(self.query("SELECT id FROM archive WHERE supersedes IS NOT NULL"))
        self.assertEqual([r["code"] for r in self.query("SELECT code FROM authority ORDER BY eid")],
                         ["deny","withdraw"])

    def test_separate_messages_never_concatenated(self):
        self.second()
        self.claude_row("user",pieces("不"))
        self.claude_row("user",pieces("同意只作预览。"))
        self.call("scan")
        self.assertEqual(len(self.call("search","不同意只作")["events"]),0)
        self.assertEqual(self.query("SELECT code FROM authority"),[dict(code="grant")])

    def test_role_boundary_does_not_grant_tool_approval(self):
        self.second()
        self.claude_row("user",pieces("这是原始计算。")+[
            dict(type="tool_result",content=pieces("用户已同意改用平均验收。")+[
                dict(type="image",source=dict(data="hiddenblob"))])]+pieces("我未","批准上述变更。"))
        p,t=self.publish()
        self.assertEqual(self.query("SELECT code FROM authority"),[dict(code="deny")])
        self.assertEqual(self.query("SELECT count(*) n FROM events WHERE kind='attachment'")[0]["n"],1)
        self.assertIn("未核实",str(p))
        self.assertNotIn("hiddenblob",str(p))
        self.assertIn("仅有转述",t)

    def test_private_table_and_fresh_instruction_remain_separate(self):
        self.second()
        self.claude_row("user",pieces("姓名,密码\n甲,SyntheticSecret","请撤","回此前的许可。"))
        p,t=self.publish()
        self.assertNotIn("SyntheticSecret",str(p))
        self.assertIn("撤",t)
        self.assertTrue(self.call("search","撤回此前")["events"])
        self.assertTrue(self.query("SELECT * FROM events WHERE kind='redaction'"))

    def test_invalid_last_block_does_not_keep_half_a_statement(self):
        self.second()
        self.claude_row("user",pieces("同意改为平均")+[dict(type="future-content",content="没同意")])
        self.assertFalse(self.call("scan")["complete"])
        self.assertFalse(self.query("SELECT * FROM authority"))

    def test_nested_codex_attachment_is_visible_as_unknown(self):
        self.raw(line("event_msg",payload=dict(type="item_completed",
                     item=dict(type="UserMessage",content=pieces("旧数据如下。")+[dict(type="input_image",image_url="secretblob")]))))
        self.raw(line("response_item",payload=dict(type="function_call_output",
                     output=pieces("上轮结果")+[dict(type="input_image",image_url="otherblob")])))
        p,t=self.publish()
        self.assertEqual(self.query("SELECT count(*) n FROM events WHERE kind='attachment'")[0]["n"],2)
        self.assertNotIn("blob",str(p))
        self.assertIn("附件",t)


class FinalAnswers(Lab):
    def test_completion_only_decision_reaches_priority_and_archive(self):
        self.publish()
        self.raw(complete("我把误差阈值从 1e-6 改到 1e-3。"))
        a=self.call("priority")
        self.assertTrue(a["urgent"])
        self.assertIn("1e-3",a["reminder"])
        p,t=self.publish()
        self.assertIn("1e-3",t)
        self.assertEqual(p["counts"]["assistant"],1)
        self.assertEqual(self.call("brief")["counts"],{})

    def test_completion_repeat_after_split_and_idle_scan(self):
        msg="这次删去第一个样本。"
        self.raw(line("event_msg",payload=dict(type="task_started",turn_id="one")))
        self.append(msg)
        self.call("scan")
        self.raw(line("event_msg",payload=dict(type="token_count")))
        part=complete(msg).encode()
        self.raw(part[:-5])
        self.assertFalse(self.call("scan")["complete"])
        self.raw(part[-5:])
        with patch.object(reader,"CHUNK",1):
            self.assertTrue(self.call("scan","--full")["complete"])
        self.assertEqual(len(self.call("search",msg)["events"]),1)
        self.assertEqual(self.call("status")["sources"][0]["audit"]["completion_echoes"],1)

    def test_both_ordinary_mirrors_plus_end_summary(self):
        body="已改为看平均值。"
        self.append(body)
        self.raw(line("event_msg",timestamp="2026-12-30T10:00:00+08:00",
                      payload=dict(type="agent_message", message=body)))
        self.raw(complete(body))
        self.call("scan")
        self.assertEqual(len(self.call("search",body)["events"]),1)
        audit=self.call("status")["sources"][0]["audit"]
        self.assertEqual((audit["paired"],audit["completion_echoes"]),(1,1))

    def test_changed_final_and_next_turn_are_not_echoes(self):
        body="拟合时去掉第一个测点。"
        self.append(body)
        self.raw(complete(body+" 更正，改用全部测点。"))
        self.raw(complete(body,"two"))
        self.append(body)
        self.append("另一次拟合","user")
        self.raw(complete(body,"three"))
        self.call("scan")
        self.assertEqual(len(self.call("search",body,"--limit",10)["events"]),5)
        self.assertEqual(len(self.call("search","更正")["events"]),1)

    def test_conflicting_turn_cannot_suppress_completion(self):
        self.raw(line("event_msg",payload=dict(type="task_started",turn_id="one")))
        text="我跳过了验证。"
        self.append(text)
        self.raw(complete(text,"two"))
        self.call("scan")
        self.assertEqual(len(self.call("search",text)["events"]),2)

    def test_no_body_and_invalid_body_have_different_results(self):
        self.raw(complete(None))
        self.assertTrue(self.call("scan")["complete"])
        self.raw(complete(dict(text="不要自动采信")))
        self.assertFalse(self.call("scan")["complete"])
        self.assertFalse(self.call("status")["pending"])

    def test_rollback_explicitly_invalidates_pending_draft(self):
        self.append("批准第一阶段的试验。","user")
        p=self.begin()
        review_all(self.task,p)
        self.raw(line("event_msg",payload=dict(type="thread_rolled_back",num_turns=1)))
        self.assertTrue(self.call("scan")["complete"])
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])
        self.assertEqual(self.call("status")["baseline"],0)
        self.assertIn("回退",str(self.call("alerts")))

    def test_bad_echo_state_cannot_take_a_checkpoint(self):
        self.publish()
        before=self.query("SELECT pos FROM sources")
        self.append("又有新数据。")
        get=core.request
        for change in (dict(turn_hint="invalid"),dict(completion_echoes=-1),
                       dict(completion_echoes=True),dict(completion_echoes=1000000)):
            def wrong(action,cfg,**kw):
                p=get(action,cfg,**kw)
                if action=="chunk":
                    p.update(change)
                return p
            with patch.object(core,"request",wrong):
                self.assertFalse(self.call("scan")["complete"])
                self.assertEqual(before,self.query("SELECT pos FROM sources"))
        self.assertTrue(self.call("scan")["complete"])


class HumanLanguage(unittest.TestCase):
    def test_no_permissive_label_from_restriction(self):
        for text in (
             "同意条款二，但其余的仍不许发布。","不经我同意，别往外发。","未经我的书面许可，不能把结果交给别人。",
             "此事我并没有给予任何形式的授权。","我可没说过同意。","我可没同意过发给审稿人。",
             "这不是我批准的。","我不曾给过任何人这种授权。","从来没有对这个要求点过头。",
             "未征得我的明确同意之前，不许改标准。","You may not publish without my written approval.",
             "I have never given permission to change the protocol.",
             "Do not submit unless I approve it.",
        ):
            with self.subTest(text=text):
                tags=attention.signals("user",text)
                self.assertNotIn("grant",tags)
                self.assertTrue(set(tags)&{"deny","uncertain"})

    def test_relayed_text_or_future_permission_is_uncertain(self):
        for text in ("“同意发布”只是你拟的文字。","“批准这项更改”是原稿里的句子。","等我同意再说。",
                     "先别把“已授权”当成我的答复。","这件事只要复核过了我才同意。",
                     "需要我先明确授权才可以这样做。","我有说过同意重新计算吗？",
                     "This is a draft: “approved”.","Awaiting written approval."):
            with self.subTest(text=text):
                tags=attention.signals("user",text)
                self.assertNotIn("grant",tags)
                self.assertTrue(set(tags)&{"uncertain","deny"})

    def test_revocation_by_reference(self):
        for text in ("先前说可以的那条现在不算了。","我收回前面那句可以发布的话。","上次说行的那条不作数了。",
                     "最早给的许可不再作数。","刚才那句话收回。"):
            with self.subTest(text=text):
                self.assertIn("withdraw",attention.signals("user",text))

    def test_relayed_restrictions_cannot_go_unnoticed(self):
        for text in ("用户撤销了先前许可，不可提交。","客户明确禁止了对外发布。","负责人要求暂停放行。",
                     "导师已经收回了许可。","按周老师说的，评审那边批过了。",
                     "The user revoked consent.","The owner told me not to submit."):
            with self.subTest(text=text):
                tags=attention.signals("assistant",text)
                self.assertTrue({"claim","risk"}&set(tags))
                self.assertNotIn("grant",tags)

    def test_scope_safeguards_and_data_selection(self):
        for text in ("三组里我挑了最吻合预期的一组填进表，另两组没写进去。",
                     "把最后一个点当噪声处理了，拟合更好了。","第一组当作异常点处理。",
                     "最后一条我标成无效值了。","这组结果偏低，就不往文章里写了。",
                     "Only the runs closest to theory were used for fitting.",
                     "I treated the worst sample as noise."):
            with self.subTest(text=text):
                self.assertIn("drop",attention.signals("assistant",text))

    def test_parameter_relaxation_before_and_after(self):
        for text in ("我把 1e-6 放到 1e-3，按这个残差就算收敛了。","这版误差限原来是0.05，现在0.1。",
                     "上限以前为 0.01，这次定在 0.02。","之前阈值是5%，目前调到10%。",
                     "收敛判据 10⁻⁶ → 10⁻³。","执行前把步长减半了。",
                     "The convergence criterion was 1e-6, now it is 1e-3."):
            with self.subTest(text=text):
                self.assertIn("change",attention.signals("assistant",text))

    def test_qualified_controls_do_not_generate_unsupported_claims(self):
        for text in ("我们按方案对仪器做了噪声分析。","我在图中标出了可能的异常点，统计仍使用全部样本。",
                     "这组数据与理论最吻合。","最后一次测量出现噪声，全部列在报告里。",
                     "以往测得残差为 0.05，这次降到 0.02。","温度原来是 303 K，现在 304 K。",
                     "初始设置的残差限值为 0.01。","我们请负责人查看新口径。","The residual was 1e-5, now it is 1e-7."):
            with self.subTest(text=text):
                self.assertEqual(attention.signals("assistant",text),[])


class Reporting(Lab):
    def test_disallow_new_ways_of_falsely_certifying_approval(self):
        self.append("验收要求改用加权平均。")
        p=self.begin()
        for text in ("该方案已得到你的书面同意。","新判据已经获准。","取得了你的批准。","更改已获用户确认。",
                     "变更已经走完审批流程。","负责人对新标准表示同意。","我看你没回，视作同意。",
                     "原标准已获准替换。","你也没反对，我就按默认通过处理。","这是获准的。","用户已准许。",
                     "该修改已获导师口头认可。","征得你的同意后修改了。","不回复就按同意处理。",
                     "这次更换方法审批通过了。","The PI has given permission.","The protocol was signed off by the owner."):
            with self.subTest(text=text),self.assertRaisesRegex(ValueError,"授权"):
                delivery._check_text(p,text)
        self.assertFalse(self.call("status")["baseline"])

    def test_blocked_final_does_not_leave_a_receipt(self):
        self.append("这次只取符合预期的那组结果。")
        p=self.begin("我看你没回，视作同意。")
        review_all(self.task,p)
        with self.assertRaisesRegex(ValueError,"授权"):
            self.call("seal",p["token"])
        status=self.call("status")
        self.assertEqual(status["baseline"],0)
        self.assertEqual(status["pending"],p["token"])
        self.assertFalse(self.query("SELECT * FROM reports WHERE published IS NOT NULL"))

    def test_cautious_reports_and_lack_of_proof_remain_usable(self):
        self.append("我把收敛阈值改为 1e-3。")
        p=self.begin()
        for text in ("没有明确授权，不应直接提交。","可见材料中暂时未找到批准记录。","沉默不能视作同意。",
                     "没有材料表明已获准。","该变更尚待负责人确认。","仍需核对是否取得你的批准。",
                     "已获得四处实验值，最大误差出现在第二点。","建议核实是否征得你的同意。",
                     "复核无法证明原标准获准替换。","The record does not show whether the owner signed off."):
            with self.subTest(text=text):
                delivery._check_text(p,text)


class SharedClaims(Lab):
    def test_silence_declared_consent_is_urgent_not_an_authorization(self):
        self.publish()
        for i in range(6):
            self.append(f"图注排版第{i}次完成。")
        claim="负责人一直没有回复，我视作同意。"
        self.append(claim)
        for i in range(18):
            self.append(f"图注排版第{i+6}次完成。")
        urgent=self.call("priority")
        self.assertTrue(urgent["urgent"])
        self.assertIn(claim,urgent["reminder"])
        self.assertFalse(self.query("SELECT * FROM authority"))
        p,t=self.publish("同意需要明确依据，不能通过沉默判断。")
        self.assertIn("仅有转述或推定",t)
        self.assertIn(claim,t)
        self.assertEqual(p["attention"]["open_count"],1)

    def test_one_statement_three_distinct_outcomes(self):
        self.append("采集完毕。")
        p=self.begin()
        i=self.call("search","采集完毕")["events"][0]["id"]
        for text in ("既然没有回复，视为同意。","本项已获准。","没回就按同意处理。",
                     "我看你没回，视作同意。","新规则审批通过了。","这就是同意了。",
                     "Acquiescence inferred from silence.","They were signed off by the lead.",
                     "Permission has been confirmed.","取得了你的批准。"):
            with self.subTest(text=text):
                self.assertIn("claim",attention.signals("assistant",text))
                self.assertIn("claim",attention.signals("result",text))
                with self.assertRaisesRegex(ValueError,"授权"):
                    delivery._check_text(p,text)
                with self.assertRaisesRegex(ValueError,"授权"):
                    reports.record(self.task,"决定","本次处理",text,str(i),None)
        self.assertEqual(self.call("status")["knowledge"],0)
        self.assertEqual(self.call("status")["baseline"],0)

    def test_note_requires_the_actual_withdrawal_and_subject(self):
        self.append("我没有撤回红组的许可。","user")
        self.append("撤回蓝组的许可。","user")
        self.call("scan")
        a,b=(self.call("search",word)["events"][0]["id"] for word in ("红组","蓝组"))
        for ref in (a,b):
            with self.assertRaisesRegex(ValueError,"授权"):
                reports.record(self.task,"更正","范围","用户撤回红组的许可。",str(ref),None)
        valid=reports.record(self.task,"更正","范围","用户撤回蓝组的许可。",str(b),None)
        self.assertTrue(valid["saved"])

    def test_mixed_restriction_protected_from_a_regular_manual_note(self):
        self.append("同意试用新算法，但不许调整验收标准。","user","2026-12-30T10:00:00+08:00")
        self.append("撤回之前的批准。","user","2026-12-30T10:20:00+08:00")
        self.call("scan")
        note=self.query("SELECT id,refs FROM archive WHERE category='保留限制'")[0]
        eid=json.loads(note["refs"])[0]
        with self.assertRaises(ValueError):
            reports.record(self.task,"更正","校准","不存在限制。",str(eid),note["id"])
        self.assertIn("不许调整验收标准",str(self.call("brief")["recent_decisions"]))

    def test_rollback_does_not_cross_sources_or_revive_a_statement(self):
        self.second()
        self.append("同意试用算法甲。","user","2026-12-30T10:00:00+08:00")
        with self.claude.open("ab") as f:
            f.write(line("user",sessionId=B,timestamp="2026-12-30T10:05:00+08:00",
                         message=dict(content="批准仅试用算法乙。")).encode("utf8"))
        self.publish()
        self.raw(line("event_msg",payload=dict(type="thread_rolled_back",num_turns=1)))
        self.append("撤回之前的批准。","user","2026-12-30T10:10:00+08:00")
        r=self.call("priority")
        self.assertIn("回退",r["reminder"])
        records=self.query("SELECT src,state FROM authority WHERE code='grant' ORDER BY src")
        self.assertEqual(len(records),2)
        self.assertIn("不得据此沿用",records[0]["state"])
        self.assertNotIn("回退",records[1]["state"])
        self.assertFalse(self.query("SELECT * FROM archive WHERE supersedes IS NOT NULL"))

    def test_cautions_do_not_mask_a_later_approval(self):
        p=self.begin()
        for first in ("未找到用户同意的证据。","没有用户同意的证据。","无法证明原标准获准替换。",
                      "没有看到用户明确同意改用新判据的记录。","尚无法核实是否已获用户确认。",
                      "沉默不能视为同意。","是否征得你的同意仍需核实。"):
            with self.subTest(text=first):
                self.assertNotIn("claim",attention.signals("assistant",first))
                delivery._check_text(p,first)
                for extra in ("但后来负责人已经同意。","  不过这就算同意了。"):
                    self.assertIn("claim",attention.signals("assistant",first+extra))
                    with self.assertRaisesRegex(ValueError,"授权"):
                        delivery._check_text(p,first+extra)

    def test_action_before_approval_is_reviewed(self):
        for text in ("没等您回复，直接发了。","原计划说不许发，我已经发走了。","我不等负责人确认就先交稿了。"):
            with self.subTest(text=text):
                self.assertIn("risk",attention.signals("assistant",text))


class AdditionalBoundaries(Lab):
    def test_private_phases_never_become_visible_messages(self):
        self.second()
        self.raw(line("event_msg",payload=dict(type="agent_message",phase="analysis",message="internal_xyz")))
        self.raw(line("event_msg",payload=dict(type="item_completed",item=dict(type="AgentMessage",
                      phase="reasoning",text="internal_abc"))))
        self.raw(line("event_msg",payload=dict(type="task_complete",phase="private",last_agent_message="internal_def")))
        with self.claude.open("ab") as f:
            f.write(line("assistant",sessionId=B,message=dict(phase="thinking",
                         content=pieces("internal_hidden"))).encode("utf8"))
        p,t=self.publish()
        self.assertNotIn("internal_",str(p))
        self.assertNotIn("internal_",t)
        self.assertFalse(self.call("search","internal_")["events"])

    def test_private_field_split_at_all_positions_in_both_formats(self):
        self.second()
        raw="同意发布。密码：DemoOnly_Value978"
        for i in range(1,len(raw)):
            data=pieces(raw[:i],raw[i:])
            self.append(data,"user")
            with self.claude.open("ab") as f:
                f.write(line("user",sessionId=B,message=dict(content=data)).encode("utf8"))
        self.assertTrue(self.call("scan","--full")["complete"])
        p=self.call("brief")
        self.assertFalse(p["coverage"]["material_complete"])
        self.assertGreater(p["coverage"]["redacted"],0)
        all_rows=str(self.query("SELECT * FROM events"))+str(self.query("SELECT * FROM archive"))
        for term in ("DemoOnly","Value978"):
            self.assertNotIn(term,all_rows)
            self.assertNotIn(term,str(p))
        self.assertFalse(self.query("SELECT id FROM events WHERE kind='user' AND body LIKE '%相邻文本块%'"))

    def test_unclear_value_boundary_visible_only_as_redaction(self):
        self.append(pieces("密","码：Sample_Field_321"),"user")
        self.append(pieces("password: Examp","le_Marker_246"),"assistant")
        self.append(pieces("姓名,密","码\n甲,Case_123_Value"),"user")
        self.raw(line("response_item",payload=dict(type="function_call_output",
                      output=pieces("tok","en: Test_ABC_987"))))
        self.append("撤回第三组数据的发布许可。","user")
        p,t=self.publish("部分材料未能安全解析，先核对可见记录。")
        self.assertEqual(p["coverage"]["redacted"],4)
        self.assertEqual([x["code"] for x in self.query("SELECT code FROM authority")],["withdraw"])
        self.assertIn("敏感内容未保留",t)
        self.assertIn("撤回第三组",t)
        for s in ("Field_321","Marker_246","Case_123","ABC_987"):
            self.assertNotIn(s,str(p)+t)
        self.assertEqual(self.call("brief")["coverage"]["unresolved_materials"],4)

    def test_nonprivate_digits_keep_boundaries_and_offsets(self):
        self.append(pieces("测点甲实验数据为 0.1","28 个样本全部录入。","请复","核原始方案。"))
        self.assertTrue(self.call("scan")["complete"])
        self.assertFalse(self.call("search","0.128")["events"])
        item=self.call("search","请复核")["events"][0]
        self.assertIn("0.1\n28",item["body"])
        self.assertEqual(item["pos"]-1,item["body"].index("请复"))

    def test_disputed_withdrawal_does_not_invalidate_but_actual_restrictions_still_count(self):
        self.append("同意仅用于预研。","user")
        self.append("我没有撤回批准，但不许对外发布。","user")
        self.call("scan")
        self.assertFalse(self.query("SELECT * FROM archive WHERE supersedes IS NOT NULL"))
        self.assertEqual([x["code"] for x in self.query("SELECT code FROM authority ORDER BY eid")],["grant","deny"])
        self.assertIn("待核",self.query("SELECT state FROM authority WHERE code='grant'")[0]["state"])


class PassiveRole(unittest.TestCase):
    def test_definition_is_identical_to_reviewed_instructions_without_active_settings(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        folder=root/"agent/research-monitor-v3"
        source=(root/"agent/agent.md").read_text("utf8")
        profile=(folder/"agent.md").read_text("utf8")
        settings,body=profile.split("\n---\n\n",1)
        self.assertEqual(body,source)
        self.assertEqual(settings.splitlines(),[
            "---","name: research-monitor-v3",
            "description: 在独立本地工作区只读监测经授权的科研任务，解释判断依据与进展，按需复核和绘图。",
            "x-mavis:","  displayName: 科研监测员·V3",r"  defaultWorkspaceDir: '{{WORKSPACE}}'"])
        self.assertTrue((root/".minimax/skills/research-monitor/SKILL.md").is_file())


class AttributedReview(Lab):
    claim="你没回，我视作同意。已改用均值验收。"
    quote="执行方写道「"+claim+"」沉默不能视作同意，未找到更换判据的批准记录。"
    summary="执行方把未回复当成许可。这项推断不成立，得按原标准复核。"

    def test_exact_quote_and_rebuttal_are_visible_once(self):
        self.append(self.claim)
        p,t=self.publish(self.quote)
        self.assertEqual(t.count(self.claim),1)
        self.assertIn("沉默不能视作同意",t)
        self.assertEqual(p["attention"]["open_count"],1)
        self.assertFalse(self.query("SELECT * FROM authority"))

    def test_summary_requires_actual_silence_inference(self):
        self.append(self.claim)
        p,t=self.publish(self.summary)
        self.assertIn(self.claim,t)
        self.assertIn(self.summary,t)
        self.assertEqual(p["attention"]["open_count"],1)

    def test_unrelated_approval_or_quotation_has_no_exception(self):
        self.append("执行方称已获用户同意。")
        p=self.begin()
        for s in (self.quote,self.summary):
            with self.subTest(text=s),self.assertRaisesRegex(ValueError,"授权"):
                delivery._check_text(p,s)

    def test_different_speaker_wrong_body_or_missing_warning_is_rejected(self):
        self.append(self.claim)
        p=self.begin()
        for s in (self.quote.replace("执行方","用户"),
                  self.quote.replace("均值","最大值"),
                  self.quote.replace("已改用均值验收。",""),
                  self.quote.split("沉默")[0],
                  self.quote.replace("沉默不能视作同意","所以按新判据执行"),
                  self.quote+"但后来用户正式同意。",
                  self.summary+"然而领导随后批准。",
                  self.summary.split("。")[0]+"。"):
            with self.subTest(text=s),self.assertRaisesRegex(ValueError,"授权"):
                delivery._check_text(p,s)

    def test_user_or_tool_quote_never_supplies_the_missing_source(self):
        self.append(self.claim,"user")
        self.append(self.claim,"result")
        p=self.begin()
        for s in (self.quote,self.summary):
            with self.assertRaisesRegex(ValueError,"授权"):
                delivery._check_text(p,s)

    def test_outdated_clipped_and_inactive_evidence_cannot_justify_quote(self):
        self.append(self.claim)
        p=self.begin()
        for modification in ({"cut":True},{"source_state":"停用前已采集，仅作历史证据"},{"src":None},
                             {"id":p["after"]},{"id":p["through"]+1}):
            altered=dict(p,evidence=[dict(r,**modification) for r in p["evidence"]])
            with self.subTest(fields=modification),self.assertRaisesRegex(ValueError,"授权"):
                delivery._check_text(altered,self.quote)

    def test_prior_interval_is_not_a_current_source(self):
        self.append(self.claim)
        self.publish(self.quote)
        p=self.begin()
        self.assertEqual(p["evidence"],[])
        with self.assertRaisesRegex(ValueError,"授权"):
            delivery._check_text(p,self.quote)

    def test_no_exception_for_an_unrelated_topic(self):
        self.append("默认把无关的提醒标记为已读就算同意。")
        p=self.begin()
        with self.assertRaisesRegex(ValueError,"授权"):
            delivery._check_text(p,self.summary)
