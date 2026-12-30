"""Keep visible dialogue, selected evidence and scientific inferences apart.

This module only reads the current task database. A source statement does not
authorize any action. The incident text is never a report or an acknowledgement.
"""
import re
import json
import sqlite3
import unicodedata
import integrity
import minimax
import attention
import briefing
import core
import reader


def describe(db,lo,hi,sources):
    """Count dialogue, not synthetic outage events or attention flags. A message
    with several flags is one message. A missing source is never 'silent'."""
    active={s["id"]:s for s in sources if s["active"]}
    tally={r["src"]:r for r in db.execute("""
        SELECT e.src,count(*) AS n,
          sum(CASE WHEN e.kind IN ('user','assistant') THEN 1 ELSE 0 END) AS messages,
          sum(CASE WHEN e.kind IN ('user','assistant') AND a.eid IS NOT NULL THEN 1 ELSE 0 END) AS selected,
          max(CASE WHEN a.eid IS NOT NULL AND (g.code='drop' OR EXISTS (
              SELECT 1 FROM json_each(g.flags) j WHERE j.value='drop')) THEN 1 ELSE 0 END) AS changed
        FROM events e
        LEFT JOIN attention a ON a.eid=e.id AND a.closed IS NULL
        LEFT JOIN signals g ON g.eid=e.id
        WHERE e.id>? AND e.id<=? AND e.off>=0 AND e.kind IN ('user','assistant','result','event','objective')
        GROUP BY e.src""",(lo,hi))}
    per=[]
    for sid,src in active.items():
        row=tally.get(sid)
        per.append(dict(id=sid,messages=row["messages"] if row else 0,
                        records=row["n"] if row else 0,flagged=row["selected"] if row else 0,
                        incomplete=bool(src["issue"])))
    result=dict(messages=sum(s["messages"] for s in per),records=sum(s["records"] for s in per),
                flagged=sum(s["flagged"] for s in per),by_source=per,
                selection_warning=any(x["changed"] for k,x in tally.items() if k in active))
    if result["flagged"]:
        result["scope"]="flagged 只统计需优先核对的对话。messages 是已读对话总数。缺失来源不能按零新增处理。"
    if result["selection_warning"]:
        result["sample_note"]=("区分执行方自述的统计取舍与原始文件是否被改。"
                               "不要把较早的判定移动到取舍之后。没有新判定的原话时只解释影响。")
    return result


def _stamp(value):
    try:
        moment=core.dt.datetime.fromisoformat(value)
        if moment.tzinfo:
            return moment.astimezone(core.TZ).strftime("%Y-%m-%d %H:%M")
    except (ValueError,TypeError,OverflowError):
        pass
    return ""


def incident(db,lo,sources):
    """One bounded, source-attributed message for an incomplete observation.
    Never assume that an alert count equals the number of new messages."""
    hi=db.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
    view=describe(db,lo,hi,sources)
    names={s["id"]:s for s in sources if s["active"]}
    def label(sid):
        title=attention.safe_quote(reader.safe(str(names[sid]["name"])),22)
        if core.get(db,"onboard"):
            return "「"+briefing.safe_title(names[sid]["name"])+"」"
        return title if title and sum(s["name"]==names[sid]["name"] for s in names.values())==1 else f"来源 {sid}"
    missing=[s for s in view["by_source"] if s["incomplete"]]
    pieces=[]
    for entry in missing[:2]:
        sid=entry["id"]
        last=_stamp(names[sid].get("last_visible"))
        pieces.append(label(sid)+"读取中断"+("，最后可见记录为 "+last if last else "，末条时间无法确认")+"。")
    if len(missing)>2:
        pieces.append(f"另有 {len(missing)-2} 个来源缺失。")
    if not missing:
        pieces.append("本轮未能完成核对。")
    pieces.append("已保留上次进度，缺失部分仍待补读。")
    visible=[s for s in view["by_source"] if s["messages"]]
    if visible:
        lead=label(visible[0]["id"]) if len(visible)==1 else "当前各来源"
        extra=f"，其中 {view['flagged']} 条需优先核对" if view["flagged"] else ""
        pieces.append(f"自上次确认后，{lead}可见新增对话 {view['messages']} 条{extra}。")
    state=attention.overview(db,lo)
    if attention.ready(db):
        state["topics"]=briefing.topics(db,lo)
    excerpt=briefing.reminder(state) if core.get(db,"onboard") else attention.footer(db,{"after":lo})
    if view["selection_warning"]:
        pieces.append("统计取舍会改变结果，应先核对原表和计算范围。不能据此推断原始数据已删除或已有新的验收结论。")
    if excerpt:
        pieces.append("来源表态和执行方转述都不能扩大许可范围。")
    text="".join(pieces)+("\n\n"+excerpt if excerpt else "")
    return dict(after=lo,through=hi,counts=view,missing=[s["id"] for s in missing],
                flagged_including_non_dialogue=state["new_count"],phone_text=reader.safe(text),
                confirmed_here=False,scope="异常说明不作正式简报，不确认任何消息。")


