"""Chunk/scan boundary and partial response controls. No SSH connections."""
import json
import subprocess
from unittest.mock import patch
from v3_fixture import Lab, msg, line
import core
import reader

STAMP="2026-12-30T10:00:00+08:00"


def echo(s, stamp=STAMP):
    return line("event_msg",timestamp=stamp,payload=dict(type="user_message",message=s))


class Contiguous(Lab):
    def test_delayed_mirror_after_confirmation_is_not_new(self):
        self.raw(echo("撤回镜像许可"))
        first,t=self.publish("执行要求有变。")
        self.assertIn("撤回镜像许可",t)
        self.call("scan")
        self.append("撤回镜像许可","user",STAMP)
        self.assertTrue(self.call("scan")["complete"])
        self.assertEqual(self.call("brief")["counts"],{})
        self.assertEqual(self.call("status")["latest"],first["through"])
        self.assertEqual(self.call("status")["sources"][0]["audit"]["paired"],1)
        self.append("撤回镜像许可","user",STAMP)
        self.call("scan")
        self.assertEqual(self.call("brief")["counts"],{"user":1})

    def test_cross_chunk_reversed_representation(self):
        self.append("撤回分片许可","user",STAMP)
        self.raw(echo("撤回分片许可"))
        with patch.object(reader,"CHUNK",1):
            scan=self.call("scan","--full")
        self.assertTrue(scan["complete"])
        self.assertGreater(scan["sources"][0]["chunks"],2)
        self.assertEqual(len(self.call("search","撤回分片许可")["events"]),1)

    def test_half_written_mirror_preserves_prior_evidence(self):
        self.raw(echo("撤回乙类试验的授权"))
        tail=msg("撤回乙类试验的授权","user",STAMP).encode()
        self.raw(tail[:-15])
        self.assertFalse(self.call("scan")["complete"])
        self.assertIn("撤回乙类",str(self.call("alerts")))
        self.raw(tail[-15:])
        self.assertTrue(self.call("scan")["complete"])
        self.assertEqual(len(self.call("search","乙类试验")["events"]),1)

    def test_intervening_records_and_different_identity_do_not_collapse(self):
        self.raw(echo("第一类仅供复核"))
        self.raw("\n")
        self.append("第一类仅供复核","user",STAMP)
        self.raw(echo("第二类仅供复核"))
        self.append("第二类仅供复核","user","2026-12-30T10:01:00+08:00")
        self.raw(echo("第三类仅供复核"))
        self.append("第三类仅供复核","assistant",STAMP)
        self.call("scan")
        for s in ("第一类","第二类","第三类"):
            self.assertEqual(len(self.call("search",s)["events"]),2)

    def test_different_originals_not_collapsed_after_redaction(self):
        self.raw(echo("试验线路密码：abc000xyz"))
        self.append("试验线路密码：abc111xyz","user",STAMP)
        self.call("scan")
        matches=self.call("search","试验线路")["events"]
        self.assertEqual(len(matches),2)
        self.assertNotIn("abc",str(matches))
        self.assertEqual(matches[0]["body"],matches[1]["body"])

    def test_malformed_transport_never_clears_baseline(self):
        self.publish()
        start=self.call("status")
        pos=self.query("SELECT pos FROM sources")[0]["pos"]
        self.append("撤回后续试验许可","user")
        old=core.request
        for patchdata in ({"rows":[]},{"offset":-1},{"more":True},{"anchor":"missing"},
                          {"mirror":"broken"},{"inspected":False},{"bad_positions":None},
                          {"rows":[[1,STAMP,"assistant","错误位置",False]]}):
            def wrong(action,cfg,**kw):
                pkt=old(action,cfg,**kw)
                if action=="chunk":
                    pkt.update(patchdata)
                return pkt
            with self.subTest(keys=list(patchdata)),patch.object(core,"request",wrong):
                r=self.call("scan")
                self.assertFalse(r["complete"])
                st=self.call("status")
                self.assertEqual(st["baseline"],start["baseline"])
                self.assertEqual(self.query("SELECT pos FROM sources")[0]["pos"],pos)
                self.assertFalse(st["pending"])
        self.assertTrue(self.call("scan")["complete"])
        self.assertEqual(len(self.call("search","撤回后续试验")["events"]),1)

    def test_changed_goal_cannot_be_consumed_without_its_text(self):
        self.publish()
        self.goal.write_text("原限值调到 0.03，范围待核对。",encoding="utf8")
        old=core.request
        def wrong(action,cfg,**kw):
            pkt=old(action,cfg,**kw)
            if action=="goal": pkt.pop("text",None)
            return pkt
        with patch.object(core,"request",wrong):
            self.assertFalse(self.call("scan")["complete"])
        self.assertTrue(self.call("scan")["complete"])
        self.assertIn("0.03",str(self.call("brief")["evidence"]))

    def test_empty_exception_is_an_interruption(self):
        with patch.object(core,"request",side_effect=ValueError("")):
            response=self.call("scan")
        self.assertFalse(response["complete"])
        self.assertTrue(response["sources"][0]["problem"])
        self.assertFalse(self.call("status")["pending"])

    def test_empty_or_ambiguous_remote_envelope(self):
        for raw in ({},{"error":""},{"ok":None},{"ok":{},"error":"x"},False,["ok"],None):
            cp=subprocess.CompletedProcess([],0,json.dumps(raw).encode(),b"")
            with self.subTest(raw=raw),patch.object(core,"remote_read",return_value=cp):
                with self.assertRaises(ValueError) as error:
                    core.request("chunk",dict(host="invalid-local-fixture"))
                self.assertTrue(str(error.exception).strip())

    def check_stop_while_preparing(self,kind,restart):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        import attention
        self.call("scan")
        if kind=="goal":
            self.goal.write_text("只按照原始协议复核蓝色测试批次。",encoding="utf8")
        else:
            self.append("仅合成。"*1400+"蓝色测试批次剔除了首个样本。",kind)
        started,release=Event(),Event()
        original=attention.signals
        def slow(scan_kind,text,*args):
            if scan_kind==kind and "蓝色测试" in text:
                started.set()
                if not release.wait(10):
                    raise AssertionError("准备阶段未正常释放")
            return original(scan_kind,text,*args)
        with ThreadPoolExecutor(2) as pool,patch.object(attention,"signals",slow):
            scan=pool.submit(core.scan,self.task)
            try:
                self.assertTrue(started.wait(5))
                pool.submit(self.call,"stop").result(timeout=3)
                if restart:
                    self.call("resume")
            finally:
                release.set()
            result=scan.result(timeout=5)
        self.assertTrue(result.get("interrupted") if restart else result.get("stopped"))
        self.assertEqual(self.call("search","蓝色测试")["events"],[])
        if not restart:
            self.call("resume")
        self.assertTrue(self.call("scan")["complete"])
        self.assertEqual(len(self.call("search","蓝色测试")["events"]),1)

    def test_stop_during_classification_before_commit(self):
        self.check_stop_while_preparing("assistant",False)

    def test_stop_resume_during_user_screening(self):
        self.check_stop_while_preparing("user",True)

    def test_stop_during_goal_screening(self):
        self.check_stop_while_preparing("goal",False)
