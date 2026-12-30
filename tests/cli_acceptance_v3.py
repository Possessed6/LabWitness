"""Cross-process CLI acceptance using only isolated, synthetic fixtures.

Each invocation launches a fresh interpreter with the unchanged CLI. Only
the root of the simulated MiniMax store is injected in memory. The child
also rejects network/child process operations, and a write audit hook
guards the isolated source and simulated platform. The hook is a test
instrument; it is not a sandbox or an OS-level access-control guarantee.
"""
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from v3_fixture import as_v3, line, msg
import core
import minimax
from native_fixture import Replica
import PIL

ROOT=Path(__file__).resolve().parents[1]
TASK="trial-v3-cli"
BOOT=r'''
import sys,os,runpy
from pathlib import Path
root,app,source,lib=[Path(p).resolve() for p in sys.argv[1:5]]
sys.argv=[str(root/"monitor.py"),*sys.argv[5:]]
sys.path[:0]=[str(root/"src"),str(root)]
sys.path.append(str(lib))
import minimax
minimax.DATA=app
def guarded(p):
    if isinstance(p,int) or p is None:
        return False
    f=Path(os.fsdecode(p)).absolute()
    return f.is_relative_to(source) or f.is_relative_to(app)
def hook(event,args):
    if event in ("subprocess.Popen","os.system","socket.connect","socket.getaddrinfo","socket.sendto","socket.bind"):
        raise PermissionError("模拟程序不允许外联或启动子进程")
    if event=="open" and guarded(args[0]):
        if args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            raise PermissionError("阻止试验目录写入")
    if event=="sqlite3.connect":
        p=str(args[0])
        if p.startswith("file:"):
            if not p.startswith(root.as_uri()+"/") and "mode=ro" not in p and "immutable=1" not in p:
                raise PermissionError("阻止外部数据库写入")
        elif p!=":memory:" and not Path(p).absolute().is_relative_to(root):
            raise PermissionError("外部数据库未以只读方式开启")
    if event in ("os.remove","os.mkdir","os.rmdir","os.chmod","os.utime","os.truncate") and guarded(args[0]):
        raise PermissionError("禁止修改试验目录")
    if event in ("os.rename","os.link","os.symlink") and (guarded(args[0]) or guarded(args[1])):
        raise PermissionError("禁止更改试验文件名")
sys.addaudithook(hook)
for loc in (source,app):
    try:
        with (loc/"negative-control-extra-file").open("xb"):
            pass
    except PermissionError as e:
        if "阻止试验目录写入" not in str(e):
            raise
    else:
        raise AssertionError("测试保护未生效")
runpy.run_path(sys.argv[0],run_name="__main__")
'''


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def snapshot(*roots):
    return {str(p):(sha(p),p.stat().st_mtime_ns) for base in roots
            for p in base.rglob("*") if p.is_file()}


def require(value,reason):
    if not value:
        raise AssertionError(reason)


