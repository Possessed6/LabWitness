"""Monitoring state and scoped local/SSH ingestion. All persistent writes are local."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import base64
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
import uuid
import reader
import attention
import briefing

ROOT = Path(__file__).resolve().parents[1]
TZ = dt.timezone(dt.timedelta(hours=8))
SCHEMA = """
CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
CREATE TABLE sources(id INTEGER PRIMARY KEY, cfg TEXT NOT NULL, pos INTEGER DEFAULT 0,
 anchor TEXT DEFAULT '',goal_hash TEXT DEFAULT '',goal_state TEXT DEFAULT '',
 checked INTEGER, problem TEXT DEFAULT '',active INTEGER DEFAULT 1);
CREATE TABLE events(id INTEGER PRIMARY KEY,src INTEGER,off INTEGER,stamp TEXT,kind TEXT,body TEXT,cut INTEGER DEFAULT 0);
CREATE INDEX by_kind ON events(kind,id);
CREATE TABLE reports(token TEXT PRIMARY KEY,lo INTEGER,hi INTEGER,stamp TEXT,packet TEXT,
 summary TEXT,body TEXT,published TEXT,cancelled INTEGER DEFAULT 0);
CREATE TABLE review_pages(token TEXT NOT NULL,eid INTEGER NOT NULL,offset INTEGER NOT NULL,
                        PRIMARY KEY(token,eid));
CREATE TABLE review_log(token TEXT NOT NULL,eid INTEGER NOT NULL,start INTEGER NOT NULL,
                      finish INTEGER NOT NULL,PRIMARY KEY(token,eid,start));
CREATE TABLE owner_cases(eid INTEGER PRIMARY KEY, request TEXT UNIQUE, payload TEXT,
                       confirmed TEXT, evidence TEXT);
CREATE TABLE audit(at TEXT NOT NULL,action TEXT NOT NULL,detail TEXT NOT NULL);
CREATE TABLE flagged(eid INTEGER NOT NULL,topic TEXT NOT NULL,quote TEXT NOT NULL,
                     ref INTEGER NOT NULL UNIQUE, PRIMARY KEY(eid,topic,quote));
CREATE TABLE archive(id INTEGER PRIMARY KEY, stamp TEXT,category TEXT,topic TEXT,
 body TEXT,refs TEXT,supersedes INTEGER);
