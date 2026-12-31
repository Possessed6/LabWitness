"""Read-only adapter for the observed MiniMax Code v2 *local* transcript layout.
Never writes to the application. A local final answer is not a mobile read receipt.
No arbitrary file path, candidate text, turn or message ID is accepted from the CLI.
"""
from contextlib import closing
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import time

# Offline fixtures inject a temporary directory here. Live paths are machine-local.
DATA = None


def _data():
    if DATA is not None:
        return DATA
    from setup_labwitness import configured
    return configured()


WINDOW = 16 * 1024 * 1024


def _regular(path, root):
    if (not path.is_file() or path.is_symlink() or path.resolve() != path.absolute()
            or root.resolve() not in path.resolve().parents):
        raise ValueError("MiniMax 记录路径无效或含重定向")
    return path


def _db():
    data = _data()
    p = _regular(data / "sqlite" / "runtime-state.sqlite", data)
    db = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def locate(sid, workspace, role=None):
    if not re.fullmatch(r"mvs_[a-zA-Z0-9_-]{8,128}", sid or ""):
        raise ValueError("尚未绑定可信的 MiniMax 专用会话")
    with closing(_db()) as db:
        rows = db.execute("""SELECT history_relative_dir, workspace_dir, project_workspace_dir,
                    archived, agent_name FROM local_runtime_sessions WHERE session_id=?""", (sid,)).fetchall()
    if len(rows) != 1 or rows[0]["archived"]:
        raise ValueError("专用会话缺失、不唯一或已归档")
    row = rows[0]
    if role and row["agent_name"]!=role:
        raise ValueError("监测会话角色已改变")
    for name in ("project_workspace_dir", "workspace_dir"):
        if not row[name] or Path(row[name]).absolute() != workspace.resolve():
            raise ValueError("专用会话不在当前监测工作区")
    rel = row["history_relative_dir"] or ""
    if not re.fullmatch(r"\d{4}/\d{2}/\d{2}/[A-Za-z0-9_-]+", rel):
        raise ValueError("不支持的 MiniMax 会话路径布局")
    sessions = _data() / "sessions"
    folder = sessions / rel
    manifest = _regular(folder / "manifest.json", sessions)
    if manifest.stat().st_size > 65536:
        raise ValueError("会话清单过大")
    m = json.loads(manifest.read_text("utf-8-sig"))
    if (not isinstance(m, dict) or m.get("schemaVersion") != 1 or m.get("sessionId") != sid
            or m.get("layout") != "v2-final-dated-session"):
        raise ValueError("会话清单或本机布局不匹配，保留待发批次")
    return _regular(folder / "messages.jsonl", sessions)


def _records(path,start=None,request_text=False):
    """Inspect the tail, or the sealed request forward, without loading a
    large follow-up into the context. No tool or reasoning text is returned.
    V2 receipts keep their old proof layout for read-only verification."""
    with path.open("rb") as f:
        end=f.seek(0,2)
        if start is None:
            start=max(0,end-WINDOW)
            if start:
                f.seek(start-1)
                if f.read(1)!=b"\n":
                    f.readline(WINDOW)
                    start=f.tell()
        if type(start)!=int or not 0<=start<end:
            if start==end==0:
                return
            raise ValueError("封稿对应的本机记录已改变")
        if end-start>384*1024*1024:
            raise ValueError("封稿后的会话记录超出安全核对范围，禁止自动确认")
        f.seek(start)
        while f.tell()<end:
            offset=f.tell()
            line=f.readline(min(end-offset,64*1024*1024))
            if not line.endswith(b"\n"):
                raise ValueError("本机消息尚未写完或超出单条读取限额")
            r=json.loads(line)
            b=r.get("message") if isinstance(r,dict) else None
            if not isinstance(b,dict):
                raise ValueError("未识别的会话记录格式")
            role=b.get("role")
            if not (role=="user" or role=="assistant" and b.get("stopReason")=="stop"):
                continue
            turn,mid,stamp=r.get("turn_id"),r.get("message_id"),b.get("timestamp")
            if not all(isinstance(s,str) and 1<=len(s)<=180 for s in (turn,mid)) or type(stamp)!=int:
                raise ValueError("消息缺少轮次、独立标识或时间")
            text=None
            if role=="assistant":
                parts=b.get("content")
                if not isinstance(parts,list) or not all(
                        isinstance(p,dict) and p.get("type") in ("thinking","text") for p in parts):
                    raise ValueError("未知的最终消息类型")
                visible=[p.get("text") for p in parts if p["type"]=="text"]
                if len(visible)!=1 or not isinstance(visible[0],str):
                    raise ValueError("最终正文不唯一，需人工复核")
                text=visible[0].strip()
            elif request_text:
                parts=b.get("content")
                if (isinstance(parts,list) and len(parts)==1 and isinstance(parts[0],dict)
                        and parts[0].get("type")=="text" and isinstance(parts[0].get("text"),str)
                        and set(parts[0])=={"type","text"}
                        and set(r)=={"turn_id","message_id","message"}
                        and not set(b).difference({"role","timestamp","content","stopReason","canonicalTextRange"})
                        and b.get("stopReason") is None):
                    text=parts[0]["text"]
            yield dict(turn=turn,message=mid,timestamp_ms=stamp,role=role,text=text,offset=offset)


