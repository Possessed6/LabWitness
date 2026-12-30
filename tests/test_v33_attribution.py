"""Attribution of evidence in the automatic phone appendix."""
import unittest
import sqlite3
import json
from contextlib import closing
import test_v3_field
import attention


class Attribution(unittest.TestCase):
    def test_native_second_round(self):
        f=test_v3_field.Field()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.send("还缺实验值，无法按逐点上限判定。")
        f.step("values")
        _,text=f.send("按原逐点要求未通过。x/D=2 处差值 0.10，允许偏差只有 0.05。均值掩盖了局部超限。")
        self.assertIn("来源 1（Codex）的助手称「我改用",text)
        self.assertIn("来源 2（Claude）的助手称「x/D=2",text)
        self.assertNotIn("执行方称",text)

    def test_no_free_text_or_role_guess(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("create table sources(id integer, cfg text)")
            db.execute("insert into sources values (7,?)",(json.dumps(dict(tool="external",title="敏感名称")),))
            for who,expect in [("assistant","来源 7的助手称"),("user","来源 7的用户留言")]:
                self.assertEqual(attention._speaker(db,dict(kind=who,src=7)),expect)
            self.assertEqual(attention._speaker(db,dict(kind="assistant",src=None)),"来源助手称")

    def test_closeout_time_is_not_original_message_time(self):
        from datetime import datetime
        f=test_v3_field.Field()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.send("还缺实验值，无法按逐点上限判定。")
        f.begin()
        r=f.call("closeout")
        self.assertEqual(r["native_message_at"],r["published"])
        self.assertEqual(round(datetime.fromisoformat(r["published"]).timestamp()*1000),r["proof"]["timestamp_ms"])
        self.assertGreater(datetime.fromisoformat(r["verified_at"]),datetime.fromisoformat(r["published"]))
