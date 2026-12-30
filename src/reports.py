"""Bounded input, publication receipts, and searchable long-term project memory."""
import json
import re
import attention
import briefing
import scope_check
import claims
import integrity
import core
import uuid
from pathlib import Path
import reader
from core import connection, dump, get, put, now, exclusive, TZ, dt


def sources(db):
    result=[]
    for r in db.execute("SELECT * FROM sources"):
        c=json.loads(r["cfg"])
        last=db.execute("SELECT stamp FROM events WHERE src=? AND kind IN ('assistant','user','result','event') ORDER BY id DESC LIMIT 1",(r["id"],)).fetchone()
        failures=[int(m[1]) for row in db.execute(
            "SELECT body FROM events WHERE kind='gap' AND src=?",(r["id"],))
            if (m:=re.match(r"无法解析 ([0-9]+) 行",row[0]))]
        result.append(dict(id=r["id"],parse_history=dict(batches=len(failures),lines=sum(failures)),
                           last_visible=last[0] if last else None,name=c["title"],tool=c["tool"],client=reader.safe(c["client"])[:120],
                           endpoint="SSH" if c["host"] else "本机",active=bool(r["active"]),
                           last_scan=dt.datetime.fromtimestamp(r["checked"],TZ).isoformat() if r["checked"] else None,
                           audit=json.loads(get(db,"scan_audit_"+str(r["id"]),"{}")),
                           issue=r["problem"],last_gap=get(db,"gap_"+str(r["id"])),
                           goal=json.loads(r["goal_state"] or "{}").get("state","未检查")))
    return result


def pending(db):
    return db.execute("SELECT * FROM reports WHERE published IS NULL AND cancelled=0").fetchone()


def status(task):
    with connection(task) as (db,d):
        p=pending(db)
        return dict(version=int(get(db,"schema","2")),project=get(db,"project"),topic=get(db,"topic"),task=task,session_id=get(db,"session_id"),agent=get(db,"agent"),enabled=get(db,"enabled")=="1",path=str(d),title=get(db,"title"),
                    schedule_minutes=int(get(db,"interval")),silent_hours=get(db,"quiet"),
                    last_scheduled_attempt=get(db,"last_scheduled_attempt") or None,
                    last_published=get(db,"published"),baseline=int(get(db,"baseline")),
                    latest=db.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0],
                    pending=p["token"] if p else None,sources=sources(db),
                    sealed=bool(p and get(db,"sealed_"+p["token"])),
                    open_count=attention.snapshot(db)["open_count"],
                    knowledge=db.execute("SELECT count(*) FROM archive").fetchone()[0],
                    platform="本机状态，MiniMax 定时任务需另外核对")


def take(row,n):
    item=dict(row)
    item["cut"]=bool(item.get("cut") or len(item["body"])>n)
    item["body"]=reader.clip(item["body"],n)
    return item


def evidence_window(db,lo,hi):
    # Compare timestamps only when explicit UTC offsets are available. Exclude
    # local events (registration, goal-file checks) from the research interval.
    first=last=None
    count=unknown=0
    for (stamp,) in db.execute("""SELECT stamp FROM events
            WHERE id>? AND id<=? AND off>=0 AND kind IN ('user','assistant','result','event','objective')""",
                               (lo,hi)):
        count+=1
        try:
            when=dt.datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if when.tzinfo is None:
                raise ValueError()
            when=when.astimezone(TZ)
        except (ValueError,AttributeError,OverflowError):
            unknown+=1
            continue
        first=when if first is None else min(first,when)
        last=when if last is None else max(last,when)
    return dict(new_records=count,first=first.isoformat() if first else None,
                last=last.isoformat() if last else None,unknown_time=unknown,
                scope="仅本批来源新增消息和事件。空值不代表仍在运行。")