def _identity(path):
    s=path.stat()
    return [s.st_dev,s.st_ino]


def capture(sid,workspace,role=None,*,optional=False,anchor=None,match=None,scheduled_task=None):
    """Optionally record the active request when freezing the evidence."""
    path=locate(sid,workspace,role)
    if anchor and anchor.get("identity")!=_identity(path):
        raise ValueError("本机消息文件已更换")
    rows=list(_records(path,start=anchor.get("request_offset") if anchor else None,
                       request_text=match is not None))
    if not rows or rows[-1]["role"]!="user":
        if optional:
            return None
        raise ValueError("没有可封稿的当前轮次，已结束的历史答复不能补作本批回执")
    user=rows[-1]
    count=sum(r["turn"]==user["turn"] for r in rows)
    prior=(anchor or {}).get("cron")
    cron=None
    if match is None and (scheduled_task or prior or (count>1 and role=="research-monitor-v3")):
        import cron_request
        task=scheduled_task or (prior or {}).get("task")
        with closing(_db()) as db:
            user,cron=cron_request.verify(db,path,path.parents[6],workspace,sid,role,rows,
                                          user["turn"],time.time_ns()//1_000_000,task,prior)
    elif count!=1 or sum(r["message"]==user["message"] for r in rows)!=1:
        raise ValueError("当前轮次或请求标识不唯一")
    if match is not None and user["text"]!=match:
        raise ValueError("当前原生请求不是这条事项的精确确认。保留未结项")
    at=time.time_ns()//1_000_000
    if user["timestamp_ms"]<1 or user["timestamp_ms"]>at+2000:
        raise ValueError("当前轮次时间异常")
    proof=dict(session_id=sid,turn=user["turn"],request_id=user["message"],
               request_ms=user["timestamp_ms"],request_offset=user["offset"],
               identity=_identity(path),sealed_ms=at)
    if cron:
        proof["cron"]=cron
    if anchor and any(proof.get(k)!=v for k,v in anchor.items() if k not in ("sealed_ms","cron")):
        raise ValueError("冻结后对话轮次已变，不能把旧稿绑定到追问或其他轮次")
    return proof


def scoped_reply(sid, workspace, role, proposal, expected):
    """Require an actually displayed challenge, immediately followed by the
    literal reply in the next turn. Local role=user does NOT prove identity."""
    path=locate(sid,workspace,role)
    if proposal["session_id"]!=sid or proposal["identity"]!=_identity(path):
        raise ValueError("核对时专用会话已改变")
    rows=list(_records(path,start=proposal["request_offset"],request_text=True))
    if len(rows)!=3 or [r["role"] for r in rows]!=["user","assistant","user"]:
        raise ValueError("必须在发出核对句后的紧邻下一轮单独回复整句，不能插入追问或跳过展示")
    original, challenge, answer=rows
    if (original["turn"]!=proposal["turn"] or original["message"]!=proposal["request_id"]
            or original["timestamp_ms"]!=proposal["request_ms"] or challenge["turn"]!=original["turn"]
            or challenge["timestamp_ms"]<proposal["sealed_ms"] or challenge["timestamp_ms"]>answer["timestamp_ms"]
            or len({r["message"] for r in rows})!=3 or answer["turn"]==original["turn"]
            or challenge["text"].splitlines().count(expected)!=1 or answer["text"]!=expected):
        raise ValueError("原生展示、目标、时间或后续确认内容不匹配，保留未结项")
    proof=capture(sid,workspace,role,match=expected)
    if (proof["request_id"]!=answer["message"] or proof["request_offset"]!=answer["offset"]
            or proof["identity"]!=proposal["identity"]):
        raise ValueError("核对期间会话发生改变")
    return dict(proof,challenge_id=challenge["message"],identity_assurance="仅本机会话角色，无法独立验证发言人身份")


def agent(sid):
    with closing(_db()) as db:
        row=db.execute("SELECT agent_name FROM local_runtime_sessions WHERE session_id=?",(sid,)).fetchone()
    if not row or not row[0]:
        raise ValueError("缺少专用会话角色")
    return row[0]


def _runtime_notice(path, middle, seal, end):
    # Legacy receipts only. No change to the narrow post-seal exception.
    if not seal["sealed_ms"] <= middle["timestamp_ms"] <= end["timestamp_ms"]:
        return False
    with path.open("rb") as f:
        f.seek(middle["offset"])
        raw = f.readline(2048)
    if not raw.endswith(b"\n"):
        return False
    row = json.loads(raw)
    msg = row.get("message", {})
    text = msg.get("content")
    return (set(row)=={"message","message_id","turn_id"} and row["turn_id"]==seal["turn"]
            and row["message_id"]==middle["message"] and set(msg)=={"role","content","timestamp"}
            and msg["timestamp"]==middle["timestamp_ms"] and msg["role"]=="user"
            and isinstance(text,str) and hashlib.sha256(text.encode("utf8")).hexdigest()==
            "c7216c0edae917678eb1ec5c52959f0853538046421d36250ed63aa8045b64d4")


def final(sid, workspace, seal, role=None):
    if sid != seal["session_id"]:
        raise ValueError("任务会话已经改变")
    path=locate(sid,workspace,role)
    if "identity" in seal and _identity(path)!=seal["identity"]:
        raise ValueError("本机消息文件已更换，不能自动确认")
    rows=list(_records(path,start=seal.get("request_offset")))
    selected = [r for r in rows if r["turn"] == seal["turn"]]
    if "cron" in seal:
        import cron_request
        if not selected or selected[-1]["role"]!="assistant":
            raise ValueError("本轮尚无唯一的最终回复，保留原基准")
        with closing(_db()) as db:
            request,_=cron_request.verify(db,path,path.parents[6],workspace,sid,role,rows,
                seal["turn"],seal["sealed_ms"],seal["cron"]["task"],seal["cron"],selected[-1])
        selected=[request,selected[-1]]
    elif ([r["role"] for r in selected]==["user","user","assistant"]
            and len({r["message"] for r in selected})==3
            and _runtime_notice(path, selected[1], seal, selected[-1])):
        selected = selected[::2]
    if len(selected) != 2 or [r["role"] for r in selected] != ["user", "assistant"]:
        raise ValueError("本轮尚无唯一的最终回复，保留原基准")
    start, answer = selected
    if (start["message"] != seal["request_id"] or start["timestamp_ms"] != seal["request_ms"]
            or answer["timestamp_ms"] < max(start["timestamp_ms"], seal["sealed_ms"])
            or answer["timestamp_ms"] > time.time_ns() // 1000000 + 2000
            or sum(r["message"] == answer["message"] for r in rows) != 1):
        raise ValueError("会话轮次、时间或消息唯一性核验失败")
    if start["offset"]!=seal.get("request_offset",start["offset"]):
        raise ValueError("原生请求位置不匹配")
    body = answer.pop("text")
    if not body or len(body.encode("utf8")) > 100000:
        raise ValueError("平台最终正文为空或过大")
    proof = dict(seal, **{k: answer[k] for k in ("message", "timestamp_ms")},
                 sha256=hashlib.sha256(body.encode("utf8")).hexdigest(),
                 scope="MiniMax 本机最终消息，手机送达与阅读未知")
    return body, proof


def audit(sid, workspace):
    """Return platform state without collecting message bodies or prompts."""
    locate(sid, workspace)
    with closing(_db()) as db:
        rows = db.execute("""SELECT d.cron_id,d.session_target_mode,j.state,j.next_run_at_ms,j.run_count
            FROM local_runtime_v2_cron_definitions d LEFT JOIN local_runtime_v2_scheduler_jobs j
            ON d.scheduler_id=j.scheduler_id WHERE d.deleted_at_ms IS NULL AND d.target_session_id=?""",
                          (sid,)).fetchall()
        return dict(session_id=sid, agent=agent(sid),jobs=[dict(r) for r in rows],
                    active=sum(r["state"] == "active" for r in rows),
                    note="本机可见的指定会话任务，不含其他工作空间，也不证明终端或手机送达")