"""
STYLE = briefing.DEFAULT
LEGACY_STYLE = """让负责人在手机上看懂比上次多知道了什么、为什么、有什么影响。
先写对科研或交付判断的改变。首句说明结论与影响，常规建议 120 到 260 字，静默时一两句话。有重大风险时不为缩短篇幅而漏掉关键信息。沿用目标、进度、方法理由、风险、下一步五项，可自然合并。
进度要交代之前还不知道什么、为什么要做这一步、现在能排除什么、仍不能推出什么。
本轮时间只按 new_evidence_time 的新增区间说明，旧证据标出截止时间。
默认解释技术原因。关键决策单列工作方理由和监测判断。未说明理由时不代为推测，未找到批准记录不等于从未批准。避免目录名、命令、文件数量等流水账。
无实质变化也报一句有依据的状态，区分仍在运行、未见消息、失联。数据不全不得推断正常。
"""


def now():
    return dt.datetime.now(TZ).isoformat(timespec="seconds")


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def check_id(value):
    if not re.fullmatch(r"[\w-]{1,64}", value) or re.fullmatch(r"(?i)con|nul|prn|aux|com\d|lpt\d", value):
        raise ValueError("编号只用中英文、数字、短横线、下划线")
    return value


def task_dir(task):
    found = [p for p in (ROOT/"projects").glob("*/*/monitors/"+check_id(task))
             if p.is_dir()]
    if len(found) != 1 or not reader.under(found[0], ROOT/"projects"):
        raise ValueError("任务不存在或编号重复")
    return found[0]


def get(db, key, default=""):
    row = db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row[0] if row else default


def put(db, k, v):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, str(v)))


def exclusive(path, content):
    with path.open("xb") as f:
        f.write(content.encode("utf8") if isinstance(content, str) else content)
        f.flush()
        os.fsync(f.fileno())


@contextmanager
def registry():
    # Single cross-process mutex for task creation and changes of ownership.
    # No project contents are kept here. Acquire before any task write lock.
    folder = ROOT/"management"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/"ownership.sqlite3"
    if path.resolve() != path.absolute():
        raise ValueError("登记锁路径含重定向")
    lock = sqlite3.connect(path, timeout=8)
    try:
        lock.execute("BEGIN IMMEDIATE")
        yield
    finally:
        lock.close()


def other_tasks(task):
    for path in (ROOT/"projects").glob("*/*/monitors/*/monitor.sqlite3"):
        if path.parent.name.casefold() != task.casefold():
            yield path.parent.name


def unique_session(task, sid):
    if not sid:
        raise ValueError("需要绑定独立 MiniMax 专用会话")
    for name in other_tasks(task):
        with connection(name) as (other, _):
            if get(other, "session_id").casefold() == sid.casefold():
                raise ValueError("该专用会话已经绑定到任务 " + name)


def create(task, project, topic, title, mission):
    with registry():
        return _create(task, project, topic, title, mission)


def _create(task, project, topic, title, mission):
    title,mission=reader.safe(title),reader.safe(mission)
    if len(mission)>2400 or not title or len(title)>240:
        raise ValueError("任务标题限 1–240 字，任务目标限 2400 字，不能静默截断")
    for name in (project,topic,task):
        check_id(name)
    if any(p.name.casefold() == task.casefold()
           for p in (ROOT/"projects").glob("*/*/monitors/*")):
        raise ValueError("任务编号已占用")
    d = ROOT/"projects"/project/topic/"monitors"/task
    if not reader.under(d, ROOT/"projects") or d.resolve()!=d.absolute():
        raise ValueError("目录越界")
    d.mkdir(parents=True)
    for sub in ("reports","questions","inputs"):
        (d/sub).mkdir()
    exclusive(d/"style.md", STYLE)
    db = sqlite3.connect(d/"monitor.sqlite3")
    try:
        db.executescript(SCHEMA)
        attention.ensure(db)
        for k,v in dict(title=title, project=project,topic=topic,task=task,mission=mission,
                        schema=3,enabled=1,interval=60,quiet="01:00-09:00",baseline=0,
                        previous="首次接手",created=now()).items():
            put(db,k,v)
        db.commit()
    finally:
        db.close()
    return dict(task=task,path=str(d),schedule="本地设置已建立，尚未绑定平台定时任务")


@contextmanager
def connection(task, write=False, control=False):
    d = task_dir(task)
    path = d/"monitor.sqlite3"
    if not reader.under(path,d) or path.resolve()!=path.absolute():
        raise ValueError("存储位置异常")
    db = sqlite3.connect(path.as_uri()+("?mode=rw" if write else "?mode=ro"),
                         uri=True, timeout=60)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if get(db,"task") != task:
            raise ValueError("任务目录与登记编号不符")
        if write and not control and get(db,"enabled") != "1":
            raise ValueError("此监测已暂停")
        if write and (get(db,"schema")!="3" or not attention.ready(db)):
            raise ValueError("旧版任务仅供只读追溯。请新建 V3 编号重读已获准来源，不沿用旧结论或回执")
        yield db,d
        db.commit()
    finally:
        db.close()


class Interrupted(ValueError):
    """A stop, resume or binding change invalidated this read."""


def generation(db):
    if get(db, "enabled") != "1":
        raise Interrupted("此监测已暂停")
    return get(db, "generation", "0")


def verify(db, version):
    if generation(db) != version:
        raise Interrupted("采集期间任务状态已改变，忽略在途结果")


def enforce_binding(db):
    """An existing binding is mandatory for publication. Reject a changed
    role/workspace on every source-facing entry point, including scan/cache.
    This guard cannot confer or enforce OS permissions."""
    if get(db,"schema")!="3":
        raise ValueError("旧版任务不允许访问来源")
    sid=get(db,"session_id")
    if sid:
        import minimax
        role=get(db,"agent")
        if not role:
            raise ValueError("绑定会话没有有效的角色")
        minimax.locate(sid,ROOT,role)


def log_action(db,action,**detail):
    db.execute("INSERT INTO audit VALUES(?,?,?)",(now(),action,dump(detail)))


def invalidate(db):
    put(db, "generation", int(get(db, "generation", "0")) + 1)


_current_read = ContextVar("current_read", default=None)


@contextmanager
def guarded(task, version, after=True):
    last = 0
    def checkpoint(force=False):
        nonlocal last
        t = time.monotonic()
        if force or t - last >= 0.1:
            with connection(task) as (db, _):
                verify(db, version)
                enforce_binding(db)
            last = t
    checkpoint(True)
    token = _current_read.set(checkpoint)
    try:
        yield
        if after:
            checkpoint(True)
    finally:
        _current_read.reset(token)


def remote_read(cmd, data, checkpoint):
    if not checkpoint:
        return subprocess.run(cmd, input=data, capture_output=True, timeout=100)
    deadline = time.monotonic() + 100
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        try:
            while True:
                checkpoint()
                if time.monotonic() >= deadline:
                    raise ValueError("SSH 读取超时")
                try:
                    output, err = proc.communicate(input=data, timeout=0.15)
                    return subprocess.CompletedProcess(cmd, proc.returncode, output, err)
                except subprocess.TimeoutExpired:
                    data = None
        except BaseException:
            if proc.poll() is None:
                proc.kill()  # Only the local SSH child created for this read.
            proc.communicate()
            raise


def request(action, cfg, **kwargs):
    req = dict(cfg,action=action,**kwargs)
    host = req.pop("host","")
    checkpoint = _current_read.get()
    if checkpoint:
        checkpoint(True)
    if not host:
        if checkpoint:
            req["_checkpoint"] = checkpoint
        return reader.dispatch(req)
    if not re.fullmatch(r"(?:[A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9_][\w.-]*", host, flags=re.ASCII):
        raise ValueError("SSH 主机仅可为已知主机名、别名或 user@host")
    # Code is constant. All request data is JSON, never inserted in the remote shell command.
    code = Path(reader.__file__).read_text(encoding="utf8")
    code += "\ntry:\n print(json.dumps({'ok':dispatch(json.loads("+repr(json.dumps(req))+"))}))"
    code += "\nexcept Exception as e:\n print(json.dumps({'error':str(e)}))\n"
    cmd = ["ssh","-T","-o","BatchMode=yes","-o","ConnectTimeout=12","-o","StrictHostKeyChecking=yes",
           "-o","UpdateHostKeys=no","-o","ClearAllForwardings=yes","-o","ForwardAgent=no",
           "-o","ForwardX11=no","-o","PermitLocalCommand=no",host,"python3 -I -B -"]
    cp = remote_read(cmd, code.encode(), checkpoint)
    if cp.returncode:
        raise ValueError("SSH 读取失败 "+reader.safe(cp.stderr.decode("utf8","replace")[-350:]))
    try:
        reply = json.loads(cp.stdout)
    except ValueError:
        raise ValueError("SSH 响应不是预期 JSON，请检查远端 Python 环境") from None
    if not isinstance(reply,dict) or set(reply) not in ({"ok"},{"error"}):
        raise ValueError("SSH 响应结构不完整，未使用返回内容")
    if "error" in reply:
        message=reply["error"]
        raise ValueError(reader.safe(message)[:400] if isinstance(message,str) and message.strip()
                         else "SSH 读取未成功，未取得有效原因")
    if not isinstance(reply["ok"],dict):
        raise ValueError("SSH 未取得完整的采集结果")
    return reply["ok"]


def locate(tool, name="", host="", home="", parent=""):
    return request("discover",dict(tool=tool,host=host,home=home,name=name,parent=parent))


def _prepared(kind,body,cut=False):
    check=_current_read.get()
    if check:
        check()
    text=reader.safe(body)
    if check:
        check()
    return text,attention.prepare(kind,text,cut)


def event(db, src, kind, text, stamp=None, off=-1, cut=0, *, prepared=None):
    stamp = (stamp or "") if off >= 0 else (stamp or now())
    if prepared is None:
        text = reader.safe(text)
        details=None
    else:
        text,details=prepared
    eid = db.execute("INSERT INTO events(src,off,stamp,kind,body,cut) VALUES(?,?,?,?,?,?)",
                     (src,off,stamp,kind,text,int(cut))).lastrowid
    attention.index(db,eid,kind,text,stamp,cut,src,prepared=details)
    return eid


def attach(task, tool, name, host="", home="", path="", root="", goal="", allow_self=False, share_source=False, expected_sid=None):
    with connection(task) as (db,_):
        version = generation(db)
    with guarded(task, version, after=False):
        return _attach(task,tool,name,host,home,path,root,goal,allow_self,share_source,version,expected_sid)


def _attach(task,tool,name,host,home,path,root,goal,allow_self,share_source,version,expected_sid=None):
    base = dict(tool=tool,host=host,home=home)
    if path:
        row = request("info",base,path=path)
        if name:
            row["title"]=name
    else:
        if not name.strip():
            raise ValueError("需提供 --name 或 --path")
        results = locate(tool,name,host,home)
        if results["exact"] != 1 or results["skipped"]:
            raise ValueError("未找到唯一精确匹配，请 find 后选明确路径或 ID；精确匹配 %s，跳过 %s" %
                             (results["exact"],results["skipped"]))
        match = results["matches"][0]
        row = request("info", base, path=match["path"])
        if row["sid"] != match["sid"]:
            raise ValueError("发现与登记的会话不一致")
        row["title"] = match["title"]
    if expected_sid is not None and row["sid"] != expected_sid:
        raise ValueError("发现与登记的会话不一致")
    row["title"] = reader.safe(row["title"])[:250]
    base.update(row)
    base.pop("first", None)
    # A transcript may suggest an arbitrary path. Never treat that as consent.
    inferred = row.get("cwd") or ""
    base["root"] = root or (inferred if allow_self else "")
    base["goal"]=goal
    if not host and base["root"] and not Path(base["root"]).is_absolute():
        base["root"]=""
    if allow_self and not (task.startswith("trial-") and not host
                           and reader.under(Path(base["path"]),ROOT/"tests"/"trial-data"/task)
                           and reader.under(Path(base["root"]),ROOT/"tests"/"trial-data"/task)):
        raise ValueError("演练只接受本任务隔离数据")
    if not allow_self and not host and reader.under(Path(base["path"]),ROOT):
        raise ValueError("本地监测目录不能作为来源")
    if not host and base["root"]:
        granted=Path(base["root"]).expanduser()
        if granted.resolve()!=granted.absolute() or not granted.is_dir():
            raise ValueError("授权的工程根目录必须存在且无重定向")
        if granted.resolve() in (Path.home().resolve(),Path(granted.anchor)):
            raise ValueError("不能授权用户主目录或整块盘")
        base["root"]=str(granted.resolve())
        if not allow_self and (reader.under(Path(base["root"]),ROOT) or reader.under(ROOT,Path(base["root"]))):
            raise ValueError("不能把监测工作区自身作为被监测工程")
    if goal and not base["root"]:
        raise ValueError("使用目标文件需要明确授权 --root")
    if host and base["root"] and not base["root"].startswith("/"):
        base["root"]=""
    if root and not (root.startswith("/") if host else Path(root).is_absolute()):
        raise ValueError("工程目录须为绝对路径")
    with registry(), connection(task,True) as (db,d):
        verify(db,version)
        shared = []
        for other_task in other_tasks(task):
            with connection(other_task) as (other_db,_):
                for item in other_db.execute("SELECT cfg FROM sources"):
                    c=json.loads(item[0])
                    if (c["host"].casefold()==host.casefold() and c["tool"]==tool and
                            (c["path"]==base["path"] or c["sid"]==base["sid"])):
                        shared.append(other_task)
        if shared and not share_source:
            raise ValueError("来源已登记于 " + ",".join(shared) + "。经用户确认共享后才可用 --share-source")
        for item in db.execute("SELECT cfg FROM sources"):
            other=json.loads(item[0])
            if other["host"].casefold()==host.casefold() and other["tool"]==tool and (other["path"]==base["path"] or other["sid"]==base["sid"]):
                raise ValueError("来源已登记，请勿重复添加")
        sid=db.execute("INSERT INTO sources(cfg) VALUES(?)",(dump(base),)).lastrowid
        invalidate(db)
        event(db,sid,"binding","新增来源 "+row["title"] + ("，获准共享 " + ",".join(shared) if shared else ""))
    return dict(source=sid,tool=tool,name=base["title"],client=base["client"],
                root=base["root"],shared_with=shared,state="待首次读取")


def src_cfg(db, src):
    row=db.execute("SELECT * FROM sources WHERE id=? AND active=1",(src,)).fetchone()
    if row is None:
        raise ValueError("该来源不存在或已停用")
    return row,json.loads(row["cfg"])


def related(task, source):
    with connection(task) as (db, _):
        version = generation(db)
        _, cfg = src_cfg(db, source)
    with guarded(task, version):
        return locate(cfg["tool"], host=cfg["host"], home=cfg["home"], parent=cfg["sid"])


def handover(task, source, path, rebuild=False):
    """Explicitly accept a moved source. Rewriting history requires a new version."""
    with connection(task) as (db, _):
        version = generation(db)
        old, cfg = src_cfg(db, source)
        if not cfg["host"] and reader.under(Path(path), ROOT):
            raise ValueError("不能交接到监测工作区")
    with guarded(task, version):
        info = request("info", dict(tool=cfg["tool"], host=cfg["host"]), path=path)
        if info["sid"] != cfg["sid"]:
            raise ValueError("交接的会话 ID 不同，请另行登记")
        cfg.update({k:info[k] for k in ("path","identity","start_digest","start_size")})
        if old["pos"] and not rebuild:
            request("verify", cfg, offset=old["pos"], anchor=old["anchor"])
    with connection(task,True) as (db,_):
        verify(db,version)
        current,_ = src_cfg(db,source)
        if current["pos"] != old["pos"] or current["anchor"] != old["anchor"]:
            raise ValueError("读取位置正在变化，请重试")
        if db.execute("SELECT 1 FROM reports WHERE published IS NULL AND cancelled=0").fetchone():
            raise ValueError("先核对或取消待发批次")
        key="history_"+str(source)
        history=json.loads(get(db,key,"[]"))
        history.append(dict(time=now(),cfg=json.loads(old["cfg"]),pos=old["pos"],anchor=old["anchor"],
                            rebuild=rebuild,through=db.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]))
        put(db,key,dump(history))
        invalidate(db)
        if rebuild:
            put(db, "gap_"+str(source), "")
            put(db, "mirror_"+str(source), "")
            put(db, "turn_hint_"+str(source), "")
            db.execute("UPDATE sources SET pos=0,anchor='',goal_hash='',goal_state='' WHERE id=?", (source,))
        db.execute("UPDATE sources SET cfg=?,checked=NULL,problem='' WHERE id=?", (dump(cfg),source))
        event(db,source,"revision","来源已重建，旧版本历史仅供追溯，请复核此前结论" if rebuild else "来源已交接，已读区逐字节一致")
    return dict(source=source,previous=old["pos"],rebuild=rebuild,scan_required=True)


def _validate_observation(packet,goal,previous,until,first):
    """Reject incomplete transport replies before committing any part of a chunk."""
    failure="采集响应不完整或位置不连续，保留检查点"
    if not isinstance(packet,dict) or not isinstance(goal,dict):
        raise ValueError(failure)
    for name in ("until","offset","inspected","filtered","paired","completion_echoes","malformed","checked"):
        if type(packet.get(name)) is not int or packet[name]<0:
            raise ValueError(failure)
    old,end,size=previous["pos"],packet["offset"],packet["until"]
    if not old<=end<=size or (until is not None and until!=size):
        raise ValueError(failure)
    if (type(packet.get("partial")) is not bool or type(packet.get("more")) is not bool
            or packet["more"]!=(end<size and not packet["partial"])
            or (packet["partial"] and end==size) or (packet["more"] and end==old)
            or not re.fullmatch(r"full2:[0-9a-f]{64}",str(packet.get("anchor","")))
            or (old==end and old and packet["anchor"]!=previous["anchor"])
            or not re.fullmatch(r"(?:(?:event_msg|response_item|completed):[0-9a-f]{64})?",str(packet.get("mirror","")))
            or not isinstance(packet.get("turn_hint"),str)
            or not re.fullmatch(r"(?:[0-9a-f]{64}:(?:[0-9a-f]{64})?|:[0-9a-f]{64})?",packet["turn_hint"])
            or packet["completion_echoes"]>packet["inspected"]-packet["filtered"]-packet["paired"]):
        raise ValueError(failure)
    rows=packet.get("rows")
    rejected=packet.get("bad_positions")
    if (not isinstance(rows,list) or not isinstance(rejected,list)
            or len(rejected)!=min(10,packet["malformed"])
            or any(type(i) is not int or not old<=i<end for i in rejected)
            or packet["filtered"]+packet["paired"]>packet["inspected"]
            or packet["inspected"]>len(rows)+packet["filtered"]+packet["paired"]+packet["malformed"]):
        raise ValueError(failure)
    last=old
    for row in rows:
        if (not isinstance(row,(tuple,list)) or len(row)!=5 or type(row[0]) is not int
                or not last<=row[0]<end or not isinstance(row[1],str) or not isinstance(row[3],str)
                or not row[3] or row[4] is not False
                or row[2] not in ("user","assistant","attachment","event","objective","redaction","tool","result")):
            raise ValueError(failure)
        last=row[0]
    if packet["completion_echoes"]>sum(x[2]=="event" and x[3]=="task_complete" for x in rows):
        raise ValueError(failure)
    state=goal.get("state")
    if not isinstance(state,str) or not state.strip():
        raise ValueError("目标核对没有返回状态，保留检查点")
    if first and state=="已读取":
        if (not isinstance(goal.get("name"),str) or not goal["name"]
                or not re.fullmatch("[0-9a-f]{64}",str(goal.get("digest","")))
                or (goal["digest"]!=previous["goal_hash"] and
                    (not isinstance(goal.get("text"),str) or not goal["text"].strip()))):
            raise ValueError("目标摘要或正文缺失，保留检查点")


def pull(task, src, maximum, version=None, *, store=None, until=None):
    # A repair may replay a verified prefix to an isolated store. The live
    # generation, stop and binding checks in guarded() always stay in force.
    store=connection if store is None else store
    count=total=0
    while True:
        with store(task) as (db,_):
            if version is None:
                version=generation(db)
            verify(db, version)
            row,cfg=src_cfg(db,src)
            mirror=get(db,"mirror_"+str(src)) if row["pos"] else ""
            hint=get(db,"turn_hint_"+str(src)) if row["pos"] else ""
        if not cfg.get("identity") or not cfg.get("start_digest"):
            raise ValueError("旧版来源需要核实交接，未访问旧路径")
        params=dict(offset=row["pos"],anchor=row["anchor"])
        if mirror:
            params["mirror"]=mirror
        if hint:
            params["turn_hint"]=hint
        if until is not None:
            params["until"]=until
        with guarded(task, version):
            packet=request("chunk",cfg,**params)
            if count==0:
                goal=request("goal",cfg,goal_hash=row["goal_hash"])
            _validate_observation(packet,goal,row,until,count==0)
            # Expensive screening and excerpting are cancellable before
            # BEGIN IMMEDIATE. Commit only after rechecking the generation.
            prepared=[_prepared(kind,body,cut) for _,_,kind,body,cut in packet["rows"]]
            goal_ready=_prepared("goal",goal["text"]) if count==0 and goal.get("text") else None
        until=packet["until"]
        with store(task,True) as (db,d):
            verify(db,version)
            enforce_binding(db)
            current,_=src_cfg(db,src)
            if current["pos"]!=row["pos"] or current["anchor"]!=row["anchor"] or current["goal_state"]!=row["goal_state"]:
                raise Interrupted("本轮已有其他采集提交，请重试")
            # Preserve the existing byte/character chunk boundary. Ordinary
            # telemetry has no index or decision side effects, so insert each
            # contiguous run in bulk, flushing before any annotated event.
            plain=[]
            insert="INSERT INTO events(src,off,stamp,kind,body,cut) VALUES(?,?,?,?,?,?)"
            for (off,stamp,kind,body,cut),ready in zip(packet["rows"],prepared):
                flags,_,directive=ready[1]
                if not flags and not directive:
                    plain.append((src,off,stamp,kind,ready[0],cut))
                    continue
                if plain:
                    db.executemany(insert,plain)
                    plain.clear()
                event(db,src,kind,body,stamp,off,cut,prepared=ready)
            if plain:
                db.executemany(insert,plain)
            total+=len(packet["rows"])
            count+=1
            if packet["malformed"]:
                event(db,src,"gap","无法解析 %s 行，起始字节 %s"%(packet["malformed"],packet["bad_positions"]))
                put(db,"gap_"+str(src),now())
            problem="尚未追平" if packet["more"] else "末行未完成" if packet["partial"] else ""
            if get(db,"gap_"+str(src)):
                problem=problem or "历史解析缺口尚未复核"
            if count==1:
                text=goal.pop("text",None)
                if goal.get("error"):
                    goal["error"]=reader.safe(goal["error"])[:240]
                # Once a default goal has been observed it cannot disappear
                # silently on the next poll. Keep the last accepted name.
                watched=get(db,"watched_goal_"+str(src))
                if goal["state"]=="已读取":
                    if watched and watched!=goal["name"]:
                        goal={"state":"目标文件已变更，需核对","expected":watched,"found":goal["name"]}
                        text=None
                    else:
                        put(db,"watched_goal_"+str(src),goal["name"])
                elif watched and goal["state"]=="未找到标准目标文件":
                    goal=dict(state="未找到先前的目标文件",expected=watched)
                state=dump(goal)
                if state!=row["goal_state"]:
                    event(db,src,"goal_state",state)
                    if goal["state"] not in ("未指定工程目录","未找到标准目标文件","已读取"):
                        event(db,src,"unavailable","目标核对中断，"+goal["state"]+"。沿用此前记录，暂停判定。")
                if text is not None:
                    event(db,src,"goal",text,prepared=goal_ready)
                    if "[隐藏] 敏感表头" in text:
                        event(db,src,"redaction","目标文件含敏感表格，需提供脱敏版本")
                db.execute("UPDATE sources SET goal_hash=?,goal_state=? WHERE id=?",
                           (goal.get("digest") or row["goal_hash"],state,src))
            if goal["state"] not in ("未指定工程目录","未找到标准目标文件","已读取"):
                problem=problem or goal["state"]
            if row["problem"] and not problem and row["problem"] not in ("尚未追平","末行未完成"):
                event(db,src,"recovered","来源已恢复，已从上次保留的检查点补读")
            put(db,"mirror_"+str(src),packet.get("mirror",""))
            put(db,"turn_hint_"+str(src),packet["turn_hint"])
            put(db,"scan_audit_"+str(src),dump(dict(
                checked=packet["checked"],bytes_read=packet["offset"]-row["pos"],
                lines=packet.get("inspected"),filtered=packet.get("filtered"),paired=packet.get("paired",0),
                completion_echoes=packet["completion_echoes"],malformed=packet["malformed"],visible=len(packet["rows"]))))
            db.execute("UPDATE sources SET pos=?,anchor=?,problem=?,checked=? WHERE id=?",
                       (packet["offset"],packet["anchor"],problem,packet["checked"],src))
        if not packet["more"] or (maximum and count>=maximum):
            break
    return dict(source=src,events=total,chunks=count,offset=packet["offset"],size=until,
                problem=problem,goal=goal)


def scan(task, maximum=4):
    with connection(task) as (db,d):
        if get(db,"enabled")!="1":
            return dict(stopped=True)
        version=generation(db)
        enforce_binding(db)
        ids=[r[0] for r in db.execute("SELECT id FROM sources WHERE active=1")]
    if not ids:
        raise ValueError("没有启用的来源")
    out=[]
    for sid in ids:
        try:
            out.append(pull(task,sid,maximum,version))
        except (ValueError,OSError,subprocess.SubprocessError) as e:
            problem=reader.safe(str(e))[:500].strip() or "读取异常，尚无法确认有效范围"
            with connection(task,True,True) as (db,d):
                if get(db,"enabled")!="1":
                    return dict(stopped=True)
                if isinstance(e,Interrupted) or generation(db)!=version:
                    return dict(complete=False,interrupted=True,problem="状态改变或并发采集，本轮中止")
                old,_=src_cfg(db,sid)
                if old["problem"]!=problem:
                    event(db,sid,"unavailable",problem)
                db.execute("UPDATE sources SET problem=? WHERE id=?",(problem,sid))
            out.append(dict(source=sid,problem=problem))
    return dict(sources=out,complete=all(not r["problem"] for r in out))


def query_folder(d, label):
    root = d/"questions"
    if not reader.under(root,d) or root.resolve()!=root.absolute():
        raise ValueError("追问目录越界")
    out=root/(dt.datetime.now(TZ).strftime("%Y%m%d-%H%M%S")+"-"+check_id(label)+"-"+uuid.uuid4().hex[:8])
    out.mkdir()
    (out/"figures").mkdir()
    return out


def _verify_image(raw,ext):
    from io import BytesIO
    try:
        from PIL import Image
    except ImportError:
        raise ValueError("缺少图片验证组件，禁止直接缓存") from None
    expected={".jpg":"JPEG",".jpeg":"JPEG",".png":"PNG",".webp":"WEBP"}
    try:
        with Image.open(BytesIO(raw)) as img:
            if (img.format!=expected[ext] or img.width*img.height>24_000_000 or
                    getattr(img,"n_frames",1)!=1 or img.info.get("exif")):
                raise ValueError("图片格式、大小或元数据不适合直接缓存")
            img.verify()
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError("无法验证图片内容") from exc


def copy_data(task,src,relative,label):
    with connection(task) as (db,d):
        version=generation(db)
        row,cfg=src_cfg(db,src)
        if not cfg.get("identity"):
            raise ValueError("请先核实旧版来源")
    with guarded(task,version):
        data=request("cache",cfg,relative=relative)
    with connection(task,True) as (db,d):
        verify(db,version)
        enforce_binding(db)
        src_cfg(db,src)
        raw=base64.b64decode(data.pop("data"),validate=True)
        if hashlib.sha256(raw).hexdigest()!=data["digest"]:
            raise ValueError("缓存校验失败")
        ext=Path(relative).suffix.lower()
        if ext in reader.PICS:
            _verify_image(raw,ext)
        out=query_folder(d,label)
        exclusive(out/("input"+ext),raw)
        exclusive(out/"source.json",dump(dict(data,source=src,relative=relative,copied=now())))
        return dict(folder=str(out),data="input"+ext,figures="figures",size=len(raw),digest=data["digest"])