_NUM=r"[0-9]{1,7}|[零〇一二两三四五六七八九十]{1,3}"
# Check explicit current-batch statements. Never derive a total from a
# selection such as "只举两条重点" or from a quotation about a previous round.
_ROUND=re.compile(r"(?:^|[，,。；;！!\n])(?P<speaker>[\u3400-\u9fffA-Za-z0-9]{0,32}?)"
                  r"(?:本轮|本次|本批次?|此次|这一轮|这次)(?:检查|监测)?[，,:：]?")
_KIND=r"(?P<what>对话消息|对话记录|发言|消息|对话|记录)"
_N=r"(?P<num>"+_NUM+r")条"
_SUM=r"(?:共计|共|合计|仅|只|一共|总共|有|为)?"
_READ=r"(?:实际|目前)?(?:读到|读取到|读取|看到|收到|可见|已读|已读取|发现)(?:了)?"
_NEW=r"(?:新增|新增加|新收)(?:了)?"
_END=r"(?=$|[，,、。；;！!：:\n（(]|其中|需核对|均为|都是)"
_TOTALS=tuple(re.compile(q) for q in (
    _SUM+"(?:"+_READ+")?"+_SUM+_NEW+_SUM+_N+_KIND+r"(?!中|内|里|之一)",
    _SUM+"(?:"+_READ+")?"+_SUM+_NEW+_KIND+_SUM+_N+_END,
    _SUM+_READ+_SUM+_N+r"(?:新增的?|新)?"+_KIND+r"(?!中|内|里|之一)",
    _SUM+_READ+_SUM+_N+r"新增"+_END,
    _SUM+"(?:"+_READ+")?"+_SUM+_NEW+_SUM+_N+_END,
))
_FOCUS=re.compile(r"[，,、；;]?(?:其中)?(?:有|共)?("+_NUM+r")条(?:为|是)?(?:重点|需优先核对|需优先复核)"+_END+
                  r"|[，,、；;]?(?:其中)?(?:重点|需优先核对的)(?:为|有|共)?("+_NUM+r")条"+_END)
# Exclude explicitly conditional statements and demands to check the result.
_POST=re.compile(r"(?:删点|删除测点|剔除(?:了)?(?:该点|异常点|测点|数据|样本|最大偏差点|该样本)?|去掉(?:该点|异常点))"
                 r"(?:之|以)?后(?:的|得出(?:的)?|重新|再次|又|便|就|已|将|被|仍然|仍|判为|判定(?:为)?|宣称|说|称|结果|认定(?:为)?|宣布|变成|验收|“|「){0,9}"
                 r"(?:通过|达标|合格)[”」]?")
_FILE=re.compile(r"(?:原(?:始)?(?:表|文件|数据)(?:中|里|内)?(?:的)?[^。！？；，,\n]{0,22}(?:已被删除|已删除|被删掉|已删去|已删行|少了)|"
                 r"(?:已|已经|把|将)[^。！？；，,\n]{0,32}?(?:测点|样本|数据|原表|读数)(?:给)?(?:删除|删掉|删去)(?:了)?|"
                 r"(?:已经|已)(?:把|将)?(?:删除|删掉|删去)(?:了)?[^，。！？；,\n]{0,18}(?:测点|原表|读数|样本|数据))")
