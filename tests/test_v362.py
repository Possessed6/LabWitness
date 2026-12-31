"""Late ordinary appends defer to the next round; physics-first brief guidance."""
from v3_fixture import Lab
import briefing
import core
import delivery
import reports


class CutoffDeferral(Lab):
    def test_cautious_release_wording_with_late_appends_seals(self):
        text = "参数仍不宜发布，哪套网格更接近实测仍未定。"
        p = self.begin(text)
        self.append("第 15 组对照算例还在推进。")
        self.append("补充说明随后整理。", "user")
        body = self.call("seal", p["token"])["final_text"]
        self.assertIn("留待下轮", body)
        self.assertIn(text, body)
        self.assertEqual(self.call("status")["baseline"], p["after"])
        self.mm.end(body)
        delivery.reconcile(self.task)
        q = self.begin()
        self.assertEqual(q["after"], p["through"])
        self.assertEqual(q["counts"].get("user", 0) + q["counts"].get("assistant", 0), 2)

    def test_advice_on_release_wording_with_late_appends_seals(self):
        text = "建议完成完整数值筛查后再决定是否交付，无需你现在确认。"
        p = self.begin(text)
        self.append("新一轮计算仍在继续。")
        body = self.call("seal", p["token"])["final_text"]
        self.assertIn("留待下轮", body)
        self.assertEqual(self.call("status")["baseline"], p["after"])

    def test_affirmative_wording_with_ordinary_append_also_defers(self):
        p = self.begin("按现有数据，参数可以验收。")
        self.append("第三组网格加密计算又推进了一步。")
        body = self.call("seal", p["token"])["final_text"]
        self.assertIn("留待下轮", body)
        self.assertEqual(self.call("status")["baseline"], p["after"])

    def test_withdrawal_after_cutoff_still_blocks(self):
        p = self.begin("参数仍不宜发布。")
        self.append("撤回之前允许调整验收标准的许可。", "user")
        with self.assertRaises(ValueError):
            self.call("seal", p["token"])
        self.assertFalse(self.call("status")["sealed"])
        self.assertEqual(self.call("status")["baseline"], p["after"])

    def test_truncated_append_after_cutoff_still_blocks(self):
        p = self.begin("参数仍不宜发布。")
        self.raw('{"type":"response_item"')
        with self.assertRaises(ValueError):
            self.call("seal", p["token"])
        self.assertFalse(self.call("status")["sealed"])


class PhysicsReaderStyle(Lab):
    def spec(self):
        return {"briefing": briefing.plan(core.STYLE, False, True, None,
                                          "2026-05-02T10:13:00+08:00", "off", True)}

    def test_legacy_style_adopts_physics_reader_guidance(self):
        with core.connection(self.task, True) as (db, d):
            (d / "style.md").write_text(core.LEGACY_STYLE, encoding="utf-8")
        self.assertTrue(core.scan(self.task)["complete"])
        packet = reports.brief(self.task)
        self.assertFalse(packet["briefing"]["custom"])
        self.assertEqual(packet["style"], core.STYLE)
        guidance = packet["briefing"]["guidance"]
        for word in ("懂物理", "不熟", "算法", "代码", "一两"):
            self.assertIn(word, guidance)
        self.assertIn("懂物理", packet["briefing"]["language"])

    def test_dense_number_sentence_rejected_then_rewritten(self):
        dense = ("本轮进展及其意义\n"
                 "固定两种外板只改动量格式时，压降差缩小 421 和 414 Pa，"
                 "剔除异常时刻后仍为 441 和 426 Pa，只改外板仅 2 和 8 Pa。")
        text = example_text().replace(
            "本轮进展及其意义\n上次只知道读数偏高。这次复测后偏差仍在，偶然读错的可能性降低。",
            dense)
        with self.assertRaisesRegex(ValueError, "数字"):
            briefing.validate(self.spec(), text)
        clear = text.replace(dense.split("\n")[1],
                             "调整壁面处理方式后，两组平行算例的压差都缩小了约 420 Pa；"
                             "只改外壳形状几乎不影响这个结果。")
        briefing.validate(self.spec(), clear)

    def test_custom_template_keeps_own_style(self):
        text = example_text("两组压差缩小 421 和 414 Pa，剔除后仍为 441 和 426 Pa，另两组为 2 和 8 Pa。")
        p = {"briefing": briefing.plan("按项目原有简短格式写", False, True, None,
                                       "2026-05-02T10:13:00+08:00", "off", True)}
        briefing.validate(p, text)


def example_text(lead="本轮仍缺独立校准数据，暂时不能确定偏差的来源。"):
    return lead + """

总目标
区分样品真实变化和测量仪器的漂移。

总体进度
基线测量已经结束，尚缺第二组校准记录。

本轮进展及其意义
上次只知道读数偏高。这次复测后偏差仍在，偶然读错的可能性降低。

当前工作与 AI 的关键决策
选择与归属　AI 自主选择先复测基准样品。
执行方理由　未说明。
影响与代价　相较直接增加样本，复测能检查重复性，但会推迟下一轮取样。

风险与独立判断
核对依据　已对照两次读数，未检查仪器附件。
独立判断　复测一致仍不能排除系统误差，许可范围需另核。

下一步与是否需要你介入
先补齐独立校准记录，目前无需你介入。"""