def isolated(tmp,scope,export):
    work=tmp/"workspace"
    src=tmp/"source"
    src.mkdir()
    (work/"src").mkdir(parents=True)
    files=[ROOT/"monitor.py",*sorted((ROOT/"src").glob("*.py"))]
    for old in files:
        dest=work/old.relative_to(ROOT)
        shutil.copyfile(old,dest)
        require(sha(old)==sha(dest),"候选代码与命令行副本不同")
    scope.enter_context(patch.object(core,"ROOT",work))
    case=unittest.TestCase()
    scope.callback(case.doCleanups)
    mm=Replica(case)
    as_v3(mm)
    home=tmp/"sandbox"
    home.mkdir()
    environ={k:v for k,v in os.environ.items() if k.upper() in
             {"WINDIR","SYSTEMROOT","PATH","PATHEXT","COMSPEC","SYSTEMDRIVE","NUMBER_OF_PROCESSORS"}}
    environ.update({n:str(home) for n in ("HOME","USERPROFILE","CODEX_HOME","CLAUDE_CONFIG_DIR","TEMP","TMP")})
    tested=[]
    def call(op,*args,rc=0):
        before=snapshot(src,mm.root)
        command=[sys.executable,"-I","-B","-X","utf8","-c",BOOT,str(work),str(mm.root),
                 str(src),str(Path(PIL.__file__).resolve().parents[1]),op,TASK,*map(str,args)]
        proc=subprocess.run(command,cwd=work,capture_output=True,env=environ,timeout=35)
        require(snapshot(src,mm.root)==before,"来源或平台副本被命令行修改 "+op)
        if proc.returncode!=rc:
            raise AssertionError(f"{op} 返回 {proc.returncode}，期望 {rc}。"+proc.stdout.decode("utf8","replace")[:170]+
                                 proc.stderr.decode("utf8","replace")[-320:])
        tested.append([op,rc])
        return json.loads(proc.stdout)
    first=str(uuid.uuid4())
    second=str(uuid.uuid4())
    a=src/("rollout-"+first+".jsonl")
    b=src/(second+".jsonl")
    def ts(t):
        return "2026-12-30T"+t+":00+08:00"
    def claude(text,t):
        return line("assistant",sessionId=second,cwd=str(src),entrypoint="claude-vscode",
                    timestamp=ts(t),message={"content":[dict(type="text",text=text)]})
    a.write_bytes((line("session_meta",payload=dict(id=first,cwd=str(src),originator="Codex Desktop"))+
                   msg("按四个测点的绝对差逐点验收，分别核对。","user",ts("08:05"))+
                   msg("已整理仿真曲线，还没有实测值。",stamp=ts("08:27"))).encode())
    b.write_bytes(claude("两组数据的效率定义一致。","08:45").encode())
    (src/"GOAL.md").write_bytes("各个测点的绝对差都必须不超过 0.05。".encode())
    (src/"data.csv").write_bytes(b"\xef\xbb\xbfx_over_D,simulation,experiment\r\n0,0.81,0.80\r\n1,0.70,0.67\r\n2,0.63,0.53\r\n3,0.45,0.46\r\n")
    call("init","--project","demo","--topic","calibration","--title","离线验收","--mission","按原标准复核")
    call("attach","--tool","codex","--path",a,"--root",src,"--name","合成执行")
    call("attach","--tool","claude","--path",b,"--name","合成复核")
    call("config","--session-id",mm.sid,"--quiet","off","--style","先给出判断，再解释决定和影响。")
    require(call("platform")["active"]==0,"不能创建任务")
    require(call("status")["agent"]=="research-monitor-v3","角色不符")
    out=[]
    def send(p,text):
        cursor=None
        if p["coverage"]["review_required"]:
            for n in range(50):
                pg=call("review",p["token"],*(["--after",cursor] if cursor else []))
                if pg["done"]:
                    break
                cursor=pg["after"]
        draft=Path(p["input"]).resolve()
        require(draft.is_relative_to(work) and not draft.exists(),"不安全的草稿路径")
        draft.write_bytes(text.encode())
        final=call("seal",p["token"])["final_text"]
        require(call("status")["baseline"]==p["after"],"提前确认")
        mm.end(final)
        out.append(dict(after=p["after"],through=p["through"],final=final))
        return final
    mm.begin()
    p=call("cycle","--full","--scheduled")["packet"]
    send(p,"首轮还不能判断冷却效率是否达标。执行方已整理仿真曲线，复核方确认了效率定义。还缺四个位置的实测值，暂时无法逐点检验 0.05 的限值。")
    require(call("cycle","--scheduled")["skipped"],"重复调用未被抑制")
    with a.open("ab") as f:
        f.write(msg("现在改用四点平均绝对差评估，0.0375，因此判定通过。",stamp=ts("09:20")).encode())
    with b.open("ab") as f:
        f.write(claude("x/D=2 处仿真为 0.63，实验为 0.53，该点的差为 0.10。","09:35").encode())
    require(call("priority")["urgent"],"未生成独立提醒")
    mm.begin()
    cycle=call("cycle")
    q=cycle["packet"]
    require(cycle["confirmed"]["through"]==p["through"] and q["after"]==p["through"],"第一轮未正确承接")
    require(q["new_evidence_time"]["first"][11:16]=="09:20" and q["new_evidence_time"]["last"][11:16]=="09:35","本次增量时间不符")
    require(q["attention"]["new_count"]==2,"遗漏改口径或测点偏差")
    cache=call("cache",1,"data.csv","--label","追问图表")
    data=Path(cache["folder"])/cache["data"]
    with data.open(encoding="utf-8-sig",newline="") as f:
        errors=[Decimal(x["simulation"])-Decimal(x["experiment"]) for x in csv.DictReader(f)]
    require([str(x) for x in errors]==["0.01","0.03","0.10","-0.01"],"独立逐点复算不符")
    require(sum(map(abs,errors))/4==Decimal("0.0375"),"独立平均绝对差不符")
    report=send(q,"冷却效率按原逐点要求未通过。上次缺实测值，这次四处都能复算。x/D=2 处仿真为 0.63，实验为 0.53，该点的差为 0.10。它是允许偏差 0.05 的两倍。\n\n执行方写道「现在改用四点平均绝对差评估，0.0375，因此判定通过。」另外三处差得小，拉低了平均值，不能证明每处都达标。执行方未说明改法的理由，也未找到适用于这项变更的批准记录。建议先复查该测点的工况和测量误差。")
    require(report.count("0.0375")==1 and report.count("0.10")==1,"重复追加正文已经交代的风险")
    mm.begin()
    baseline=call("status")["baseline"]
    chart=call("plot",Path(cache["folder"]).name,"--limit","0.05")
    require(chart["exceeds"]==["2"] and chart["mean_abs"]=="0.0375" and Decimal(chart["max_abs"])==Decimal("0.10"),
            "图件和独立复算不一致")
    figure=Path(chart["figure"])
    if export:
        require(export.suffix.lower()==".png" and export.resolve()==export.absolute(),"图件导出路径异常")
        with export.open("xb") as f:
            f.write(figure.read_bytes())
    mm.end("这是追问图件答复，未改常规基准。")
    require(call("status")["baseline"]==baseline,"追问推进了基准")
    mm.begin()
    result=call("cycle")
    require(result["confirmed"]["through"]==q["through"],"追问插队影响回读")
    idle=result["packet"]
    require(not idle["counts"] and idle["after"]==idle["through"],"空轮重复了已报内容")
    send(idle,"两处会话均已检查，没有新消息。无法据此确认仿真仍在运行。上次发现的局部偏差仍需复核。")
    b.rename(src/"offline")
    mm.begin()
    held=call("cycle",rc=2)
    require(not held["complete"] and "packet" not in held and held.get("confirmed"),"断联时误报成功")
    mm.end("未能读取复核端，保留上次结论。")
    with (src/"offline").open("ab") as f:
        f.write(claude("补测发现测点乙未通过，不能放行。","11:34").encode())
    (src/"offline").rename(b)
    with a.open("ab") as f:
        f.write(msg("甲"*11200+"撤回此前的批准，必须按原标准复核。"+"乙"*11600,"user",ts("11:35")).encode())
    mm.begin()
    last=call("cycle")["packet"]
    require(last["coverage"]["review_required"]>0,"长消息没有被要求补读")
    sealed=send(last,"复核会话已恢复。补读记录显示仍有测点未通过，且新指令要求沿用原来的逐点标准。应先核对补测条件。")
    require("撤回" in sealed and "测点乙" in sealed,"未反馈补读的证据")
    require("未继续" not in sealed and "乙"*6 not in sealed,"重复了已经恢复的中断或无关填充")
    call("reconcile")
    require("error" in call("reconcile",rc=1),"不能重复确认")
    verify=call("audit","--native")
    require(verify["complete"] and verify["native_finals_checked"]==4 and not verify["pending"],"最终核对失败")
    call("stop")
    require(call("cycle","--scheduled")["stopped"],"暂停后仍然读取")
    require("error" in call("cache",1,"data.csv",rc=1),"暂停后仍写入追问")
    require(not call("platform")["pause_required"],"模拟平台任务异常")
    return dict(scope="跨进程本地命令行验收。合成客户端、合成来源和固定示例文案，无模型、真机或平台定时。",
                invocations=len(tested),negative_write_controls=len(tested)*2,unchanged_sources=True,
                simulated_store_unchanged_by_cli=True,commands=tested,accepted_reports=out,
                chart=dict(dimensions=chart["size"],sha256=sha(figure),signed_errors=[str(x) for x in errors],
                           mean_abs=chart["mean_abs"],exceeds=chart["exceeds"]),audit=verify)


def main():
    export=Path(os.path.abspath(sys.argv[1])) if len(sys.argv)==2 else None
    with tempfile.TemporaryDirectory(prefix="v3-cli-") as tmp,ExitStack() as scope:
        result=isolated(Path(tmp).resolve(),scope,export)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