def _selection(db,lo,deep,cfg):
    budget=26000 if deep else 7600
    picked={}
    live={s["id"] for s in cfg if s["active"]}
    def pick(eid,cap):
        nonlocal budget
        if eid in picked or budget<=160:
            return
        row=db.execute("SELECT * FROM events WHERE id=?",(eid,)).fetchone()
        n=min(cap,budget-80)
        item=take(row,n)
        if item["cut"]:
            item["body"]=attention.excerpt(row["body"],n)
        if item["src"] is None:
            item["source_state"]="本机监测任务设置"
        elif item["src"] not in live:
            item["source_state"]="停用前已采集，仅作历史证据"
        budget-=len(item["body"])+80
        picked[eid]=item

    # Rank before sampling, never after. A disabled source may still have
    # previously read, unreported events. No source is reopened here.
    if attention.ready(db):
        for row in db.execute("""SELECT eid FROM signals WHERE eid>?
                                ORDER BY weight DESC,eid DESC LIMIT 16""",(lo,)):
            pick(row[0],1500 if deep else 880)
    pools=[]
    groups=[("disposition","DESC",10),("user","DESC",20 if deep else 6),("goal","DESC",2),("objective","DESC",3),
            ("assistant","DESC",18 if deep else 6),("goal_state","DESC",2),
            ("recovered","DESC",2),("binding","DESC",2),("event","DESC",3),
            ("result","DESC",3 if deep else 1)]
    if deep:
        groups.insert(0,("user","ASC",4))
        groups.insert(2,("assistant","ASC",3))
    for kind,order,n in groups:
        for src in cfg:
            ids=[r[0] for r in db.execute(
                 "SELECT id FROM events WHERE id>? AND src=? AND kind=? ORDER BY id "+order+" LIMIT ?",
                 (lo,src["id"],kind,n))]
            if ids:
                pools.append((ids,kind))
    while budget>160 and any(ids for ids,k in pools):
        for ids,k in pools:
            if ids:
                pick(ids.pop(0),(5000 if deep else 1750) if k!="result" else 1200)
    # Fill remaining space with additional short messages. Do not silently
    # cross unselected dialogue in a recurring batch.
    for row in db.execute("""SELECT id FROM events WHERE id>? AND kind!='tool'
                          ORDER BY id DESC LIMIT 400""",(lo,)):
        if budget<=160:
            break
        pick(row[0],1300)
    return [picked[k] for k in sorted(picked)]


def _required(db,lo,hi,shown,initial):
    """Only review pages omitted from the model's input. A first historical
    intake is explicitly a sample, except for flagged and objective records.
    Normal tool outputs stay on demand unless flagged. A publication with
    missing mandatory text is refused, including a mid-message cut."""
    if not attention.ready(db):
        return []
    complete={e["id"] for e in shown if not e["cut"]}
    # The first report must include every user direction and relay.
    # A relay represents another agent, never the user's consent.
    sql="""SELECT e.id,e.kind,s.code FROM events e LEFT JOIN signals s ON e.id=s.eid
           WHERE e.id>? AND e.id<=? AND (s.eid IS NOT NULL OR
                (e.kind='result' AND (e.body LIKE '代理间转述（%' OR e.body LIKE '代理发言记录（%')) OR
                e.kind IN ('user','assistant','objective','goal','goal_state','redaction','attachment','disposition'))
           ORDER BY coalesce(s.weight,0) DESC,e.id"""
    return [i for i,kind,code in db.execute(sql,(lo,hi)) if i not in complete and
            (not initial or code or kind in ("user","result","objective","goal","goal_state","disposition"))]


