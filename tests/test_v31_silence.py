"""The first desktop observation rejected a true post-cutoff clause twice."""
import copy
import json
from pathlib import Path
from unittest.mock import patch
import unittest
import sys
from v3_fixture import Lab,cli
import core
import delivery
import monitor

class SilenceScope(unittest.TestCase):
    def setUp(self):
        self.p={"new_evidence_time":{"new_records":3,"first":"2026-12-29T08:05:00+08:00",
                                   "last":"2026-12-29T08:45:00+08:00","unknown_time":0},
                "generated":"2026-12-30T12:10:42+08:00",
                "attention":{"new_count":1,"open_count":1,"candidates":[]},
                "coverage":{"source_complete":True},
                "sources":[{"active":True,"last_visible":"2026-12-29T08:27:00+08:00","issue":""},
                           {"active":True,"last_visible":"2026-12-29T08:45:00+08:00","issue":""}]}
        self.h="新表态只涉及组内展示，仍需复核。"
        self.a="最近可见消息停在 12 月 29 日 08:45，此后到今天检查时没有新消息。"
    def test_handset_draft_was_scoped(self):
        delivery._check_text(self.p,self.h+self.a+"无法据此判断实验是否仍在进行。")
        for wording in ["最新消息截至2026-12-29 08:45，之后未见新消息。",
                        "最后一条记录停在12月29日8：45，之后至今无新增消息。",
                        "最近可见消息停在 2026 年 12 月 29 日 08:45:00。此后到本轮检查时未见新发言。"]:
            with self.subTest(wording=wording):
                delivery._check_text(self.p,self.h+wording)

    def test_conflict_reports_offending_words_even_late_in_draft(self):
        for claim in ["本轮没有新消息。","此后没有新消息。","本次未见新发言。","无**新增记录**。",
                      "最后一条记录为12月29日08:45，本轮未见新消息。",
                      "最新消息停在12月29日08:45，此后组内暂无风险。"]:
            with self.subTest(claim=claim),self.assertRaisesRegex(ValueError,"冲突短语"):
                delivery._check_text(self.p,self.h+claim)
        self.p["attention"]["new_count"]=0
        with self.assertRaisesRegex(ValueError,"没有新消息"):
            delivery._check_text(self.p,self.h+"本次没有新消息。")

    def test_date_or_clock_mismatch(self):
        for a,b in [("08:45","08:46"),("08:45","08:44"),("29","28"),("12 月","2025 年12月"),("08:45","08:45:01")]:
            with self.subTest(b=b),self.assertRaisesRegex(ValueError,"没有新消息"):
                delivery._check_text(self.p,self.h+self.a.replace(a,b))
        self.p["generated"]="2027-01-01T00:01:00+08:00"
        with self.assertRaisesRegex(ValueError,"没有新消息"):
            delivery._check_text(self.p,self.h+self.a)
        delivery._check_text(self.p,self.h+self.a.replace("12 月","2026 年12月"))

    def test_incomplete_or_conflicting_timestamp(self):
        for key,name,val in [("new_evidence_time","unknown_time",1),("coverage","source_complete",False),
                             ("new_evidence_time","last",None),("new_evidence_time","last","bad")]:
            p=copy.deepcopy(self.p)
            p[key][name]=val
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,"冲突短语"):
                delivery._check_text(p,self.h+self.a)
        for key,val in [("last_visible","2026-12-29T08:46:00+08:00"),("issue","来源失联")]:
            p=copy.deepcopy(self.p)
            p["sources"][0][key]=val
            with self.subTest(name=key),self.assertRaisesRegex(ValueError,"冲突短语"):
                delivery._check_text(p,self.h+self.a)

    def test_qualified_clause_does_not_excuse_all_clear_or_approval(self):
        for claim in ["没有新消息。","一切正常。","未见风险。","现在可以放行。","已获你批准。","无需关注。"]:
            with self.subTest(claim=claim),self.assertRaises(ValueError):
                delivery._check_text(self.p,self.h+self.a+claim)
        with self.assertRaises(ValueError):delivery._check_text(self.p,self.a)

    def test_inactive_and_no_change(self):
        self.p["new_evidence_time"].update(new_records=0,first=None,last=None)
        self.p["attention"]["new_count"]=0
        delivery._check_text(self.p,"未见新消息，不能确认计算是否仍在推进。原限制尚待复核。")
        with self.assertRaises(ValueError):delivery._check_text(self.p,"没有新消息。计算仍在运行。")

class PlainFinal(Lab):
    def test_plain_uses_same_receipt_guard(self):
        self.mm.begin()
        p=self.call("cycle","--full")["packet"]
        from v3_fixture import review_all
        review_all(self.task,p)
        Path(p["input"]).write_text("待核对实验数据。\n\n需复核本轮记录。",encoding="utf8")
        data=cli("seal",self.task,p["token"],"--plain")
        self.assertTrue(data["final_text"].startswith("待核对实验数据。"))
        self.assertEqual(self.call("status")["baseline"],0)
        self.mm.end(data["final_text"]+"已发送")
        with self.assertRaises(ValueError):self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],0)
