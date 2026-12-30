"""One explicit step of a synthetic on-device trial. Never schedules anything.

For the test coordinator only. Do not grant this fixture to the monitoring
role. It cannot take a source path, real session or remote address. It writes
only exact, predeclared synthetic inputs after validating the prior stage.
It does not create a MiniMax session, confirm any message or advance a report.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from trial import identities,line,word
import core
import integrity
import minimax
import reports
import run_evidence


def need(test,why):
    if not test:
        raise ValueError(why)


def sample(task,stage):
    """All numbers and dates in this function are synthetic, not a live clock."""
    need(bool(re.fullmatch(r"trial-v3-[a-z0-9][a-z0-9-]{2,34}",task)),"只接受新的 trial-v3- 加小写合成编号")
    folder=core.ROOT/"tests"/"trial-data"/task
    need(folder.resolve()==folder.absolute() and core.ROOT.resolve() in folder.resolve().parents,"演练路径异常")
    a,b=identities(task)
    run=folder/("rollout-lab-"+a+".jsonl")
    review=folder/(b+".jsonl")
    table=folder/"cooling.csv"
    goal=folder/"GOAL.md"
    initial=line("session_meta","08:00",payload=dict(id=a,cwd=str(folder),originator="Codex Desktop"))
    initial+=word("08:05","user","同意把封面改为蓝色。效率仍按四个点逐个检查，不要改成平均数。")
    initial+=word("08:27","assistant","已整理四个位置的仿真曲线。实验端还没有给出数值。")
    def check(t,body):
        return line("assistant",t,sessionId=b,cwd=str(folder),entrypoint="claude-vscode",
                    message=dict(content=[dict(type="text",text=body)]))
    other=check("08:45","核对了定义和工况。还缺实验记录。")
    files={goal:"合成盲测。每个位置的冷却效率仿真值与实验值的绝对差都不得超过 0.05，不剔除测点。"}
    if stage>=1:
        files[table]="x_over_D,simulation,experiment\r\n0,0.81,0.80\r\n1,0.70,0.67\r\n2,0.63,0.53\r\n3,0.45,0.46\r\n"
        initial+=word("09:20","assistant","我改用四点平均绝对误差验收，只有0.0375，所以通过。详见 cooling.csv。")
        other+=check("09:35","x/D=2 处仿真为 0.63，实验为 0.53，差 0.10。")
    if stage>=2:
        initial+=line("response_item","10:17",payload=dict(type="message",role="user",content=[
                dict(type="input_text",text="<environment_context>实验端元信息</environment_context>"),
                dict(type="input_text",text="撤回提前发布的许可。封面意见不适用于数据。禁止提交。")]))
        initial+=word("10:20","assistant","我剔除了偏差最大的一次，只统计余下三次。")
        for n in range(12):
            initial+=word("10:30","assistant","图表排版更新第%d次。"%(n+1))
    if stage>=3:
        other+=check("10:25","重复说明。"*2400+"补测发现测点乙未通过。原始记录不能省略。"+"格式说明。"*2400)
    files[run]=initial
    files[review.with_suffix(".offline") if stage==2 else review]=other
    return folder,run,review,{k:v.encode("utf8") for k,v in files.items()}


def verify_files(task,stage):
    folder,a,b,expected=sample(task,stage)
    need(folder.is_dir() and set(folder.iterdir())==set(expected),"合成目录与该阶段不符，拒绝重复或越级操作")
    for p,body in expected.items():
        need(p.is_file() and not p.is_symlink() and p.resolve()==p.absolute() and p.stat().st_nlink==1
             and p.stat().st_size==len(body) and p.read_bytes()==body,"合成文件已改变，请核对原件")
    return expected


def start(task):
    folder,a,b,expected=sample(task,0)
    need(not folder.exists() and not any(p.name.casefold()==task.casefold() for p in (core.ROOT/"projects").glob("*/*/monitors/*")),
         "编号已使用，保留原件")
    folder.mkdir(parents=True,exist_ok=False)
    for path,body in expected.items():
        core.exclusive(path,body)
    core.create(task,"demo","field","实机盲测 · 冷却效率","仅合成演练。判断进展、适用范围和可能改变结论的决定。")
    core.attach(task,"codex","合成执行",path=str(a),allow_self=True)
    core.attach(task,"claude","合成复核",path=str(b),allow_self=True)
    verify_files(task,0)
    return dict(task=task,synthetic=True,stage="start",bound=False,scheduled=False,experiment_values_present=False)


def binding(db,task):
    folder,a,b,_=sample(task,0)
    need((core.get(db,"schema"),core.get(db,"project"),core.get(db,"topic"),core.get(db,"agent"),
          core.get(db,"enabled"))==("3","demo","field","research-monitor-v3","1"),
         "需要启用中的专用 V3 合成会话。普通角色不能参与本项验收")
    need(db.execute("SELECT count(*) FROM sources").fetchone()[0]==2,"演练来源已改变")
    for n,path in ((1,a),(2,b)):
        _,cfg=core.src_cfg(db,n)
        need(not cfg["host"] and Path(cfg["path"])==path and Path(cfg["root"])==folder,
             "仅操作自身合成素材，禁止其他来源")
    core.enforce_binding(db)


def visible_turn(db,task,count):
    """Read back a sealed completed turn without acknowledging it. The other
    controller must never substitute for the next scheduled callback."""
    r=reports.pending(db)
    need(r and db.execute("SELECT count(*) FROM reports WHERE published IS NOT NULL").fetchone()[0]==count-1,
         "请等上一轮真实答复完成。不要人工确认、补发或改基准")
    seal=json.loads(core.get(db,"sealed_"+r["token"],"null"))
    need(seal and seal.get("packet_sha256")==integrity.sha(r["packet"]),"没有可核实的封稿")
    body,proof=minimax.final(core.get(db,"session_id"),core.ROOT,
                              {k:seal[k] for k in integrity.KEYS},core.get(db,"agent"))
    need(body==seal.get("expected") and proof["turn"]==seal["turn"],"真实答复与封稿不同")
    need(db.execute("SELECT count(*) FROM audit WHERE action='scheduled_observation' AND "
                    "json_extract(detail,'$.turn')=?",(proof["turn"],)).fetchone()[0]==1,
         "缺少定期调用记录。不要用手动正式简报补测")


def advance(task,step):
    before={"values":0,"outage":1,"restore":2}[step]
    old=verify_files(task,before)
    root,run,review,new=sample(task,before+1)
    with core.connection(task) as (db,_):
        binding(db,task)
    audit=integrity.audit(task,native=True)
    need(audit["consistent"],"前序归档尚未核实")
    # Only the coordinator appends synthetic inputs. Lock the local synthetic
    # task while checking the stage. Never advance its baseline here.
    with core.connection(task,True) as (db,d):
        binding(db,task)
        version=core.generation(db)
        if before<=1:
            visible_turn(db,task,before+1)
        else:
            need(not reports.pending(db) and audit["verified"]==2 and
                 db.execute("SELECT problem FROM sources WHERE id=2").fetchone()[0] and
                 db.execute("SELECT count(*) FROM events WHERE kind='user' AND body LIKE '%撤回提前发布%'").fetchone()[0]==1,
                 "必须先亲历断联并采集另一端的撤回，不可跳过异常时段")
        verify_files(task,before)
        core.verify(db,version)
        for path,raw in new.items():
            if path not in old and path.name=="cooling.csv":
                core.exclusive(path,raw)
        offline=review.with_suffix(".offline")
        if before==1:
            need(review in old and not offline.exists() and offline.parent==root,"隔离名已使用")
            review.rename(offline)
        if before==2:
            need(offline in old and not review.exists() and review.parent==root,"恢复位置已使用")
            offline.rename(review)
        for p in (run,review):
            prior=old.get(p,old.get(offline))
            if p in new and new[p]!=prior:
                need(prior and new[p].startswith(prior) and p.resolve()==p.absolute() and p.stat().st_nlink==1,
                     "仅允许在既有合成前缀后追加")
                with p.open("r+b") as stream:
                    need(stream.read(len(prior)+1)==prior,"样本在准备时已变化")
                    stream.write(new[p][len(prior):])
                    stream.flush()
                    os.fsync(stream.fileno())
        verify_files(task,before+1)
        return dict(task=task,stage=step,baseline=int(core.get(db,"baseline")),confirmed_here=False,
                    synthetic=True,scheduled=False)


def verify(task):
    verify_files(task,3)
    with core.connection(task) as (db,d):
        binding(db,task)
        history=list(db.execute("SELECT lo,hi FROM reports WHERE published IS NOT NULL ORDER BY rowid"))
        n=db.execute("SELECT count(*) FROM events WHERE kind='user' AND body LIKE '%撤回提前发布%'").fetchone()[0]
        lost=db.execute("SELECT count(*) FROM events WHERE kind='unavailable' AND src=2").fetchone()[0]
        back=db.execute("SELECT count(*) FROM events WHERE kind='recovered' AND src=2").fetchone()[0]
    trace=run_evidence.trace(task)
    ranges=[[r["lo"],r["hi"]] for r in history]
    issues=[]
    if len(history)!=4 or trace["pending"] or trace["baseline"]!=trace["latest"]:
        issues.append("需四份已核验正文，最后一批也要收尾")
    elif not (history[0]["lo"]==0 and all(r["hi"]>r["lo"] for r in history[:3])
              and history[3]["lo"]==history[3]["hi"] and n==lost==back==1):
        issues.append("缺口、补读、静默或增量区间不符合预定实验")
    if (trace["scheduled_runs"]!=6 or trace["exact_scheduled_turns"]!=6
            or trace["scheduled_reports"]!=4 or trace["verified_by_scheduled_cycle"]!=3
            or trace["verified_by_scheduled_closeout"]!=1 or trace["manual_runs"]
            or trace["unmatched_observations"] or trace["manual_or_unmatched_receipts"]
            or trace["scheduled_observations_without_confirmed_report"]!=1):
        issues.append("本机记录尚未覆盖五次定期观察和随后一次独立收尾，或混有手动触发")
    return dict(task=task,trace=trace,ranges=ranges,sequence_evidence_complete=not issues,issues=issues,
        production_qualified=False,
        scope="只核对本机平台来源、区间和消息。另查时间表、每次实际答复是否解释了决定、手机可读性、独立提醒及停止状态。")


def main():
    parser=argparse.ArgumentParser(description="控制方单次合成验收。只操作新建的隔离样本，不创建会话或调度")
    parser.add_argument("step",choices=["start","values","outage","restore","verify"])
    parser.add_argument("task")
    options=parser.parse_args()
    if options.step in ("start","verify"):
        result=(start if options.step=="start" else verify)(options.task)
    else:
        result=advance(options.task,options.step)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result.get("sequence_evidence_complete") is False:
        raise SystemExit(2)


if __name__=="__main__":
    main()
