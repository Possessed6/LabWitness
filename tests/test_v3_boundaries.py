"""Synthetic privacy, read-only and hostile-input regression checks."""
from pathlib import Path
import hashlib
import json
import sqlite3
import os
import unittest
from unittest.mock import patch
from v3_fixture import Lab, msg, line, A
import reader
import core
import delivery
import reports
import minimax


class Mask(unittest.TestCase):
    def test_synthetic_plain_and_environment_style_fields(self):
        for prefix in ('password is: ','password is ','密码：','访问码是 ','令牌为','SECRET=',
                       'export LAB_API_KEY=','GITHUB_TOKEN = ','MY_RESEARCH_PASSWORD=',
                       'Authorization: Bearer ','X-API-Key: ','token 为：','access_token=',
                       '密钥 = ','private_key = ','password:\n','COOKIE: '):
            with self.subTest(field=prefix):
                safe=reader.safe(prefix+"LabOnly_Dummy-454")
                self.assertNotIn("LabOnly",safe)
                self.assertEqual(safe,reader.safe(safe))

    def test_quoted_or_url_secret_never_leaks_suffix(self):
        for example in ('Password is "Two Words 77zz"', "token='Two Words 77zz'",
                        "密码是“Two Words 77zz”", "password: a!&b:Lab77zz",
                        "postgres://alice:Lab77zz@localhost:5442/db",
                        "https://alice:Lab77zz@lab.example.invalid:1234/m.csv",
                        "api_key is: Lab77zz", 'export DATA_SERVICE_TOKEN="Two Words 77zz"'):
            with self.subTest(value=example):
                safe=reader.safe(example)
                self.assertNotIn("77zz",safe)
                self.assertEqual(safe,reader.safe(safe))

    def test_phone_email_paths_not_high_precision_data(self):
        text="手机号码 138-0000-0000，电邮 a.b+c@unit.test，证件 123456789012345678，文件 C:\\Users\\LabUser\\data；实测 0.13800000000。"
        safe=reader.safe(text)
        for forbidden in ("138-0000","unit.test","123456789012345678","LabUser"):
            self.assertNotIn(forbidden,safe)
        self.assertIn("0.13800000000",safe)

    def test_non_text_bytes_never_echoed(self):
        for key in ('input_image','image','input_audio','output_image','file','input_file'):
            r={"type":"response_item","payload":{"type":"message","role":"user",
                "content":[{"type":key,"data":"hidden-image-bytes"},{"type":"text","text":"暂停提交"}]}}
            data=list(reader.extract(r,"codex"))
            self.assertIn("暂停提交",str(data))
            self.assertIn("attachment",str(data))
            self.assertNotIn("hidden-image-bytes",str(data))


