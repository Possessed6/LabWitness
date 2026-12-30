"""CLI for the local monitor. Use python -B monitor.py --help, UTF-8 output."""
from pathlib import Path
import argparse
import json
import sqlite3
import sys
import re
import subprocess
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent/"src"))
from contextlib import nullcontext
import minimax
import delivery
import decisions
import integrity
import run_evidence
import mobile
import core
import reports
import workflow
import reader


def parser():
    ap=argparse.ArgumentParser(description="科研监测 · 本地管理、只读采集与检索")
    sub=ap.add_subparsers(dest="op",required=True)

    def cmd(name,desc,task=True):
        p=sub.add_parser(name,help=desc)
        if task:
            p.add_argument("task",help="监测编号")
        return p

    def source(p):
        p.add_argument("--tool",choices=["claude","codex"],required=True)
        p.add_argument("--host",default="",help="已知的 SSH 别名或 user@host，留空为本机")
        p.add_argument("--home",default="",help="指定工具的会话根目录，例如 ~/.codex 或 ~/.claude")
        p.add_argument("--name",default="",help="对话标题或 ID")

    p=cmd("find","按软件、标题或 ID 查询已授权的来源",False)
    source(p)
    p.add_argument("--parent",default="")
    p=cmd("init","新建本地监测，无自动调度")
    p.add_argument("--project",required=True)
    p.add_argument("--topic",required=True)
    p.add_argument("--title",required=True)
    p.add_argument("--mission",default="待从项目材料和用户要求确认")
    p=cmd("attach","登记明确来源，允许重复添加不同会话")
    source(p)
    p.add_argument("--path",default="",help="明确指定 JSONL 文件，替代标题查找")
    p.add_argument("--root",default="",help="限定已获授权的工程根目录，省略时只读会话")
    p.add_argument("--goal",default="",help="工程内的相对目标文件路径")
    p.add_argument("--share-source",action="store_true",help="经用户允许与其他任务共用此来源")
    p=cmd("handover","核对同会话迁移路径，不自动追随其他日志")
    p.add_argument("source",type=int)
    p.add_argument("--path",required=True)
    p.add_argument("--rebuild",action="store_true",help="用户确认已读内容改变，保留旧历史后整段重建")
    for name,desc in [("disable","停用单条来源"),("enable","重新启用一条来源"),("related","查询此来源直接派生的工作对话")]:
        p=cmd(name,desc)
        p.add_argument("source",type=int)
    p=cmd("scan","采集新事件，不确认汇报")
    p.add_argument("--full",action="store_true",help="读至开始检查时的末尾，适合首次接手")
    p=cmd("config","修改本任务本地设置，需另核对 MiniMax 调度")
    p.add_argument("--interval",type=int,help="分钟")
    p.add_argument("--quiet",help="例如 01:00-09:00 或 off")
    p.add_argument("--mission")
    p.add_argument("--session-id",help="本机 MiniMax 专用会话真实 ID，只可首次设置或核对原值")
    p.add_argument("--style",help="当前对话的汇报风格正文，允许换行")
    for name,desc in [("status","查看本机状态和简报基准"),("stop","禁止本任务后续本地采集"),
                      ("resume","恢复本地采集许可"),("brief","预览当前增量，不影响基准"),
                      ("intake","接手概览，附时间线抽样"),("prepare","冻结一批待发布材料"),
                      ("trace","只读核对已绑定会话的原生定时来源与跨轮回执"),
                      ("closeout","在后一轮只核对最后一批，不采集新材料"),
                      ("platform","只读核实 MiniMax 会话与定时绑定")]:
        cmd(name,desc)
    p=cmd("list","列出本地任务",False)
    p=cmd("alerts","核查独立于发布进度的未结事项")
    p.add_argument("--after",type=int,default=0)
    p.add_argument("--limit",type=int,default=10)
    p=cmd("audit","只核本机历史档案和连续回执，不采集、不确认")
    p.add_argument("--native",action="store_true",help="另只读核对已绑定专用会话的历史最终消息")
    cmd("priority","只读扫描并单列优先事项，不确认、不发消息")
    p=cmd("flag","根据实际原句补充重大线索，不改变原始判断")
    p.add_argument("eid",type=int)
    p.add_argument("--topic",choices=list(reports.TOPICS),required=True)
    p.add_argument("--quote",required=True)
    p=cmd("review","读取被默认材料省略的必要证据，支持续读")
    p.add_argument("token")
    p.add_argument("--after")
    p=cmd("propose","为单条科研事项生成一次性核对句，不直接结案")
    p.add_argument("eid",type=int)
    p.add_argument("--outcome",choices=list(decisions.OUTCOMES),required=True)
    p.add_argument("--scope",required=True)
    p=cmd("confirm","在专用会话中核对用户对具体事项的限定回复")
    p.add_argument("eid",type=int)
    p=cmd("resolve","仅接受同一来源的后续恢复记录")
    p.add_argument("eid",type=int)
    p.add_argument("--ref",type=int,required=True)
    p.add_argument("--reason",required=True)
    p=cmd("cycle","单轮检查上批回执、只读扫描并准备新一批，不自行调度")
    p.add_argument("--scheduled",action="store_true",help="仅核对本次外部唤起的静默时段与已执行时段，不创建定时")
    p.add_argument("--full",action="store_true")
    p=cmd("seal","在当前 MiniMax 轮次发出前固定本地草稿及下轮摘要")
    p.add_argument("token")
    p.add_argument("--summary",default="")
    p.add_argument("--plain",action="store_true",help="成功时标准输出只有应在本会话原样发送的正文")
    p.add_argument("--mobile",action="store_true",help="兼容旧版，自动接入的监测按科研简报规范执行")
    p.add_argument("--research",action="store_true",help="手动任务使用科研简报，自动接入任务默认启用")
    p=cmd("reconcile","核对前一轮平台最终消息")
    p.add_argument("token",nargs="?")
    p=cmd("ack","已停用的旧接口，只返回迁移提示")
    p.add_argument("token")
    p.add_argument("--summary",required=True)
    p.add_argument("--posted",action="store_true",required=True)
    p.add_argument("--readback-session",help="已停用")
    p.add_argument("--reviewed-wording",action="store_true",help="已停用")
    p=cmd("cancel","取消待发布批次，不移动基准")
    p.add_argument("token")
    cmd("schedule","按本地频率生成供 MiniMax 核对的定时建议，不创建任务")
    cmd("receipt","待发批次与对照用正文，不推进基准")
    cmd("previous","上一次确认发布的正式简报")
    p=cmd("timeline","首次接手的分段索引，按来源和日期分页")
    p.add_argument("--after",type=int,default=0)
    p.add_argument("--days",type=int,default=12)
    p=cmd("page","按事件编号和类型分页")
    p.add_argument("--after",type=int,default=0)
    p.add_argument("--through",type=int)
    p.add_argument("--kind")
    p.add_argument("--src",type=int)
    p.add_argument("--limit",type=int,default=10)
    p=cmd("evidence","取一条本地证据的指定片段")
    p.add_argument("eid",type=int)
    p.add_argument("--start",type=int,default=0)
    p=cmd("search","查证据、历史简报和档案")
    p.add_argument("query")
    p.add_argument("--limit",type=int,default=3)
    p=cmd("remember","追加有据可查的结论、决策或更正")
    p.add_argument("--category",choices=["目标","决定","争议","结论","否定","更正","文献","里程碑"],required=True)
    p.add_argument("--topic",required=True)
    p.add_argument("--body",required=True)
    p.add_argument("--refs",help="逗号分隔的本地事件编号",required=True)
    p.add_argument("--supersedes",type=int)
    p=cmd("cache","复制已登记项目内的单个结果表或图片至本地追问目录")
    p.add_argument("source",type=int)
    p.add_argument("relative")
    p.add_argument("--label",default="追问")
    p=cmd("plot","用本任务已缓存的冷却效率表生成手机竖图")
    p.add_argument("folder",help="追问目录名，不包含上层路径")
    p.add_argument("--limit",required=True,help="明确的逐点绝对差限值")
    p.add_argument("--retest",action="append",metavar="位置",help="附加需复核的位置，可多次指定，不删数据或清除已有提示")
    p=cmd("question","为已有缓存的追问建立独立输出目录")
    p.add_argument("label")
    return ap