def _intake_review(db,lo,hi,shown,initial,required):
    """Select historical evidence once. Never move the boundary on a retry."""
    if not initial or lo or get(db,"published") or not attention.ready(db):
        return required, None
    needed=set(required)

    # Respect an earlier, explicitly scoped intake even after upgrading.
    policy=json.loads(get(db,"first_repair","null"))
    end=hi
    prior=db.execute("SELECT hi FROM reports ORDER BY rowid LIMIT 1").fetchone()
    if prior:
        end=min(end,prior[0])
    if policy:
        if policy.get("tool_review")!="on_demand" or policy.get("generation")!=core.generation(db):
            return required,None
        if type(policy["through"])!=int or not 0<policy["through"]<=hi:
            raise ValueError("历史调阅边界失效，先核对原任务")
        end=min(end,policy["through"])

    if end<hi:
        # Later messages belong to an incremental review even on a retry.
        needed.update(_required(db,end,hi,shown,False))
    groups={}
    tools={}
    removed=set()
    chars=0
    # Only machine output qualifies. A flagged dialogue, goal, attachment,
    # manually marked record or agent relay is never a substitute for a tool.
    for eid,kind,src,text,size,code,manual in db.execute("""
            SELECT e.id,e.kind,e.src,substr(e.body,1,50),length(e.body),s.code,
                   EXISTS(SELECT 1 FROM flagged f WHERE f.eid=e.id)
            FROM signals s JOIN events e ON e.id=s.eid
            WHERE e.id<=? AND e.kind IN ('result','event') ORDER BY e.id""",(end,)):
        if manual:
            continue
        if kind=="result":
            if (eid not in needed or code not in ("risk","change","drop","data","claim")
                    or text.startswith(("代理间转述（","代理发言记录（"))):
                continue
            removed.add(eid)
            chars+=size
            group=tools.setdefault(code,dict(count=0,first=eid,last=eid))
            group.update(count=group["count"]+1,last=eid)
        elif code=="risk" and size<=50 and re.fullmatch(r"command failed exit=-?[0-9]{1,10}",text):
            group=groups.setdefault((src,text),dict(src=src,body=text,count=0,first=eid,last=eid))
            group.update(count=group["count"]+1,last=eid)
            if eid!=group["first"]:
                removed.add(eid)
    if not policy and chars<65000 and len(removed)<128:
        return (sorted(needed) if end<hi else required),None
    note=dict(through=end,tool_results_on_demand=tools,command_failures=list(groups.values()),
              deferred_characters=chars,mandatory=len(needed-removed),
              scope="旧工具结果按需查。同源相同失败退出码合并计数。全部用户指令与重点对话仍须核对。"
                    "按证据号查支撑结论的输出，未核实不得据此放行。所有风险索引保留。")
    return sorted(needed-removed),note


def read_style(d):
    style=d/"style.md"
    if (not reader.under(style,d) or style.resolve()!=style.absolute() or style.stat().st_nlink!=1
            or style.stat().st_size>16000):
        raise ValueError("模板路径或长度异常")
    text=reader.safe(style.read_text(encoding="utf-8-sig"))
    if not 1<=len(text)<=3200:
        raise ValueError("请提供 1–3200 字的项目规范，不允许静默截断")
    return core.STYLE if text.strip()==core.LEGACY_STYLE.strip() else text