class Boundaries(Lab):
    def test_table_redaction_does_not_erase_a_separate_withdrawal(self):
        body=[dict(type="text",text="序号,密码\n1,SyntheticBlue"),dict(type="text",text="撤回上次的批准，不再试验。")]
        self.append(body,"user")
        self.call("scan")
        packet=self.call("brief")
        self.assertNotIn("SyntheticBlue",str(packet))
        self.assertGreaterEqual(packet["coverage"]["redacted"],1)
        self.assertIn("撤回上次的批准",str(packet["attention"]))

    def test_leaking_column_prevents_cache(self):
        for idx,info in enumerate(('time,token\n1,LabOnly','idx\tPassword\n2\tLabOnly','"编号";"api_key"\r\n03;LabOnly',
                                   'name,MY_API_KEY\n1,LabOnly','name,password\n1,"LabOnly\n\nstill private"')):
            p=self.src/(str(idx)+".csv")
            p.write_bytes(info.encode())
            with self.subTest(idx=idx):
                with self.assertRaises(ValueError):
                    core.copy_data(self.task,1,p.name,"test")
                self.assertNotIn("LabOnly",reader.safe(info))
                self.assertNotIn("still private",reader.safe(info))

    def test_cache_preserves_normal_bom_and_byte_order(self):
        for idx,raw in enumerate((b"data,value\r\n1,2\r\n",b"\xef\xbb\xbfA,B\r\n3,4\r\n",b"p,q\n3,4\n")):
            p=self.src/f"data{idx}.csv"
            p.write_bytes(raw)
            snapshot=(p.stat().st_mtime_ns,hashlib.sha256(raw).hexdigest())
            entry=core.copy_data(self.task,1,p.name,"sample")
            self.assertEqual((Path(entry["folder"])/entry["data"]).read_bytes(),raw)
            self.assertEqual(snapshot,(p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()))

    def test_new_material_hardlink_and_scope_rejected(self):
        p=self.src/"plain.csv"
        p.write_bytes(b"x,y\n1,2\n")
        q=self.src/"hard.csv"
        os.link(p,q)
        for item in (str(p),".git/plain.csv","../plain.csv","plain.csv","hard.csv","D:raw.csv"):
            with self.subTest(item=item):
                with self.assertRaises(ValueError):
                    core.copy_data(self.task,1,item,"not allowed")

    def test_local_wrong_image_content_and_inconsistent_suffix_rejected(self):
        for name,raw in (("table.png",b"\x89PNG\r\n\x1a\narbitrary text"),
                         ("table.jpg",b"bad jpg"),("table.webp",b"RIFF0000WEBPnot-valid")):
            (self.src/name).write_bytes(raw)
            with self.assertRaises(ValueError):
                core.copy_data(self.task,1,name,"test")

    def test_scope_blocks_all_source_entries_after_role_change(self):
        con=sqlite3.connect(self.mm.db)
        con.execute("UPDATE local_runtime_sessions SET agent_name='different'")
        con.commit()
        con.close()
        with patch.object(reader,"dispatch",side_effect=AssertionError("必须先核对会话")):
            for command in [("scan",),("cache",1,"GOAL.md"),("related",1),
                            ("attach","--tool","codex","--path",self.log),("handover",1,"--path",self.log),
                            ("prepare",),("cycle",)]:
                with self.subTest(op=command[0]):
                    with self.assertRaises(ValueError):
                        self.call(*command)

    def test_sensitive_fields_excluded_from_client_storage_and_cli(self):
        text="MY_API_KEY=OnlyForLab\npassword is: LabSecret\n表格见附件。"
        self.append(text,"assistant")
        self.call("scan")
        for keyword in ("OnlyForLab","LabSecret"):
            self.assertNotIn(keyword,str(self.call("brief")))
            self.assertEqual(self.call("search",keyword)["events"],[])
            self.assertNotIn(keyword.encode(),(self.folder/"monitor.sqlite3").read_bytes())

    def test_invalid_source_shape_cannot_claim_quiet(self):
        self.raw(line("response_item",payload=dict(type="message",role="assistant",content="ok")))
        self.raw(line("response_item",payload=dict(type="message",role="assistant",content=3)))
        self.assertFalse(self.call("scan")["complete"])
        self.assertFalse(self.call("cycle")["complete"])
        self.assertIn("缺口",str(self.call("status")))
        self.assertFalse(self.call("status")["pending"])

    def test_schema_two_history_is_read_only(self):
        with core.connection(self.task,True) as (db,_):
            core.put(db,"schema","2")
            core.put(db,"enabled","0")
        target=self.folder/"monitor.sqlite3"
        before=hashlib.sha256(target.read_bytes()).digest()
        self.assertEqual(self.call("status")["version"],2)
        for cmd in [("resume",),("config","--mission","替换旧要求"),("cancel","dummy"),("stop",)]:
            with self.assertRaises(ValueError):
                self.call(*cmd)
        self.assertEqual(before,hashlib.sha256(target.read_bytes()).digest())



    def test_draft_diagnostics_hide_rejected_secrets(self):
        p=self.begin("api_key=XY-SyntheticBlue8789")
        with self.assertRaises(ValueError):
            self.call("seal",p["token"])
        self.assertNotIn("SyntheticBlue",str(self.call("receipt")))

    def test_local_unbound_material_root_must_exist(self):
        with self.assertRaisesRegex(ValueError,"根目录"):
            self.call("attach","--tool","codex","--path",self.log,"--root",self.src/"nothing")
