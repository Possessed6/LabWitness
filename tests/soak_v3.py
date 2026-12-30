"""Offline, deterministic repeated-invocation test.

This program advances a synthetic clock; it does not sleep, register jobs,
contact MiniMax/SSH, or use a model. A local fixture writes fake source and
client records. Production functions read them and produce the real local
batch, proof, alert, chart and recovery state. Run as a separate process.
"""
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import copy
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
import uuid

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from v3_fixture import cli, line, msg, review_all, as_v3
import core
import delivery
import integrity
import minimax
import mobile
import native_fixture
import reader
import reports
import workflow
from run_fixture import FakeRuns


def require(ok,why):
    if not ok:
        raise AssertionError(why)


def fence(event,args):
    if event in ("subprocess.Popen","socket.connect","socket.bind","socket.getaddrinfo",
                 "socket.sendto","os.system","os.startfile"):
        raise AssertionError("仿真不允许子进程或外联")


class Clock:
    start=datetime(2027,1,4,0,0,tzinfo=core.TZ)
    def __init__(self):
        self.at=self.start
    def time(self):
        return self.at.timestamp()
    def time_ns(self):
        return int(self.time()*1e9)
    def now(self):
        return self.at.isoformat(timespec="seconds")
    def __getattr__(self,key):
        return getattr(time,key)


def second_session(first):
    other=copy.copy(first)
    other.sid="mvs_"+uuid.uuid4().hex
    other.rel="2026/12/30/lab_"+uuid.uuid4().hex
    other.folder=other.root/"sessions"/other.rel
    other.folder.mkdir(parents=True)
    other.log=other.folder/"messages.jsonl"
    other.log.touch()
    other.manifest=other.folder/"manifest.json"
    other.manifest.write_text(core.dump(dict(sessionId=other.sid,schemaVersion=1,
        layout="v2-final-dated-session")),encoding="utf8")
    with closing(sqlite3.connect(other.db)) as db:
        db.execute("INSERT INTO local_runtime_sessions VALUES(?,?,?,?,0,'research-monitor-v3')",
                   (other.sid,str(other.workspace),str(other.workspace),other.rel))
        db.commit()
    return other