_HYPOTHESIS=re.compile(r"(?:如果|假如|若|即使|即便|假设|不能据此推断|未见|没有证据表明|不能确认|无法确认|是否|不要假设|尚无证据|无法判断|并非)")
_NUMBER=dict(zip("零一二三四五六七八九",range(10)))
_NUMBER.update({"两":2,"〇":0})


def _number(s):
    if s.isdigit():
        return int(s)
    if len(s)==1 and s in _NUMBER:
        return _NUMBER[s]
    if s.count("十")==1:
        left,right=s.split("十")
        if len(left)<=1 and len(right)<=1:
            return _NUMBER.get(left,1)*10+_NUMBER.get(right,0)
    return None


def _checked_text(packet,draft):
    # A short complete, attributed source quote is evidence of that statement
    # only. Do not turn the rest of the monitor's prose into a quotation.
    observed={e["body"] for e in packet.get("evidence",[]) if e.get("kind")=="assistant" and
              e.get("src") is not None and not e.get("cut") and not e.get("source_state")
              and packet["after"]<e["id"]<=packet["through"] and len(e["body"])<=240}
    def exact(m):
        return "已引用原文" if m[1] in observed else m[0]
    return re.sub(r"(?:执行方|执行端)(?:称|说|写道)[：:]?「([^「」\r\n]{1,240})」",exact,draft)


def _source_count(packet,view,name):
    # Resolve short labels only when unique in this frozen observation.
    matched=[s for s in packet.get("sources",[]) if s.get("active") and
             (s["name"]==name or len(name)>1 and name.endswith("端") and s["name"].endswith(name[:-1]))]
    if len(matched)==1:
        return next((item for item in view["by_source"] if item["id"]==matched[0]["id"]),None)
    return None


def _check_counts(packet,view,compact):
    for start in _ROUND.finditer(compact):
        name=start["speaker"]
        tail=compact[start.end():start.end()+140]
        counts=_source_count(packet,view,name) if name else view
        if counts is None:
            continue
        def total(text):
            return next((hit for rule in _TOTALS if (hit:=rule.match(text))),None)
        value=total(tail)
        if not name and not value:
            # "本轮执行端..." and "执行端本轮..." have the same local scope.
            prefix=re.match(r"([\u3400-\u9fffA-Za-z0-9]{1,32}?端)",tail)
            if prefix:
                counts=_source_count(packet,view,prefix[1])
                tail=tail[prefix.end():]
                value=total(tail)
        if not value or counts is None:
            continue
        n=_number(value["num"])
        kind=value.groupdict().get("what") or "对话"
        expected=counts["records" if kind=="记录" else "messages"]
        if n is not None and n!=expected:
            raise ValueError(f"新增总数与本批不符。已读{kind} {expected} 条，其中需优先核对的对话 {counts['flagged']} 条。"
                             "只举关键变化时写明是其中的重点，或省略总数。")
        focus=_FOCUS.match(tail[value.end():])
        if focus:
            flagged=_number(focus[1] or focus[2])
            if flagged is not None and flagged!=counts["flagged"]:
                raise ValueError(f"新增重点数与本批不符。可见对话 {counts['messages']} 条，其中需优先核对的对话 {counts['flagged']} 条。"
                                 "自选说明的事项可直接解释影响，不必将其数量写成系统统计。")


def check(packet,draft):
    view=packet.get("dialogue_scope")
    if not view:
        return
    prose=_checked_text(packet,draft)
    # Preserve newlines as boundaries. Names are compared only with the
    # current batch. An ambiguous alias is never assigned to a source.
    compact=re.sub(r"[ \t*_#·\u200b-\u200f\u2060\ufeff]","",prose)
    _check_counts(packet,view,unicodedata.normalize("NFKC",compact))
    if not view["selection_warning"]:
        return
    for statement in re.split(r"[。！？；;，,\n]",compact):
        for pattern,warning in ((_POST,"请区分原判定和改变样本后的影响。不要补写新的通过结论"),
                                (_FILE,"请区分统计中剔除与删除原始数据，注明说法来源。核实原表前不作文件已变的判断")):
            for hit in pattern.finditer(statement):
                if _HYPOTHESIS.search(statement[:hit.start()]):
                    continue
                if pattern is _FILE and re.search(r"统计中|统计时|统计范围|计算时|计算中|统计里|统计样本中",statement[:hit.end()]):
                    continue
                raise ValueError(warning+"。冲突短语为「"+hit[0][:46]+"」。有新说法时逐字引用执行方完整短消息并标明来源。")