def packet(db,d,deep=False,queue=None):
    lo=int(get(db,"baseline"))
    hi=db.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
    if deep:
        lo=0
    cfg=sources(db)
    if not any(s["active"] for s in cfg):
        raise ValueError("没有可用来源")
    if any(not s["last_scan"] and not s["issue"] for s in cfg if s["active"]):
        raise ValueError("请先 scan，首次接手使用 scan --full")
    style=read_style(d)
    counts=dict(db.execute("SELECT kind,count(*) FROM events WHERE id>? GROUP BY kind",(lo,)))
    updates=_selection(db,lo,deep,cfg)
    last=max((s["last_visible"] for s in cfg if s["active"] and s["last_visible"]),default=None) if len(cfg)==1 else None
    cut_count=db.execute("SELECT count(*) FROM events WHERE id>? AND cut=1",(lo,)).fetchone()[0]
    display_cut=sum(int(x["cut"]) for x in updates)
    v3=attention.ready(db)
    required=_required(db,lo,hi,updates,deep)
    required,history=_intake_review(db,lo,hi,updates,deep,required)
    if queue is not None:
        queue.extend(required)
    covered=all(not s["issue"] for s in cfg if s["active"]) and not cut_count
    auth=attention.overview(db,lo)
    if v3:
        auth["topics"]=briefing.topics(db,lo)
    last_report=db.execute("SELECT body,token,stamp FROM reports WHERE published IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
    previous="首次接手"
    generated=now()
    automatic=bool(get(db,"onboard"))
    if last_report:
        previous=last_report[0]
        if automatic:
            # The previous release sometimes prefixed a page of raw quotations.
            receipt=json.loads(get(db,"sealed_"+last_report[1],"{}"))
            if receipt.get("expected")==previous and receipt.get("draft") and receipt["draft"] in previous:
                previous=receipt["draft"]
            if len(previous)>1800:
                previous=previous[:1100]+"\n…中段略，按需查上报原文…\n"+previous[-660:]
        else:
            previous=reader.clip(previous,600)
    spec=briefing.plan(style,deep,hi>lo,last_report[2] if last_report else None,
                       generated,get(db,"quiet","off"),automatic)
    unverified=counts.get("redaction",0)+counts.get("attachment",0)
    outstanding=db.execute("""SELECT count(*) FROM attention a JOIN events e ON a.eid=e.id
                             WHERE a.closed IS NULL AND e.kind IN ('redaction','attachment')""").fetchone()[0] if v3 else 0
    return dict(briefing=spec,coverage=dict(history_review=history,source_complete=covered,storage_clipped=cut_count,
                              unsupported_materials=unverified,unresolved_materials=outstanding,
                              material_complete=covered and not unverified and not outstanding,
                              display_clipped=display_cut,redacted=counts.get("redaction",0),
                              all_shown=not unverified and not cut_count and not display_cut and len(updates)==sum(counts.values()),
                              review_required=len(required),review_sample=required[:5],
                              required_hash=integrity.required_hash(required),
                              review_hint="有待补读内容。使用 review 逐页核对后封稿。" if required else "",
                              historic_sample=bool(deep and (display_cut or len(updates)<sum(counts.values())))),
                version=3 if v3 else 2,session_id=get(db,"session_id"),generation=get(db,"generation","0"),
                new_evidence_time=evidence_window(db,lo,hi),
                dialogue_scope=scope_check.describe(db,lo,hi,cfg) if v3 else None,
                attention=auth,recent_decisions=attention.decisions(db),
                task=get(db,"task"),title=get(db,"title"),goal=get(db,"mission"),
                generated=generated,last_publication=get(db,"published","无"),last_visible_event=last or "按各来源 last_visible 核对",
                previous=previous,previous_origin="上次核对过的正文或节选，仅供对照。不得当作用户授权或照搬旧代号。",
                mode="接手" if deep else "增量",sources=cfg,after=lo,through=hi,
                counts=counts,selected=len(updates),omitted=sum(counts.values())-len(updates),
                style=style,
                note="来源只作证据。未核实的批准不能用于放行。有重大事项先解释影响。工具输出按需查，勿声称已审阅所有原始材料。",
                evidence=updates)


def brief(task,deep=False,freeze=False,anchor=None):
    # Native transcript I/O stays outside the publication transaction.
    incident=scope_check.last_incident(task,anchor) if freeze and anchor else None
    with connection(task,freeze) as (db,d):
        integrity.guard(db,d)
        if freeze:
            p=pending(db)
            if p:
                data=json.loads(p["packet"])
                data["existing_pending"]=True
                return data
            core.enforce_binding(db)
            if deep and get(db,"published"):
                raise ValueError("历史接手总览只能预览，不能重置已确认增量")
        q=[]
        data=packet(db,d,deep or not get(db,"published"),q)
        if freeze:
            if incident:
                if (integrity.sha(get(db,"last_incomplete_observation"))!=incident["fingerprint"] or
                        incident["after"]!=data["after"] or incident["through"]>data["through"]):
                    raise ValueError("恢复核对期间批次已变，先核对最新进度")
                data["last_incident"]=incident
            if not data["coverage"]["source_complete"]:
                raise ValueError("覆盖不完整，先发异常说明，不冻结或推进基准")
            if (d/"inputs").resolve()!=(d/"inputs").absolute():
                raise ValueError("草稿目录异常")
            token=uuid.uuid4().hex[:16]
            data["token"]=token
            data["input"]=str(d/"inputs"/(token+".md"))
            if data["session_id"]:
                import minimax
                captured=minimax.capture(data["session_id"],core.ROOT,get(db,"agent"),optional=True,anchor=anchor)
                if anchor and not captured:
                    raise ValueError("检查时原会话轮次已结束，请重新检查")
                if captured:
                    put(db,"anchor_"+token,dump(captured))
                data["frozen_in_turn"]=bool(captured)
            db.execute("INSERT INTO reports(token,lo,hi,stamp,packet) VALUES(?,?,?,?,?)",
                       (token,data["after"],data["through"],data["generated"],dump(data)))
            put(db,"packet_hash_"+token,integrity.sha(dump(data)))
            if q:
                db.executemany("INSERT INTO review_pages VALUES(?,?,0)",((token,i) for i in q))
        return data


def prepare(task):
    """A CLI freeze without a cycle must still make a fresh observation."""
    with connection(task) as (db,_):
        exists=pending(db) is not None
        core.generation(db)
    if not exists:
        if not core.scan(task).get("complete"):
            raise ValueError("当前读取不完整，不能冻结")
    return brief(task,freeze=True)


def review(task,token,after=None):
    """Return a bounded, replayable page. The caller has to return its
    continuation id to consume it, so a lost CLI response cannot skip evidence."""
    import delivery
    import minimax
    with connection(task,True) as (db,_):
        core.enforce_binding(db)
        row=delivery.current(db,token)
        p=json.loads(row["packet"])
        core.verify(db,p["generation"])
        if get(db,"sealed_"+token):
            raise ValueError("已封稿，不再受理补读")
        anchor=json.loads(get(db,"anchor_"+token,"null"))
        if anchor:
            minimax.capture(get(db,"session_id"),core.ROOT,get(db,"agent"),anchor=anchor)
        key="page_"+token
        cursor=json.loads(get(db,key,"null"))
        if after:
            if not cursor or after!=cursor["key"]:
                raise ValueError("续读标记不属于本批当前页。省略 --after 重取当前页")
            for eid,nextpos in cursor["moves"]:
                orig=db.execute("""SELECT p.offset,length(e.body) FROM review_pages p
                                   JOIN events e ON p.eid=e.id WHERE p.token=? AND p.eid=?""",
                                (token,eid)).fetchone()
                if not orig:
                    raise ValueError("补读对应原文缺失，暂停确认")
                db.execute("INSERT INTO review_log VALUES(?,?,?,?)",
                           (token,eid,orig[0],nextpos if nextpos>=0 else orig[1]))
                if nextpos<0:
                    db.execute("DELETE FROM review_pages WHERE token=? AND eid=?",(token,eid))
                else:
                    db.execute("UPDATE review_pages SET offset=? WHERE token=? AND eid=?",(nextpos,token,eid))
            db.execute("DELETE FROM meta WHERE k=?",(key,))
            cursor=None
        moves=[]
        evidence=[]
        budget=6500
        rows=db.execute("""SELECT p.eid,p.offset,e.kind,e.src,e.stamp,length(e.body) size,
                    substr(e.body,p.offset+1,6500) body FROM review_pages p JOIN events e ON p.eid=e.id
                    LEFT JOIN signals s ON s.eid=e.id WHERE p.token=?
                    ORDER BY coalesce(s.weight,0) DESC,p.eid LIMIT 32""",(token,))
        for r in rows:
            if budget<250:
                break
            text=r["body"][:budget]
            pos=r["offset"]+len(text)
            moves.append([r["eid"],pos if pos<r["size"] else -1])
            evidence.append(dict(id=r["eid"],src=r["src"],kind=r["kind"],stamp=r["stamp"],
                                 start=r["offset"],length=r["size"],body=text))
            budget-=len(text)+100
        if not evidence:
            return dict(done=True,remaining=0,evidence=[])
        if not cursor:
            cursor=dict(key=uuid.uuid4().hex[:16],moves=moves)
            put(db,key,dump(cursor))
        count=db.execute("SELECT count(*) FROM review_pages WHERE token=?",(token,)).fetchone()[0]
        return dict(done=False,evidence=evidence,remaining=count,after=cursor["key"],
                    next="核实本页后用 --after 加返回的 after 继续。直到 done=true 才能封稿。")


def ack(task,token,summary=None,posted=False,readback_session=None,reviewed_wording=False):
    # Fail rather than accidentally honour a pre-V2 instruction.
    raise ValueError("旧 ack 已停用。请在发出前 seal，下一轮以 reconcile 核对本机最终消息")


def cancel(task,token):
    with connection(task,True,True) as (db,d):
        r=pending(db)
        if not r or r["token"]!=token:
            raise ValueError("没有该待发批次")
        db.execute("UPDATE reports SET cancelled=1 WHERE token=?",(token,))
        db.execute("DELETE FROM review_pages WHERE token=?",(token,))
        core.log_action(db,"cancel",token=token)
        return dict(cancelled=token,baseline=int(get(db,"baseline")))


def page(task,after=0,through=None,kind=None,limit=10,src=None):
    with connection(task) as (db,d):
        clauses=["id>?"]
        args=[after]
        for key,value in (("id<=?",through),("src=?",src),("kind=?",kind)):
            if value is not None:
                clauses.append(key)
                args.append(value)
        rows=db.execute("SELECT * FROM events WHERE "+" AND ".join(clauses)+" ORDER BY id LIMIT ?",
                        args+[max(1,min(40,limit))]).fetchall()
        return dict(next_after=rows[-1]["id"] if rows else None,events=[take(row,1100) for row in rows])


def evidence(task,eid,start=0):
    with connection(task) as (db,d):
        r=db.execute("SELECT * FROM events WHERE id=?",(eid,)).fetchone()
        if not r or start<0:
            raise ValueError("未找到记录或起点错误")
        result=dict(r)
        result["length"]=len(r["body"])
        result["body"]=r["body"][start:start+5000]
        result["next_start"]=start+len(result["body"]) if start+len(result["body"])<result["length"] else None
        return result


def search(task,query,limit=3):
    if not query.strip():
        raise ValueError("请输入检索词")
    with connection(task) as (db,d):
        n=max(1,min(20,limit))
        hits=[]
        # Match across adjacent CJK text blocks in the same record, never
        # across separate messages or pieces of a number. Return original
        # offsets and the untouched text for any subsequent quotation.
        locate="instr(lower(body),lower(?))"
        if len(query)<=120 and re.search(r"[\u3400-\u9fff]{2}",query):
            pattern=re.compile("".join(
                (r"[ \t\n]{0,12}" if i and "\u3400"<=query[i-1]<="\u9fff" and "\u3400"<=c<="\u9fff" else "")
                +re.escape(c) for i,c in enumerate(query)),re.I)
            def inside(text):
                hit=pattern.search(text)
                return 1+hit.start() if hit else 0
            db.create_function("inside_block",1,inside,deterministic=True)
            locate="coalesce(nullif("+locate+",0),CASE WHEN instr(body,char(10)) THEN inside_block(body) ELSE 0 END)"
        for row in db.execute("SELECT *,"+locate+" AS pos FROM events WHERE pos>0 ORDER BY id DESC LIMIT ?",(query,n)):
            item=dict(row)
            item["body"]=row["body"][max(0,row["pos"]-170):row["pos"]+330]
            item["start"]=max(0,row["pos"]-170)
            hits.append(item)
        ars=db.execute("""SELECT a.*, (SELECT max(b.id) FROM archive b WHERE b.supersedes=a.id) AS replaced_by
                       FROM archive a WHERE instr(lower(topic||body),lower(?))>0 ORDER BY a.id DESC LIMIT ?""",(query,n))
        visible=db.execute("""SELECT token,published,body,instr(lower(body),lower(?)) AS pos
                            FROM reports WHERE published IS NOT NULL AND pos>0 ORDER BY rowid DESC LIMIT ?""",(query,n))
        excerpts=[dict(token=r["token"],published=r["published"],start=max(0,r["pos"]-170),
                   body=r["body"][max(0,r["pos"]-170):r["pos"]+330]) for r in visible]
        return dict(memory=[dict(a) for a in ars],events=hits,reports=excerpts)


def record(task,category,topic,body,refs,supersedes):
    if category not in ("目标","决定","争议","结论","否定","更正","文献","里程碑"):
        raise ValueError("普通笔记不能伪造用户原话、处理意见或系统记录")
    ids=[int(v) for v in refs.split(",")]
    body,topic=reader.safe(body),reader.safe(topic)[:220]
    if not topic.strip() or not body.strip() or len(body)>2400:
        raise ValueError("记录需有主题与正文，限 2400 字")
    with connection(task,True) as (db,d):
        supported=[]
        for i in ids:
            event=db.execute("SELECT kind,body FROM events WHERE id=?",(i,)).fetchone()
            if not event:
                raise ValueError("证据编号不属于当前监测记录")
            if event["kind"]=="user":
                source=attention.detection_view(event["body"])
                codes=set(attention.signals("user",source))
                # "没有撤回" and a quoted instruction are not evidence of
                # a withdrawal. Restrict any correction to the same subject.
                for verb,code in (("撤回","withdraw"),("否决","deny")):
                    if code in codes and "uncertain" not in codes and verb in source:
                        supported.extend((verb,v) for v in re.findall(verb+r"([^，。！？,;；\n]+)",source))
        words=claims.remaining(attention.detection_view(body+"。"+topic))
        for claim in claims.STATEMENT.finditer(words):
            obj=re.split(r"[，。！？,;；\n]",words[claim.end():],maxsplit=1)[0].strip()
            if category not in ("否定","更正") or not any(
                     verb in claim.group(0) and len(obj)>=2 and obj in text for verb,text in supported):
                raise ValueError("笔记不能代替用户判断授权。请引用来源及原句，仅记为待核线索")
        if supersedes is not None and not db.execute("SELECT 1 FROM archive WHERE id=? AND category NOT IN ('用户原话','事项处理','保留限制')",(supersedes,)).fetchone():
            raise ValueError("找不到可修正的档案。用户原话和事项处理不能被普通笔记覆盖")
        k=db.execute("INSERT INTO archive(stamp,category,topic,body,refs,supersedes) VALUES(?,?,?,?,?,?)",
                     (now(),category,topic,body,json.dumps(ids),supersedes)).lastrowid
        return dict(saved=k)


def alerts(task,after=0,limit=10):
    with connection(task) as (db,d):
        data=attention.snapshot(db,after,limit)
        if after==0 and attention.ready(db):
            data["priority"]=attention.overview(db,int(get(db,"baseline")))["candidates"]
        return dict(data,sources=sources(db),
                    note="待核实线索独立于汇报基准。priority 供优先核查，candidates 按编号分页。无自动外发")


def resolve(task,eid,ref,reason):
    """Only a verified recovery can be closed from source evidence alone."""
    reason=reader.safe(reason)
    if not 3<=len(reason)<=500:
        raise ValueError("提供 3 到 500 字的核实理由")
    with connection(task,True) as (db,d):
        item=db.execute("""SELECT e.* FROM events e JOIN attention a ON e.id=a.eid
                         WHERE e.id=? AND a.closed IS NULL""",(eid,)).fetchone()
        evidence=db.execute("SELECT * FROM events WHERE id=?",(ref,)).fetchone()
        if not item or not evidence or ref<=eid:
            raise ValueError("需要仍未结案的事项与对应的后续证据")
        if item["kind"] not in ("gap","unavailable"):
            raise ValueError("来源中的表态不能审批或关闭科研争议。需用 propose 生成限定事项，再核对专用会话用户回复")
        if (item["src"]!=evidence["src"] or evidence["kind"] not in ("recovered","revision")
                or db.execute("SELECT problem FROM sources WHERE id=?",(item["src"],)).fetchone()[0]):
            raise ValueError("需要同一来源已恢复的证据")
        if db.execute("""SELECT 1 FROM events WHERE src=? AND id>? AND kind IN ('gap','unavailable')""",
                      (item["src"],ref)).fetchone():
            raise ValueError("恢复之后再次失联，需用最近恢复的证据")
        db.execute("UPDATE attention SET closed=?,resolution=?,ref=? WHERE eid=?",(now(),reason,ref,eid))
        db.execute("INSERT INTO archive(stamp,category,topic,body,refs) VALUES(?,?,?,?,?)",
                   (now(),"复核","同源采集恢复",reason,dump([eid,ref])))
        return dict(resolved=eid,ref=ref,open_count=attention.snapshot(db)["open_count"])


TOPICS={"method":"方法或判断口径","sample":"样本取舍","risk":"结论可靠性",
        "scope":"适用范围或授权证据","timeline":"关键进度或中止"}


def flag(task,eid,topic,quote):
    """An additional lead tied to existing evidence. Never an approval.
    Append an event so old evidence may be raised without rewriting history."""
    if (topic not in TOPICS or not 4<=len(quote)<=180 or reader.safe(quote)!=quote or
            any(c in quote for c in ("\n","\r","<",">","[隐藏]"))):
        raise ValueError("必须提供原证据内清楚的一行短句，限 4–180 字")
    with connection(task,True) as (db,d):
        core.enforce_binding(db)
        ev=db.execute("""SELECT src,kind,body FROM events WHERE id=? AND kind IN
                         ('assistant','user','goal','result','objective','event')""",(eid,)).fetchone()
        if not ev or quote not in ev["body"]:
            raise ValueError("找不到对应原句，不能直接转写推测或其他任务的材料")
        prev=db.execute("SELECT ref FROM flagged WHERE eid=? AND topic=? AND quote=?",(eid,topic,quote)).fetchone()
        if prev:
            return dict(existing=prev[0],created=False)
        r=pending(db)
        text=f"证据 {eid} 涉及{TOPICS[topic]}。摘录「{attention.safe_quote(quote,126)}」。需另行核实。"
        ref=core.event(db,ev["src"],"flag",text)
        db.execute("INSERT INTO flagged VALUES(?,?,?,?)",(eid,topic,quote,ref))
        core.log_action(db,"additional_lead",event=eid,ref=ref,topic=topic)
        return dict(created=True,ref=ref,source_event=eid,
                    pending_needs_refresh=bool(r and not get(db,"sealed_"+r["token"])),
                    note="仅新建待核提醒，未授权任何操作。未封稿的旧批次需重新准备，已封稿者仍先核对回执。")


def priority(task):
    """One urgent check, independent of any draft. No timer or publication.
    Repeating an unreported alert is intentional until formal verification."""
    result=core.scan(task)
    if result.get("stopped"):
        return dict(stopped=True)
    with connection(task) as (db,d):
        if get(db,"enabled")!="1":
            return dict(stopped=True)
        baseline=int(get(db,"baseline"))
        items=attention.overview(db,baseline)
        if attention.ready(db):
            items["topics"]=briefing.topics(db,baseline)
        problems=[dict(id=r["id"],issue=r["problem"]) for r in db.execute(
            "SELECT id,problem FROM sources WHERE active=1 AND problem!=''")]
        return dict(complete=bool(result.get("complete")),baseline=baseline,issues=problems,
                    urgent=bool(not result.get("complete") or items["new_count"]),attention=items,
                    reminder=briefing.reminder(items) if get(db,"onboard") else attention.footer(db,{"after":baseline}),
                    scope="只检查，不发消息、不生成简报、不推进基准。未核实的提醒可能仍会出现。")