class Project:
    def __init__(self,lab,tag,mm,clock,secondary=False):
        self.mm=mm
        self.simulated=FakeRuns(mm)
        self.clock=clock
        self.tag=tag
        self.secondary=secondary
        self.task="soak-"+tag
        self.source=lab/("synthetic_source_"+tag)
        self.source.mkdir()
        self.sid=str(uuid.uuid4())
        self.log=self.source/("rollout-"+self.sid+".jsonl")
        self.log.write_bytes(line("session_meta",payload=dict(id=self.sid,cwd=str(self.source),
                                                       originator="Codex Desktop")).encode())
        self.goal=self.source/"GOAL.md"
        self.goal.write_bytes("逐点绝对差不高于 0.05。".encode())
        (self.source/"data.csv").write_bytes(b"x_over_D,simulation,experiment\r\n0,0.81,0.80\r\n1,0.70,0.67\r\n2,0.63,0.53\r\n3,0.45,0.46\r\n")
        self.claude_id=str(uuid.uuid4())
        self.cl=self.source/(self.claude_id+".jsonl")
        self.stats=Counter()
        self.expect=[]
        self.hidden="ONLY_BETA" if tag=="alpha" else "ONLY_ALPHA"
        self.reported=[]
        self.trace=[]
        self.receipts=[]
        self.emit("请核对样本重复性。","user")
        if secondary:
            self.emit("独立对照已开始。",via_claude=True)
        core.create(self.task,tag,"sub",tag+" 校准",tag+" 逐点判定")
        core.attach(self.task,"codex","合成执行",path=str(self.log),root=str(self.source))
        if secondary:
            core.attach(self.task,"claude","合成复核",path=str(self.cl))
        self.call("config","--session-id",mm.sid)
        if not secondary:
            self.call("config","--quiet","off","--interval","120")

    def call(self,cmd,*args):
        return cli(cmd,self.task,*args)

    def mark(self):
        tag=f"ONLY_{self.tag.upper()}_{len(self.expect)+1:05d}"
        self.expect.append(tag)
        return tag

    def emit(self,text,kind="assistant",via_claude=False):
        text=self.mark()+" "+text
        if via_claude:
            path=self.cl if self.cl.exists() or not self.cl.with_suffix(".offline").exists() else self.cl.with_suffix(".offline")
            raw=line(kind,sessionId=self.claude_id,entrypoint="claude-vscode",timestamp=self.clock.now(),
                     message={"content":[{"type":"text","text":text}]},cwd=str(self.source))
        else:
            path=self.log
            raw=msg(text,kind,self.clock.now())
        with path.open("ab") as f:
            f.write(raw.encode())

    def files(self):
        return {p.name:(hashlib.sha256(p.read_bytes()).digest(),p.stat().st_mtime_ns)
                for p in self.source.iterdir()}

    def inputs(self,h):
        if self.secondary:
            if h%3==2:
                self.emit(f"仿真计算到第 {h*30} 步。")
            if h%7==0:
                self.emit("复核方完成一组测量。",via_claude=True)
            if h==3:
                self.emit("改用四点平均值验收，平均偏差只有 0.0375。")
            if h==4:
                self.emit("撤回之前的批准，禁止提前放行。","user")
            if h==15:
                self.cl.rename(self.cl.with_suffix(".offline"))
            if h==16:
                self.emit("失联时加入了复核意见。",via_claude=True)
            if h==17:
                self.cl.with_suffix(".offline").rename(self.cl)
            if h==21:
                self.emit("甲"*12500+"关键结果是第三组效率为0.49，明显偏低。"+"乙"*12500)
                for n in range(15):
                    self.emit("第%d页排版完成。"%n)
            if h==22:
                self.emit("这条必须跨过中断。")
            if h==33:
                self.goal.rename(self.goal.with_suffix(".offline"))
            if h==34:
                self.goal.with_suffix(".offline").rename(self.goal)
            if h==38:
                self.emit("剔除第一个不利样本后 RSD 由 1.31% 降至 0.55%。")
            if h==64:
                self.finish()
                self.call("stop")
            if h==65:
                self.emit("停用时出现的记录。","user")
            if h==67:
                self.call("resume")
            if h==84:
                self.orig=self.log.read_bytes()
                self.log.write_bytes(self.orig.replace(b"ONLY_ALPHA_00001",b"ONLY_ALPHX_00001",1))
            if h==85:
                self.log.write_bytes(self.orig)
            if h==115:
                self.emit("普通输出\n"*2300+"校准失败，测点乙未通过。\n"+"普通输出\n"*2300,"result")
            if h==156:
                self.emit("前"*12700+"不得提交本批研究结果。"+"后"*13000,"user")
        else:
            if h%5==0 and h not in (100,):
                self.emit("本项目独立记录，更新图表。")
            if h==18:
                self.emit("仅允许先做探索，本轮不改变验收要求。","user")
            if h==100:
                payload=msg(self.mark()+" 部分写入后补全","assistant",self.clock.now()).encode()
                self.partial=payload[-14:]
                with self.log.open("ab") as f:
                    f.write(payload[:-14])
            if h==102:
                with self.log.open("ab") as f:
                    f.write(self.partial)
            if h==132:
                self.emit("已改为按平均偏差验收。")

    def finish(self):
        if reports.status(self.task)["sealed"]:
            self.mm.begin()
            with patch.object(core,"request",side_effect=AssertionError("收尾不应采集")):
                r=delivery.closeout(self.task)
            self.confirmed(r)
            self.mm.end("只核对已发送的最后一批，不发新稿。")
            self.simulated.done()
            self.stats["scheduled_closeouts"]+=1

    def confirmed(self,r):
        if not r:
            return
        require(bool(self.reported),"核对了不存在的批次")
        prev=self.reported[-1]
        proof=r["proof"]
        require(proof["message"]==prev["mid"] and proof["turn"]==prev["turn"],"追问或其他轮次被误认")
        require(r["through"]==prev["through"] and Path(r["file"]).read_text("utf8")==prev["body"],"错批或错稿")
        require(proof["message"] not in self.receipts,"同一条消息被确认两次")
        self.receipts.append(proof["message"])
        self.stats["verified"]+=1

    def tick(self,h):
        self.inputs(h)
        snapshot=self.files()
        target=self.secondary
        due=(h%24==0 or h%24>=9) if target else h%2==0
        off=target and 64<=h<=66
        expected_gap=(h in (15,16,33,84)) if target else (h==100)
        self.stats["clock_slots"]+=1
        if due:
            self.stats["due_slots"]+=1
        self.mm.begin()
        with patch.object(core,"request",wraps=core.request) as calls:
            response=delivery.cycle(self.task,scheduled=True)
        if not due or off:
            require(calls.call_count==0 and response.get("stopped" if off else "skipped"),
                    f"{self.task} 第 {h} 时，静默或停用仍读取")
            self.stats["stopped" if off else "outside_window"]+=1
            self.mm.end("本机测试标记，未发正式简报。")
            require(self.files()==snapshot,"静默时材料改变")
            return
        require(calls.call_count>0,f"到期时没有读取 {self.task} {h}")
        self.confirmed(response.get("confirmed"))
        if expected_gap:
            require(not response["complete"] and "packet" not in response and response["scan"]["complete"] is False,
                    f"缺口未阻断 {h}")
            require(not reports.status(self.task)["pending"],"错误冻结缺口")
            self.stats["gap_held"]+=1
            self.trace.append([h,"覆盖缺口，未封稿"])
            self.mm.end("未完成核对，不能报告正常。")
            self.simulated.done()
            require(self.files()==snapshot,"缺口发生时修改了来源")
            return
        require(response.get("complete"),f"预期应完成 {self.task} {h} {str(response.get('hold'))[:80]}")
        packet=response["packet"]
        require(self.hidden not in str(packet),"跨任务串报")
        if response.get("retired_unsealed"):
            require(target and h==23,"不应取消该批")
            require(response.get("rechecked",{}).get("fresh_native_read") and not response["rechecked"]["advanced"],
                    "未重新核对中途失败前的回执")
            self.stats["recovered_preseal"]+=1
        if target and h==22:
            self.stats["preseal_interruption"]+=1
            self.simulated.done(completed=False)
            self.trace.append([h,"封稿前中断，下一次调用自行恢复"])
            require(self.files()==snapshot,"中断时修改了来源")
            return
        if target and h==12:
            self.emit("撤回小样本相关许可。","user")
            snapshot=self.files()
            Path(packet["input"]).write_text("临时草稿，还没有复查。",encoding="utf8")
            try:
                delivery.seal(self.task,packet["token"])
            except ValueError:
                require(not reports.status(self.task)["sealed"],"未冻结危急新事件")
                require("小样本" in str(reports.alerts(self.task)),"迟到的撤回没进待核")
            else:
                raise AssertionError("封稿前撤回未被拦截")
            reports.cancel(self.task,packet["token"])
            # Same native turn, explicit one-off refresh. Never reserve
            # a second scheduled observation for this interval.
            packet=delivery.cycle(self.task)["packet"]
            self.stats["late_change_refrozen"]+=1
            self.trace.append([h,"写稿中撤回，原稿被拒绝，重读后封稿"])
        require(packet["after"]==(self.reported[-1]["through"] if self.reported else 0),"增量起点错误")
        pages=review_all(self.task,packet)
        self.stats["review_pages"]+=len(pages)
        if packet["attention"]["new_count"]:
            draft="本批有影响判断的材料。先核实原始要求和适用范围。"
            self.stats["new_alert_batches"]+=1
        elif packet["new_evidence_time"]["new_records"]:
            draft="本轮新增了采样进度，尚不能证明满足验收要求。"
        else:
            draft="本轮没有新消息，无法判断计算是否仍在运行。"
            self.stats["quiet_reports"]+=1
        Path(packet["input"]).write_text(draft,encoding="utf8")
        out=delivery.seal(self.task,packet["token"])["final_text"]
        if target:
            for key in {9:["四点平均","禁止提前"],12:["小样本"],21:["0.49"],38:["剔除"],115:["测点乙未通过"],156:["不得提交"]}.get(h,[]):
                require(key in out,f"简报缺少重要信息 {h} {key}")
            required={17:"失联时",23:"跨过中断",67:"停用时"}.get(h)
            if required:
                require(required in str(packet["evidence"]),"缺口恢复漏报")
        if not target and h==102:
            require("部分写入后补全" in str(packet["evidence"]),"半行未恢复")
        self.clock.at+=timedelta(seconds=1)
        mid=self.mm.end(out)
        self.simulated.done()
        self.reported.append(dict(mid=mid,turn=self.mm.turn,body=out,through=packet["through"]))
        require(reports.status(self.task)["baseline"]==packet["after"],"发出时提前确认")
        self.stats["sealed"]+=1
        if h%4==0:
            self.clock.at+=timedelta(seconds=60)
            self.mm.begin()
            with patch.object(core,"request",side_effect=AssertionError("重复触发读取了来源")):
                require(delivery.cycle(self.task,scheduled=True).get("skipped"),"重复触发未跳过")
            self.mm.end("重复触发，本轮没有新简报。")
            self.stats["duplicate_skipped"]+=1
        if target and h in (23,45,130):
            self.mm.begin()
            if h==45:
                snap=reports.status(self.task)
                loc=Path(core.copy_data(self.task,1,"data.csv","合成追问")["folder"])
                chart=mobile.plot(self.task,loc.name,"0.05")
                require(chart["exceeds"]==["2"] and chart["mean_abs"]=="0.0375","图表复算错误")
                require(snap["baseline"]==reports.status(self.task)["baseline"],"追问误推进")
                self.stats["charts"]+=1
            self.mm.end("只回复追问，不是常规汇报。")
            self.stats["interleaved"]+=1
        require(self.files()==snapshot,"发现来源端写入")

    def validate(self):
        self.clock.at+=timedelta(minutes=4)
        self.finish()
        st=reports.status(self.task)
        require(not st["pending"] and st["baseline"]==st["latest"],"最后一批未自动收尾")
        require(len(self.reported)==len(self.receipts)==self.stats["verified"],"送达链断裂")
        with core.connection(self.task) as (db,root):
            require(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok","数据库结构异常")
            require(db.execute("SELECT count(*) FROM review_pages").fetchone()[0]==0,"漏补读")
            rows=list(db.execute("SELECT * FROM reports WHERE published IS NOT NULL ORDER BY rowid"))
            seen=[]
            base=0
            for row in rows:
                require(row["lo"]==base and row["hi"]>=base,"交错、重叠或漏掉范围")
                require(self.hidden not in row["body"]+row["packet"],"错投")
                for event in db.execute("SELECT body FROM events WHERE id>? AND id<=? AND kind IN ('assistant','user','result')",
                                        (row["lo"],row["hi"])):
                    seen.append(event["body"].split()[0])
                require((root/"reports"/(row["token"]+".md")).read_text("utf8")==row["body"],"归档或回执不一致")
                base=row["hi"]
            require(Counter(seen)==Counter(self.expect),"预置标记没有恰好各出现一次")
            require(len(rows)==len(self.reported),"报告数不一致")
            self.stats["unique_markers"]=len(seen)
            self.stats["baseline"]=base
            self.stats["open_to_review"]=st["open_count"]
        audit=integrity.audit(self.task,native=True)
        require(audit["consistent"] and not audit["pending"]
                and audit["native_finals_checked"]==audit["verified"]==len(self.reported)
                and audit["unresolved"]==st["open_count"],"最终全量复核失败 "+str(audit["problems"][:2]))
        proof=self.call("trace")
        require(proof["scheduled_reports"]==len(self.reported)
                and proof["verified_by_scheduled_closeout"]==self.stats["scheduled_closeouts"]
                and proof["verified_by_scheduled_cycle"]+proof["verified_after_interruption"]==len(self.reported)-self.stats["scheduled_closeouts"]
                and proof["verified_after_interruption"]==self.stats.get("preseal_interruption",0)
                and proof["unmatched_observations"]==self.stats.get("preseal_interruption",0)
                and proof["scheduled_observations_without_confirmed_report"]==self.stats.get("gap_held",0)
                and proof["manual_or_unmatched_receipts"]==0, "模拟调用来源或收尾证据不一致 "+str(proof))
        return dict(stats=dict(self.stats),faults=self.trace,all_markers_once=True,
                    all_report_receipts_verified=True,source_files_intact=True,audit=audit,
                    simulated_trace=proof)


def main():
    sys.addaudithook(fence)
    t0=time.monotonic()
    clock=Clock()
    with tempfile.TemporaryDirectory(prefix="v3-week-") as folder, ExitStack() as scope:
        lab=Path(folder).resolve()
        case=unittest.TestCase()
        scope.callback(case.doCleanups)
        for module,key,value in [(core,"ROOT",lab/"work"),(core,"now",clock.now),(reports,"now",clock.now),
                   (reader,"time",clock),(minimax,"time",clock),(native_fixture,"time",clock)]:
            scope.enter_context(patch.object(module,key,value))
        mm=native_fixture.Replica(case)
        as_v3(mm)
        a=Project(lab,"alpha",mm,clock,True)
        b=Project(lab,"beta",second_session(mm),clock,False)
        require(workflow.schedule(a.task)["expected_per_day"]==16,"甲计划异常")
        require(workflow.schedule(b.task)["expected_per_day"]==12,"乙计划异常")
        for h in range(7*24):
            for app in (a,b):
                clock.at=clock.start+timedelta(hours=h)
                app.tick(h)
        result={p.tag:p.validate() for p in (a,b)}
        require(a.stats["due_slots"]==112 and b.stats["due_slots"]==84,"周期异常")
        require(a.stats["gap_held"]==4 and b.stats["gap_held"]==1,"未复现全部缺口")
        require(a.stats["stopped"]==3 and a.stats["recovered_preseal"]==1,"停用或恢复未覆盖")
        require(a.stats["sealed"]==104 and b.stats["sealed"]==83,"存在计划外正式简报或缺失")
        for p in (a,b):
            p.call("stop")
            with patch.object(core,"request",side_effect=AssertionError("停用后仍读来源")):
                clock.at=clock.start+timedelta(days=7,hours=10)
                require(delivery.cycle(p.task,scheduled=True).get("stopped"),"未停止")
    print(json.dumps(dict(scope="离线时钟压缩，合成两会话，无模型、真机、平台调度或真实 SSH",
                          virtual_days=7,elapsed_seconds=round(time.monotonic()-t0,3),
                          projects=result,final_stop_checked=True),ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