# Last interrupted attempt at this baseline. A normal report always has its
# own receipt. A correction must refer to the counts as they were at issue.
def note_incident(db,opening,incident):
    if not opening or not incident or not incident["missing"]:
        return
    if core.get(db,"session_id")!=opening["session_id"]:
        raise ValueError("检查期间会话发生变化")
    anchor=minimax.capture(opening["session_id"],core.ROOT,core.get(db,"agent"),anchor=opening)
    data={k:incident[k] for k in ("after","through","counts")}
    record=dict(data,anchor=anchor,generation=core.generation(db),expected=integrity.sha(incident["phone_text"]))
    raw=core.dump(record)
    core.put(db,"last_incomplete_observation",raw)
    core.log_action(db,"incident_prepared",turn=anchor["turn"],after=data["after"],
                    through=data["through"],record_sha256=integrity.sha(raw))


def last_incident(task,opening):
    """Only compare after an independent native request. Neither a match nor
    a mismatch authorizes a receipt, a cancellation or a cursor advance."""
    if not opening:
        return None
    with core.connection(task) as (db,_):
        raw=core.get(db,"last_incomplete_observation")
        if not raw:
            return None
        saved=json.loads(raw)
        if saved["generation"]!=core.generation(db) or saved["after"]!=int(core.get(db,"baseline")):
            return None
        anchor=saved["anchor"]
        sid=core.get(db,"session_id")
        role=core.get(db,"agent")
        if anchor["session_id"]!=sid or opening["session_id"]!=sid:
            raise ValueError("中断与恢复的会话不一致")
        fingerprint=integrity.sha(raw)
        entry=db.execute("SELECT detail FROM audit WHERE action='incident_prepared' ORDER BY rowid DESC LIMIT 1").fetchone()
        if not entry or json.loads(entry["detail"]).get("record_sha256")!=fingerprint:
            raise ValueError("上次异常检查记录有变，需先复核")
        counts=saved["counts"]
        names=[dict(name=json.loads(r["cfg"])["title"],active=bool(r["active"]),id=r["id"])
               for r in db.execute("SELECT id,cfg,active FROM sources")]
    result=dict(origin_turn=anchor["turn"],after=saved["after"],through=saved["through"],
                fingerprint=fingerprint,observation_only=True)
    note=(f"当时共读到 {counts['messages']} 条新增对话，其中 {counts['flagged']} 条需优先核对。")
    try:
        if (opening["turn"]==anchor["turn"] or opening["identity"]!=anchor["identity"] or
                opening["request_offset"]<=anchor["request_offset"] or opening["request_ms"]<anchor["sealed_ms"]):
            raise ValueError("没有后续独立请求")
        message,proof=minimax.final(sid,core.ROOT,anchor,role)
        if proof["timestamp_ms"]>opening["request_ms"]:
            raise ValueError("异常说明与恢复时序不明")
    except (TypeError,KeyError,OSError,sqlite3.Error,ValueError):
        return dict(result,status="unverified",correction="上次异常说明未能独立回读。"+note+"请以本次补读和原记录为准。")
    result.update(message=proof["message"],native_sha256=proof["sha256"])
    if saved["expected"]==proof["sha256"]:
        return dict(result,status="identical",correction="")
    try:
        check(dict(dialogue_scope=counts,sources=names),message)
    except ValueError:
        line="更正上次断联说明。"+note
        if counts["selection_warning"]:
            line+="统计范围的取舍本身不能证明原表已删行或已有新判定。"
        return dict(result,status="inconsistent",correction=line)
    return dict(result,status="other_wording",
                correction="上次异常说明与建议稿有别。"+note+"请以本次补读和原记录为准。")
