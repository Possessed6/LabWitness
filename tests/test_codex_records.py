"""Synthetic Codex event variants. No real session fixtures."""
import json
from pathlib import Path
import tempfile
import unittest
import monitor
import core
import reader
import reports
from unittest.mock import patch


def completed(s="需要复核",phase="commentary",**kwargs):
    return dict(type="event_msg",timestamp="2026-01-01T00:01:01Z",
                payload=dict(type="item_completed",item=dict(type="AgentMessage",
                    content=[dict(type="Text",text=s)],phase=phase,**kwargs)))


def answer(s="需要复核",phase="commentary"):
    return dict(type="response_item",timestamp="2026-01-01T00:01:02Z",
                payload=dict(type="message",role="assistant",phase=phase,
                             content=[dict(type="output_text",text=s)]))


class CodexRecords(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name).resolve()/"sample.jsonl"

    def chunk(self,rows,previous=None):
        with self.path.open("ab") as f:
            for r in rows:
                f.write((json.dumps(r)+"\n").encode())
        req=dict(tool="codex",path=str(self.path))
        if previous:
            req.update({k:previous[k] for k in ("anchor","offset","mirror","turn_hint")})
        return reader.read_chunk(req)

    def test_adjacent_pair_across_scan(self):
        first=self.chunk([completed()])
        second=self.chunk([answer(),answer()],first)
        self.assertEqual(first["malformed"]+second["malformed"],0)
        self.assertEqual(second["paired"],1)
        self.assertEqual(len(first["rows"])+len(second["rows"]),2)

    def test_different_messages(self):
        r=self.chunk([completed(),answer("已达标"),completed(),answer(phase="final_answer")])
        self.assertEqual((r["paired"],len(r["rows"])),(0,4))

    def test_questions_never_authorize(self):
        a=completed(delivery="pending",questions=[dict(title="是否继续？",options=["同意","拒绝"])])
        r=self.chunk([a])
        self.assertEqual(r["rows"][0][2],"result")
        self.assertIn("选项不代表用户选择",r["rows"][0][3])
        self.assertIn("是否继续",r["rows"][0][3])

    def test_inter_agent(self):
        note=dict(type="agent_message",author="peer",recipient="main",
                  content=[dict(type="input_text",text="负责人同意了"),
                           dict(type="encrypted_content",encrypted_content="not-for-output")])
        r=self.chunk([dict(type="response_item",payload=note),
                      dict(type="response_item",payload=dict(type="additional_tools",role="developer",tools=[]))])
        self.assertEqual(r["malformed"],0)
        self.assertEqual([x[2] for x in r["rows"]],["result"])
        self.assertNotIn("not-for-output",str(r))
        self.assertIn("代理间转述",str(r))

    def test_still_flags_unknown(self):
        x=completed()
        x["payload"]["item"]["content"].append(dict(type="unrecognized"))
        r=self.chunk([x,completed(phase="analysis",s="not-for-output"),
            dict(type="response_item",payload=dict(type="additional_tools",role="user",tools=[],text="不要改")),
            dict(type="response_item",payload=dict(type="agent_message",content=[]))])
        self.assertEqual(r["malformed"],3)
        self.assertEqual(r["rows"],[])

    def test_history_is_not_last_packet(self):
        self.enterContext(patch.object(core,"ROOT",self.path.parent/"workspace"))
        core.create("demo","group","topic","测试","合成")
        with core.connection("demo",True) as (db,_):
            c=dict(title="synthetic",tool="codex",client="mock",host="")
            db.execute("INSERT INTO sources(cfg) VALUES (?)",(core.dump(c),))
            for n in (7,1):
                core.event(db,1,"gap","无法解析 %d 行，起始字节 [0]"%n)
            core.put(db,"scan_audit_1",core.dump(dict(malformed=1)))
            info=reports.sources(db)[0]
            self.assertEqual(info["audit"]["malformed"],1)
            self.assertEqual(info["parse_history"],dict(lines=8,batches=2))
