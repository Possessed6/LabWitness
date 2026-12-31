"""Read-only verification of local coverage and publication records.

Checks accidental changes and consistency between independent materials.
This is not a digital signature and cannot attest a user, phone or scheduler.
"""
import hashlib
import json
import sqlite3

import core
import minimax
import reader

KEYS=("session_id","turn","request_id","request_ms","sealed_ms","request_offset","identity")


def proof_fields(record):
    # Preserve the exact V2/V3 receipt shape when there is no cron evidence.
    fields={k:record[k] for k in KEYS}
    if "cron" in record:
        fields["cron"]=record["cron"]
    return fields


def sha(value):
    return hashlib.sha256(value.encode("utf8") if isinstance(value,str) else value).hexdigest()


def required_hash(ids):
    return sha(core.dump(sorted(ids)))


def check_reviews(db,token,coverage):
    """Only an acknowledged page counts. Its exact offsets must cover the
    corresponding full stored event, starting at 0, with no gaps."""
    ids=[]
    current=None
    pos=full=0
    for r in db.execute("""SELECT v.eid,v.start,v.finish,length(e.body) n
            FROM review_log v LEFT JOIN events e ON v.eid=e.id WHERE token=? ORDER BY v.eid,v.start""",(token,)):
        if r["eid"]!=current:
            if pos!=full:
                raise ValueError("补读记录末段缺失")
            current=r["eid"]
            ids.append(current)
            pos,full=0,r["n"]
        if full is None or r["start"]!=pos or not pos<r["finish"]<=full:
            raise ValueError("补读记录缺段或重叠")
        pos=r["finish"]
    if (pos!=full or len(ids)!=coverage["review_required"]
            or required_hash(ids)!=coverage["required_hash"]):
        raise ValueError("补读数量或清单不匹配，不能跳过必要证据")
    if db.execute("SELECT 1 FROM review_pages WHERE token=? LIMIT 1",(token,)).fetchone():
        raise ValueError("已发布批次仍有未核对的补读页")
    return len(ids)


def _verify(db,folder,row):
    token=row["token"]
    seal=json.loads(core.get(db,"sealed_"+token,"null"))
    receipt=json.loads(core.get(db,"receipt_"+token,"null"))
    if not seal or not receipt or not row["body"] or not row["published"] or row["cancelled"]:
        raise ValueError("汇报封稿或确认记录缺失")
    path=folder/"reports"/(token+".md")
    if (not reader.under(path,folder) or path.resolve()!=path.absolute() or not path.is_file()
            or path.stat().st_nlink!=1 or path.stat().st_size>100000
            or path.read_bytes()!=row["body"].encode("utf8")):
        raise ValueError("正式归档缺失、内容不符或路径异常")
    packet=json.loads(row["packet"])
    if (packet["version"]!=3 or packet["task"]!=core.get(db,"task")
            or packet["session_id"]!=core.get(db,"session_id") or packet["session_id"]!=seal["session_id"]
            or packet["token"]!=token or packet["after"]!=row["lo"] or packet["through"]!=row["hi"]
            or packet["generated"]!=row["stamp"] or receipt["through"]!=row["hi"] or receipt["token"]!=token
            or seal.get("packet_sha256")!=sha(row["packet"]) or seal["expected"]!=row["body"]
            or receipt["sha256"]!=sha(row["body"]) or proof_fields(seal)!=proof_fields(receipt)):
        raise ValueError("汇报范围、冻结证据、正文或回执校验失败")
    delivered=db.execute("SELECT * FROM delivered WHERE token=?",(token,)).fetchone()
    if not delivered or tuple(delivered[k] for k in ("session","turn","message"))!=tuple(
            receipt[k] for k in ("session_id","turn","message")):
        raise ValueError("回执与已用消息登记不符")
    if not row["lo"]<=row["hi"] or row["hi"]-row["lo"]!=sum(packet["counts"].values()):
        raise ValueError("汇报记录区间有缺口")
    return check_reviews(db,token,packet["coverage"])


def guard(db,folder):
    """Check the latest confirmed baseline before trusting its context.
    Full archive verification is deliberately kept off the hourly path."""
    if core.get(db,"schema")!="3":
        return
    try:
        row=db.execute("SELECT * FROM reports WHERE published IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        if row:
            _verify(db,folder,row)
        if int(core.get(db,"baseline"))!=(row["hi"] if row else 0):
            raise ValueError("上轮回执与当前汇报基准不一致")
    except (KeyError,TypeError,OSError,sqlite3.Error,ValueError) as error:
        raise ValueError("无法信任上一轮汇报，已拦截。请用 audit 核对本地证据") from error


def audit(task,native=False):
    """Verify every local report. Optionally recheck native final messages.
    Never access any monitored project, create a job, or advance a cursor."""
    problems=[]
    verified=reviewed=checked=total=0
    with core.connection(task) as (db,folder):
        if core.get(db,"schema")!="3":
            raise ValueError("旧版历史须用对应版本的复核程序，只读保留")
        enabled=core.get(db,"enabled")=="1"
        if native and not enabled:
            raise ValueError("已停用，只允许本地档案检查，不访问平台")
        sid=core.get(db,"session_id")
        role=core.get(db,"agent")
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            problems.append("本机数据库完整性检查失败")
        base=int(core.get(db,"baseline"))
        through=0
        highest,n=db.execute("SELECT coalesce(max(id),0),count(*) FROM events").fetchone()
        if highest!=n:
            problems.append("本机事件编号不连续")
        seen=set()
        for row in db.execute("SELECT * FROM reports WHERE published IS NOT NULL ORDER BY rowid"):
            total+=1
            try:
                if row["lo"]!=through or row["hi"]>highest:
                    raise ValueError("本地汇报覆盖出现跳跃或重叠")
                reviewed+=_verify(db,folder,row)
                verified+=1
                if native:
                    receipt=json.loads(core.get(db,"receipt_"+row["token"]))
                    proof=proof_fields(receipt)
                    body,data=minimax.final(sid,core.ROOT,proof,role)
                    if (body!=row["body"] or data["message"] in seen
                            or dict(data,token=row["token"],through=row["hi"])!=receipt):
                        raise ValueError("本机原生消息与回执不符")
                    seen.add(data["message"])
                    checked+=1
            except (OSError,KeyError,ValueError,TypeError,sqlite3.Error) as e:
                if len(problems)<10:
                    problems.append(f"第 {total} 批，"+reader.safe(str(e))[:150])
            through=row["hi"]
        if base!=through:
            problems.append("本地基准与最后确认批次不符")
        if total and db.execute("SELECT count(*) FROM delivered").fetchone()[0]!=total:
            problems.append("回执登记数不符")
        pending=db.execute("SELECT count(*) FROM reports WHERE published IS NULL AND cancelled=0").fetchone()[0]
        if pending>1:
            problems.append("同时存在多个待发批次")
        return dict(task=task,complete=not problems,consistent=not problems,enabled=enabled,
                    reports=total,verified=verified,items_with_review=reviewed,
                    native_finals_checked=checked,pending=pending,baseline=base,latest=highest,
                    unresolved=db.execute("SELECT count(*) FROM attention WHERE closed IS NULL").fetchone()[0],
                    problems=problems,scope="只核本地记录及显式选择的本机原生答复。补读回执仅证实内容已取回，不能证明理解、手机送达、身份或无人值守资格。")
