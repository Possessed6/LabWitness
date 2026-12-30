"""Only synthetic wording and temporary monitoring replicas."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import test_v35
from brief_fixture import example
from v3_fixture import review_all, msg
import briefing
import core
import delivery
import onboard
import reports
import scope_check


def packet(**overrides):
    stamp="2026-05-02T10:13:00+08:00"
    data=dict(title="测量复核",generated=stamp,coverage={},attention={},
              briefing=briefing.plan(core.STYLE,False,True,None,stamp,"off",True))
    data.update(overrides)
    return data


class ResearchBrief(unittest.TestCase):
    def test_codes(self):
        for code in ("Z27","Ｔ９","Z\u200b27","Z**27**","RX‑82B","31U6","C导热","B 版","方案W",
                     "第32、33行","工况7","证据号 239","case-foo","exp_result","x.csv","a31d057bf073",
                     "watch-abcdef","/home/user","D:\\run","B与C"):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError,"代号"):
                briefing.validate(packet(),example()+"待核"+code+"。")

    def test_science(self):
        for term in ("100 μm","2.3 MW/m²","4.6×10⁻⁶ kg","H₂O、N₂、O₂、CO2","NaCl","SiO₂","x/D=3",
                     "30 m³","CFD 模拟","0.34%","Δq","1.4e-5","3 μs","100 kPa","R²"):
            with self.subTest(term=term):
                self.assertFalse(briefing.opaque(term))

    def test_final_check_includes_correction(self):
        with self.assertRaisesRegex(ValueError,"代号"):
            briefing.render(packet(last_incident={"correction":"旧记录 Z27"}),example())

    def test_heading_fallback(self):
        for title in ("试样 Z27","Z27","\n旧记录\n新内容","<media>","/data/x"):
            self.assertTrue(briefing.render(packet(title=title),example()).startswith("【科研进展】"))

    def test_no_log_flood(self):
        data=dict(new_count=9000,new_by_type={"deny":1,"drop":3,"risk":8996},
                  candidates=[{"body":"私密内部批号 Z27"}])
        result=briefing.render(packet(attention=data),example())
        self.assertIn("限制条件",result)
        self.assertNotIn("Z27",result)
        self.assertNotIn("9000",result)
        self.assertLess(len(result)-len(example()),150)

    def test_reject_empty_sections(self):
        for key in briefing.HEADINGS+briefing.DECISION+("核对依据","独立判断","你介入。"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                briefing.validate(packet(),example().replace(key,""))
        with self.assertRaises(ValueError):
            briefing.validate(packet(),example().split("\n",1)[1])

    def test_secondary_warning(self):
        data=dict(new_by_type={"grant":1},topics=["grant","withdraw","deny"])
        self.assertIn("许可撤回",briefing.render(packet(attention=data),example()))

    def test_no_new_decision(self):
        text=example()
        text=text[:text.index("选择与归属")]+"本轮未见新决策，沿用原方案。\n"+text[text.index("风险与"):]
        briefing.validate(packet(),text)

    def test_after_quiet(self):
        for before,after,quiet,expected in (("00:40","10:30","01:00-09:00",True),
                ("09:00","11:00","01:00-09:00",False),("00:40","10:30","off",False),
                ("00:40","10:30","22:00-08:00",True),("00:40","08:59","01:00-09:00",False)):
            prefix="2026-05-02T"
            p=briefing.plan(core.STYLE,False,True,prefix+before,prefix+after,quiet,True)
            self.assertEqual(p["mode"]=="静默后首报",expected)

    def test_quiet(self):
        p=packet(briefing=briefing.plan(core.STYLE,False,False,None,"","off",True))
        self.assertIn("短报",p["briefing"]["mode"])
        briefing.render(p,"本轮检查成功，未见新消息，无法判断实验是否仍在进行。")
        with self.assertRaises(ValueError):
            briefing.render(p,"目前正常。")

    def test_custom(self):
        p=packet(briefing=briefing.plan("只写一句",False,True,None,"","off",True))
        self.assertTrue(p["briefing"]["custom"])
        briefing.render(p,"复测读数仍然偏高。")
        with self.assertRaises(ValueError):
            briefing.render(p,"使用 Z27。")

    def test_language(self):
        self.assertIn("briefing",onboard.instruction("lab",False))
        self.assertNotIn("约100字",onboard.instruction("lab",False))
        self.assertIn("--research",onboard.instruction("lab",True))


class Native(unittest.TestCase):
    setUp=test_v35.Resume.setUp
    source=test_v35.Resume.source

    def prepare(self):
        self.mm.begin()
        p=delivery.cycle(self.task)["packet"]
        review_all(self.task,p)
        return p

    def test_real_entry_old_flag_and_receipt(self):
        with core.connection(self.task) as (db,d):
            f=d/"style.md"
        f.write_text(core.LEGACY_STYLE,encoding="utf8")
        raw=f.read_bytes()
        p=self.prepare()
        self.assertEqual(p["style"],core.STYLE)
        self.assertEqual(p["briefing"]["mode"],"首次接手")
        self.assertFalse(p["briefing"]["custom"])
        body=example()+"\n"+"需查原始校准记录。"*70
        Path(p["input"]).write_text(body,encoding="utf8")
        result=delivery.seal(self.task,p["token"],mobile=True)["final_text"]
        self.assertIn(body,result)
        self.mm.end(result)
        self.assertEqual(reports.status(self.task)["baseline"],0)
        q=self.prepare()
        self.assertEqual(q["previous"],body)
        self.assertEqual(q["briefing"]["mode"],"无新增短报")
        Path(q["input"]).write_text("本次检查成功，未见新增记录，无法判断计算是否仍在运行。",encoding="utf8")
        short=delivery.seal(self.task,q["token"],mobile=True)["final_text"]
        self.assertIn("无新增短报",short)
        self.assertEqual(f.read_bytes(),raw)
        self.assertEqual(self.src.read_bytes(),self.initial)

    def test_rewrite_unsealed_only(self):
        p=self.prepare()
        f=Path(p["input"])
        for draft in ("本轮已复核。",example()+"仍待 Z27 复核。"):
            f.write_text(draft,encoding="utf8")
            with self.assertRaises(ValueError):
                delivery.seal(self.task,p["token"])
        self.assertEqual(reports.status(self.task)["baseline"],0)
        f.write_text(example(),encoding="utf8")
        self.assertIn("独立判断",delivery.seal(self.task,p["token"])["final_text"])

    def test_incident_sanitizes_source_and_quotes(self):
        with self.src.open("a",encoding="utf8") as f:
            f.write(msg("Z27 禁止改变验收标准。","user"))
        core.scan(self.task)
        with core.connection(self.task) as (db,d):
            cfg=reports.sources(db)
            cfg[0].update(name="试样 Z27",issue="gap")
            notice=scope_check.incident(db,0,cfg)
            self.assertNotIn("Z27",notice["phone_text"])
            self.assertIn("限制",notice["phone_text"])
            self.assertIn("Z27",str(reports.attention.overview(db,0)))

    def test_legacy_prompt_exact_only(self):
        p=self.prepare()
        Path(p["input"]).write_text(example(),encoding="utf8")
        self.mm.end(delivery.seal(self.task,p["token"])["final_text"])
        plan=onboard.check(self.task)
        row=dict(plan,prompt=onboard._legacy_instruction(self.task,False),cron_id="test",state="active",
                 next_run_at_ms=2000000000000,schedule_json=json.dumps(
                    dict(kind="cron",expression=plan["cron"],timezone=plan["timezone"])))
        with patch.object(onboard,"jobs",return_value=[row]):
            self.assertEqual(onboard.check(self.task,True)["action"],"connected")
            row["prompt"]+="额外操作"
            with self.assertRaises(ValueError):
                onboard.check(self.task,True)