def run(a):
    op=a.pop("op")
    if op=="seal":
        a.pop("plain",None)
    if op=="find":
        return core.locate(**a)
    if op=="list":
        rows=[]
        for f in sorted((core.ROOT/"projects").glob("*/*/monitors/*/monitor.sqlite3")):
            s=reports.status(f.parent.name)
            rows.append({k:s[k] for k in ("project","topic","task","title","enabled","schedule_minutes","last_published","pending","open_count","baseline","latest")})
        return rows
    task=a.pop("task")
    if op=="init":
        return core.create(task,**a)
    if op=="attach":
        return core.attach(task,**a)
    if op=="scan":
        return core.scan(task,0 if a["full"] else 4)
    if op=="platform":
        s=reports.status(task)
        core.unique_session(task,s["session_id"])
        result=minimax.audit(s["session_id"],core.ROOT)
        result["local_enabled"]=s["enabled"]
        result["pause_required"]=bool(not s["enabled"] and result["active"])
        return result
    if op in ("stop","resume","config","enable","disable"):
        lock=core.registry() if op=="config" and a.get("session_id") else nullcontext()
        with lock, core.connection(task,True,True) as (db,d):
            if op in ("stop","resume"):
                core.invalidate(db)
                core.put(db,"enabled",int(op=="resume"))
            elif op in ("enable","disable"):
                if not db.execute("UPDATE sources SET active=? WHERE id=?",(int(op=="enable"),a["source"])).rowcount:
                    raise ValueError("未知来源")
                core.invalidate(db)
                core.event(db,a["source"],"binding","停用来源" if op=="disable" else "恢复来源")
            else:
                if a["interval"] is not None and not 1<=a["interval"]<=10080:
                    raise ValueError("间隔应在 1 至 10080 分钟")
                hm=r"(?:[01]\d|2[0-3]):[0-5]\d"
                if a["quiet"] is not None and not re.fullmatch("off|"+hm+"-"+hm,a["quiet"]):
                    raise ValueError("静默时段为 HH:MM-HH:MM 或 off")
                if a.get("session_id") is not None:
                    sid=a["session_id"]
                    if not re.fullmatch(r"mvs_[a-zA-Z0-9_-]{8,128}",sid):
                        raise ValueError("需提供真实的 MiniMax 会话 ID")
                    if core.get(db,"session_id") not in ("",sid):
                        raise ValueError("本任务已有不同专用会话，不能覆盖")
                    core.unique_session(task,sid)
                    minimax.locate(sid,core.ROOT)
                    role=minimax.agent(sid)
                    if core.get(db,"agent",role)!=role:
                        raise ValueError("专用会话角色发生变化")
                    if role not in ("research-monitor-v2","research-monitor-v3") and not (
                            task.startswith("trial-") and core.get(db,"project")=="demo"):
                        raise ValueError("正式监测只允许专用监测角色")
                    core.put(db,"agent",role)
                    if not core.get(db,"session_id") and reports.pending(db):
                        raise ValueError("先取消未绑定会话时生成的旧批次")
                    core.put(db,"session_id",sid)
                mission=reader.safe(a["mission"]) if a["mission"] is not None else None
                if mission is not None and not 1<=len(mission)<=2400:
                    raise ValueError("任务目标限 1 到 2400 字")
                if (mission is not None and mission!=core.get(db,"mission")) or a["style"] is not None:
                    core.invalidate(db)
                    core.log_action(db,"configuration_changed",
                                    mission_changed=mission is not None,style_changed=a["style"] is not None)
                if mission is not None and mission!=core.get(db,"mission"):
                    core.event(db,None,"objective","本地监测目标已调整为「"+mission+"」。原要求「"+core.get(db,"mission")+"」。")
                for key in ("interval","quiet","mission"):
                    if a[key] is not None:
                        core.put(db,key,reader.safe(a[key]))
                if a["style"] is not None:
                    a["style"]=reader.safe(a["style"])
                    if not 1<=len(a["style"].strip())<=3200:
                        raise ValueError("请提供 1–3200 字的项目规范")
                    temp=d/("style-"+core.uuid.uuid4().hex+".tmp")
                    core.exclusive(temp,a["style"])
                    temp.replace(d/"style.md")
        result=reports.status(task)
        if op=="stop":
            result["platform"]="本地已停止，仍须由 MiniMax 原生暂停并以 platform 核实。无批次被确认。"
        return result
    if op=="question":
        with core.connection(task,True) as (db,d):
            return {"output":str(core.query_folder(d,a["label"])/"figures")}
    if op=="cache":
        return core.copy_data(task,a["source"],a["relative"],a["label"])
    if op=="prepare":
        return reports.prepare(task)
    if op in ("intake","brief"):
        return reports.brief(task,deep=(op=="intake"))
    methods={"trace":run_evidence.trace,"closeout":delivery.closeout,"audit":integrity.audit,"priority":reports.priority,"flag":reports.flag,
             "propose":decisions.propose,"confirm":decisions.confirm,"review":reports.review,
             "plot":mobile.plot,"related":core.related,"handover":core.handover,"seal":delivery.seal,
             "reconcile":delivery.reconcile,"cycle":delivery.cycle,"resolve":reports.resolve,
             "schedule":workflow.schedule,"timeline":workflow.timeline,"receipt":workflow.receipt,
             "previous":workflow.previous,"status":reports.status,"alerts":reports.alerts,"ack":reports.ack,"cancel":reports.cancel,
             "page":reports.page,"evidence":reports.evidence,"search":reports.search,"remember":reports.record}
    return methods[op](task,**a)


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        args=vars(parser().parse_args())
        plain=args.get("op")=="seal" and args.get("plain")
        result=run(args)
        if plain:
            sys.stdout.write(result["final_text"])
        else:
            print(json.dumps(result,ensure_ascii=False,indent=2))
        if isinstance(result,dict) and result.get("complete") is False:
            sys.exit(2)
    except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError) as e:
        print(json.dumps(dict(error=reader.safe(str(e))),ensure_ascii=False))
        sys.exit(1)
