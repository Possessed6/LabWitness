"""Regression cases isolated from the native MiniMax runtime and real project."""
import copy
from pathlib import Path
import unittest
from v3_fixture import Lab,review_all
import claims
import delivery


class Scope(unittest.TestCase):
    def setUp(self):
        self.p={"new_evidence_time":{"new_records":3,"first":"2026-12-29T08:05:00+08:00",
                                   "last":"2026-12-29T08:45:00+08:00","unknown_time":0},
                "generated":"2026-12-30T13:39:46+08:00",
                "attention":{"new_count":1,"open_count":1,"candidates":[]},
                "coverage":{"source_complete":True},"after":0,"through":9,
                "sources":[{"id":1,"active":True,"last_visible":"2026-12-29T08:27:00+08:00","issue":""},
                           {"id":2,"active":True,"last_visible":"2026-12-29T08:45:00+08:00","issue":""}],
                "evidence":[{"src":1,"id":4,"kind":"assistant","stamp":"2026-12-29T08:27:00+08:00","body":"待补"},
                            {"src":2,"id":7,"kind":"assistant","stamp":"2026-12-29T08:45:00+08:00","body":"待核"}]}
        self.prefix="还缺实验记录，尚不能判断。"
        self.cutoff=("到 2026-12-29 08:45 的可见消息里，执行端 08:27 说已给出五处预测、第二组实验还没交数值，"
                     "复核端 08:45 说已核对定义和工况、还缺实验记录；此后无新消息，不能据此断定实验仍在推进。")
        self.dates="2026-12-29 08:45 之后到现在，未见新的发言。"

    def test_negative_evidence_caution(self):
        for s in ["只能作为待核表态，不能当作放行凭据。","不能当作放行凭据。","这条留言不得作为授权的证据。",
                  "不可视为批准依据。","此项待核。不能**当作放行**凭据。"]:
            with self.subTest(s=s):
                delivery._check_text(self.p,s)

    def test_double_negative_and_later_assertions(self):
        for s in ["并非不能当作放行凭据。","不是不能视为放行凭据。","可当作放行凭据。","作为批准依据。",
                  "不能当作放行凭据，但已获批。","不能当作放行凭据。用户已同意。",
                  "不能当作放行凭据，沉默视为批准。","不能当作放行凭据，现已获得许可。"]:
            with self.subTest(s=s),self.assertRaisesRegex(ValueError,"不要代替用户作授权判断。冲突短语为"):
                delivery._check_text(self.p,s)

    def test_real_message_clauses(self):
        delivery._check_text(self.p,self.prefix+self.cutoff)
        delivery._check_text(self.p,self.prefix+self.dates)
        delivery._check_text(self.p,self.prefix+self.cutoff+"只能作为待核表态，不能当作放行凭据。")
        delivery._check_text(self.p,self.prefix+self.cutoff.replace("到 ","截至 ").replace("里","中"))

    def test_all_clocks_must_be_backed(self):
        for text in [self.cutoff.replace("08:27","08:28"),self.cutoff.replace("08:45","08:46",1),
                     self.cutoff.replace("08:45 说","08:27 说"),self.cutoff.replace("08:27 说","08:27:25 说"),
                     self.cutoff.replace("29","28"),self.cutoff.replace("；此后","；整轮"),
                     self.dates.replace("08:45","08:44"),self.dates.replace("之后到现在",""),
                     self.cutoff.replace("；此后","。此后")]:
            with self.subTest(s=text),self.assertRaisesRegex(ValueError,"冲突短语"):
                delivery._check_text(self.p,self.prefix+text)

    def test_inactive_and_incomplete(self):
        for key,val in [("kind","binding"),("id",12),("src",3),("stamp","2026-12-28T08:27:00+08:00"),
                        ("stamp","2026-12-29T08:27:00"),("stamp","bad")]:
            p=copy.deepcopy(self.p)
            p["evidence"][0][key]=val
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,"冲突短语"):
                delivery._check_text(p,self.prefix+self.cutoff)
        self.p["sources"][0]["active"]=False
        with self.assertRaisesRegex(ValueError,"冲突短语"):
            delivery._check_text(self.p,self.prefix+self.cutoff)

    def test_next_clause_still_checked(self):
        for s in ["本轮没有新的发言。","没有新消息。","现在可以提交。","无风险。","可以当作放行依据。","已获授权。"]:
            with self.subTest(s=s),self.assertRaises(ValueError):
                delivery._check_text(self.p,self.prefix+self.cutoff+s)

    def test_no_assumption_by_word_or_time(self):
        for s in ["本轮未见新的记录。","未发现新的发言。","未收到新的消息。","未见新消息。","此后无新消息。"]:
            with self.subTest(s=s),self.assertRaises(ValueError):
                delivery._check_text(self.p,self.prefix+s)


class Phone(Lab):
    def freeze(self):
        self.mm.begin()
        p=self.call("cycle","--full")["packet"]
        review_all(self.task,p)
        return p

    def test_length_before_seal_and_unchanged_receipt(self):
        p=self.freeze()
        path=Path(p["input"])
        path.write_bytes(("材料待核。"*33).encode())
        with self.assertRaisesRegex(ValueError,"160 字"):
            self.call("seal",p["token"],"--plain","--mobile")
        self.assertFalse(self.call("status")["sealed"])
        short="原始数据仍待复核。"
        path.write_bytes(short.encode())
        report=self.call("seal",p["token"],"--mobile","--plain")["final_text"]
        self.assertIn(short,report)
        self.mm.end(report.replace("原始","新增"))
        with self.assertRaisesRegex(ValueError,"正文与封稿不一致"):
            self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],0)

    def test_optional_standard_mode_unaffected(self):
        p=self.freeze()
        text="材料待核。"*50
        Path(p["input"]).write_bytes(text.encode())
        report=self.call("seal",p["token"],"--plain")["final_text"]
        self.assertIn(text,report)

    def test_no_new_records_and_exact_copy(self):
        p=self.freeze()
        Path(p["input"]).write_bytes("材料待核。".encode())
        self.mm.end(self.call("seal",p["token"],"--plain","--mobile")["final_text"])
        self.call("reconcile")
        prior=self.call("status")["baseline"]
        p=self.freeze()
        self.assertFalse(p["new_evidence_time"]["new_records"])
        Path(p["input"]).write_bytes(("无新消息，计算状态仍待核对。"*8).encode())
        with self.assertRaisesRegex(ValueError,"86 字"):
            self.call("seal",p["token"],"--mobile")
        Path(p["input"]).write_bytes("未见新消息，不能确认计算是否仍在进行。".encode())
        report=self.call("seal",p["token"],"--plain","--mobile")["final_text"]
        self.mm.end(report)
        self.call("reconcile")
        self.assertEqual(self.call("status")["baseline"],prior)
        self.assertEqual(self.call("audit","--native")["native_finals_checked"],2)

if __name__=="__main__":
    unittest.main(verbosity=2)
