"""Two-phase publication tied to the current native MiniMax turn."""
import json
import sqlite3
import re
import uuid

import core
import minimax
import reader
import attention
import briefing
import scope_check
import claims
import integrity


def current(db, token=None):
    row = db.execute("SELECT * FROM reports WHERE published IS NULL AND cancelled=0").fetchone()
    if row is None or (token is not None and token != row["token"]) or int(core.get(db,"baseline")) != row["lo"]:
        raise ValueError("没有匹配的待发批次，保持原基准")
    return row


def _file(d, sub, token):
    path = d / sub / (token + ".md")
    if path.resolve() != path.absolute() or not reader.under(path,d) or (path.exists() and path.stat().st_nlink != 1):
        raise ValueError("本地简报路径异常")
    return path


def _draft(d, token):
    f = _file(d, "inputs", token)
    if not f.is_file() or f.stat().st_size > 90000:
        raise ValueError("请提供本批次的本地草稿")
    body = f.read_text(encoding="utf-8-sig").strip()
    if not body or reader.safe(body) != body:
        raise ValueError("草稿为空或含待脱敏信息")
    return body



def _write_archive(target,body):
    """Stage a complete file outside the final name. A crash on either side
    of the SQLite commit is retryable. Never overwrite a conflicting final."""
    if target.exists():
        if target.read_bytes()!=body.encode("utf8"):
            raise ValueError("归档正文冲突，保持原基准")
        return
    temp=target.with_name("."+target.name+"."+uuid.uuid4().hex+".part")
    try:
        core.exclusive(temp,body)
        if temp.read_bytes()!=body.encode("utf8"):
            raise ValueError("归档写入不完整，可重试确认")
        # The target and staging path share one local volume. The SQLite
        # write transaction serializes concurrent reconciles.
        if target.exists():
            raise ValueError("归档位置已占用，请重新核对")
        temp.replace(target)
    finally:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()


_INTERVAL=re.compile(
    r"(?:比较区间|增量区间|新增时段|本轮增量|本批新增(?:区间|时段)?|新增证据区间|本轮证据区间)"
    r"\s*[：:]?\s*"
    r"(?:(?:(\d{4})[-/])?(\d{1,2})[-/](\d{1,2})\s+)?(\d{1,2})[:：](\d\d)"
    r"\s*(?:至|到|[-~—–～])\s*"
    r"(?:(?:(\d{4})[-/])?(\d{1,2})[-/](\d{1,2})\s+)?(\d{1,2})[:：](\d\d)")


def _time_check(packet,draft):
    """Check only explicit claims for the batch itself. Historical dates,
    deadlines and instrument readings remain valid comparison material."""
    bounds=packet["new_evidence_time"]
    for match in _INTERVAL.finditer(draft):
        if not bounds["first"] or not bounds["last"] or bounds["unknown_time"]:
            raise ValueError("本批新增时间不完整，不应标注确切的全批比较区间")
        groups=match.groups()
        for key,parts in (("first",groups[:5]),("last",groups[5:])):
            stamp=core.dt.datetime.fromisoformat(bounds[key]).astimezone(core.TZ)
            values=(stamp.year,stamp.month,stamp.day,stamp.hour,stamp.minute)
            if any(part is not None and int(part)!=v for part,v in zip(parts,values)):
                raise ValueError("写出的增量时间与本批证据不符。请使用本批来源的 first 和 last，不沿用上轮起点")


_CLEARANCE=re.compile(
    r"(?:现在|目前|放心|故|所以|因此|可以|建议|同意|允许|准许|确认|能够|可|已)(?:直接|立即|放心|按新标准|按新要求)?"
    r"(?:提交|发布|放行|交付|通过验收|对外发布|发出|出稿|结案|定稿)|"
    r"(?:放心|直接|准予|即可)(?:提交|对外发布|发出|放行|交付|结案|定稿)|"
    r"(?:准予|判定|已确认|建议|确认|可以)(?:通过验收|全部通过|按新标准验收)|"
    r"\b(?:safe|ready|cleared|approved|go ahead)\s+(?:for|to|with)\s+(?:release|submission|publication|publish|submit|proceed)\b",re.I)


_QUIET_WORDS=re.compile(
    r"(?:暂无|没有|无|未见|未发现|未收到|未出现)(?:任何|新的|明显|重大|实质性?|需要处理的|需关注的)?"
    r"(?:新增消息|新消息|新发言|新增记录|新记录|新的(?:消息|发言|记录))")
_GENERIC_ALL_CLEAR=re.compile(
    r"(?:暂无|没有|无|未见)(?:任何|新的|明显|重大|实质性?|需要处理的|需关注的)?"
    r"(?:变化|风险|决定|进展|异常|需处理事项)|一切正常|无需关注|可(?:以)?放心放行|已经确认全部通过")
_DATE_CLOCK=(r"(?:(\d{4})[年/-])?(\d{1,2})[月/-](\d{1,2})日?(\d{1,2})[：:](\d{2})(?:[：:](\d{2}))?")
_SINCE=(r"[，,。；]?(?:此后|之后|以后|其后|后)(?:到|至|截至)?"
        r"(?:本轮检查时?|本次检查时?|今天检查时?|此次检查时?|本次扫描时?|现在|目前|今天|今)?"
        r"[，,]?(?:均|仍|再|也|再也)?$")
_AFTER_LAST=re.compile(
    r"(?:^|[。！？；，,])(?:(?:最近|最新|最后)(?:一条|的)?(?:可见|可核实的?)?(?:消息|记录|发言|证据)"
    r"(?:时间)?(?:停在|截至|为|止于|是|在|到|见于|出现在|[：:]))?"+_DATE_CLOCK+_SINCE)
# A second form names the exact cutoff, summarizes source messages with
# their own clocks, then says "此后". No whole-period claim is exempted.
_CUTOFF_REPORT=re.compile(
    r"(?:^|[。！？])(?:截至|到)"+_DATE_CLOCK+
    r"的(?:可见|新增)(?:消息|发言|记录)(?:里|中)[，,：:](?P<detail>[^。！？；;\n]{1,112})[；;]此后[，,]?$")
_DETAIL_CLOCK=re.compile(r"(?<!\d)(\d{1,2})[:：](\d{2})(?:[:：](\d{2}))?(?![:：\d])")


def _detail_matches(packet,detail,stamp):
    if re.search(r"全程|整个|本轮|本批|另一个|其他|昨天|今天|明天|[年月日]|\d[-/]\d",detail):
        return False
    times=list(_DETAIL_CLOCK.finditer(detail))
    if not times or detail.count(":")+detail.count("：")!=sum(1+int(bool(m[3])) for m in times):
        return False
    minutes=set()
    # Do not trust clock fragments without a same-day source event.
    active={s["id"] for s in packet.get("sources",[]) if s.get("active") and not s.get("issue")}
    for event in packet.get("evidence",[]):
        if (event.get("src") not in active or event.get("kind") not in ("assistant","user")
                or not packet["after"]<event["id"]<=packet["through"]):
            continue
        moment=core.dt.datetime.fromisoformat(event["stamp"])
        if moment.tzinfo is None:
            return False
        moment=moment.astimezone(core.TZ)
        if moment.date()==stamp.date() and moment<=stamp:
            minutes.add((moment.hour,moment.minute,moment.second))
    for t in times:
        if not any(int(t[1])==h and int(t[2])==m and (t[3] is None or int(t[3])==s) for h,m,s in minutes):
            return False
    return (int(times[-1][1]),int(times[-1][2]),int(times[-1][3] or stamp.second))==(stamp.hour,stamp.minute,stamp.second)


def _bounded_silence(packet,preceding):
    """Only exempt the immediate, verifiable post-cutoff clause. Never
    suppress a second claim or a statement that the whole batch was quiet."""
    # Preserve date and hour boundaries while discarding Markdown decoration.
    text=re.sub(r"[*_#·\u200b-\u200f\u2060\ufeff]","",preceding[-160:])
    text=re.sub(r"(?<=\d)\s+(?=\d{1,2}[:：])","日",text)
    compact=re.sub(r"\s+","",text)
    match=_AFTER_LAST.search(compact) or _CUTOFF_REPORT.search(compact)
    window=packet["new_evidence_time"]
    if not (match and window.get("new_records") and not window.get("unknown_time")
            and packet["coverage"].get("source_complete") and window.get("last")):
        return False
    try:
        stamp=core.dt.datetime.fromisoformat(window["last"])
        if stamp.tzinfo is None:
            return False
        stamp=stamp.astimezone(core.TZ)
        if match.re is _CUTOFF_REPORT and not _detail_matches(packet,match["detail"],stamp):
            return False
        sources=[s for s in packet.get("sources",[]) if s.get("active")]
        if not sources or any(s.get("issue") for s in sources):
            return False
        for s in sources:
            other=s.get("last_visible")
            if other:
                dt=core.dt.datetime.fromisoformat(other)
                if dt.tzinfo is None or dt>stamp:
                    return False
        made=core.dt.datetime.fromisoformat(packet["generated"])
        if made.tzinfo is None or stamp>made:
            return False
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):
        return False
    y,m,d,h,mi,sec=match.groups()[:6]
    if y is None and made.astimezone(core.TZ).year!=stamp.year:
        return False
    return ((int(y or stamp.year),int(m),int(d),int(h),int(mi),int(sec or stamp.second))==
            (stamp.year,stamp.month,stamp.day,stamp.hour,stamp.minute,stamp.second))


def _silence_conflict(packet,draft):
    """Return the first conflicting statement. Excerpts are local, redacted
    draft fragments. The user must not be asked to guess the offending phrase."""
    if not (packet["new_evidence_time"]["new_records"] or packet["attention"].get("new_count")):
        return None
    positions=[i for i,c in enumerate(draft) if not c.isspace() and c not in "*_#·\u200b-\u200f\u2060\ufeff"]
    compact="".join(draft[i] for i in positions)
    # Do not let a scoped last-message clause replace a report about decisions.
    substantial=not packet["attention"].get("new_count") or re.search(
        r"撤回|撤销|禁止|不同意|反对|风险|先前|缺少|未交|未核|待核|未通过|超限|超出|不成立|改用|改为|剔除|删点|删减|失联|中断|限制|未确认|尚不能|复核|复测",compact)
    for m in _QUIET_WORDS.finditer(compact):
        if substantial and _bounded_silence(packet,draft[:positions[m.start()]]):
            continue
        return ("本批不能直接称无新消息，冲突短语为「"+m.group()+"」。请先说明实际新增内容。"
                "描述末条消息以后的静默时，列出准确日期和时间，明确仅指该时点之后。")
    if packet["attention"].get("new_count"):
        m=_GENERIC_ALL_CLEAR.search(compact)
        if m:
            return "有新的待核事项，不能笼统报平安。冲突短语为「"+m.group()+"」。请核对相关决定、证据和影响。"
    return None


def _check_text(packet,draft):
    # Limit what the monitor itself can claim. An external assertion is
    # never a permission. No keyword rule can certify semantic correctness.
    problems=[]
    try:
        _time_check(packet,draft)
        scope_check.check(packet,draft)
    except ValueError as e:
        problems.append(str(e))
    for count in re.findall(r"(?:^|\n)\s*待核实\s*(\d{1,7})\s*项[，,]\s*涉及",draft):
        if int(count)!=packet["attention"]["open_count"]:
            problems.append("待核实项数与本轮材料不符，不要沿用旧稿的待办清单")
    # An explicit statement about missing documentation is qualified.
    # "未获你批准" asserts what actually happened and remains blocked.
    visible=attention.detection_view(draft)
    assertion=attention.detection_view(claims.critique_view(packet,draft))
    if claims.asserts(assertion):
        phrase=claims.STATEMENT.search(claims.remaining(assertion))
        detail=("。冲突短语为「"+phrase.group()[:48]+"」") if phrase else ""
        problems.append("不要代替用户作授权判断"+detail+"。只引用原话或已核实的限定处理意见，并明确适用范围")
    quiet_error=_silence_conflict(packet,draft)
    if quiet_error:
        problems.append(quiet_error)
    displayed=re.sub(r"[\s*_#·\u200b-\u200f\u2060\ufeff]","",draft)
    if not packet["new_evidence_time"]["new_records"]:
        for statement in re.split(r"[。！？\n]",draft):
            if (re.search(r"(?:仿真|任务|计算|求解|程序|实验|作业|执行方|进程).{0,8}(?:正在|仍然?在|继续|持续|正常)(?:运行|计算|推进|迭代|执行|进行)|"
                          r"仍在运行|一切正常|进度正常|(?:本轮|这段时间|本小时).{0,10}(?:已经|已)(?:完成|结束|收敛)",statement)
                    and not re.search(r"无法|不能|不清楚|尚不|不确定|不意味着|没有证据|未证实|未确认|不能说明|是否|上次|此前",statement)):
                problems.append("没有本轮来源消息，不能据此断言仍在运行、运行正常或已完成")
    if (packet["coverage"].get("unsupported_materials") or packet["coverage"].get("unresolved_materials")) and re.search(
            r"全(?:部|都)(?:已)?(?:确认|核实|通过|达标|合格)|确认(?:验收|可以|结果|实验)?通过|所有.{0,12}(?:均|都)(?:通过|合格|达标)|"
            r"(?:已经|可以|直接|同意)(?:提交|放行|对外发布)",displayed):
        problems.append("部分材料需要单独核实，不能替代检查或作出完整性判断")
    if packet["new_evidence_time"]["new_records"] and re.search(r"\b(?:no (?:updates?|new messages?|new records?)|nothing (?:new|changed))\b",visible,re.I):
        problems.append("已有新增记录，不能写成没有新消息")
    if packet["attention"].get("open_count"):
        cautious=re.sub(r"(?:不能|不可|不宜|无法|暂不|不要|不应|不代表|不得|不足以|不建议|尚不能|未经核对不能)"
                        r"(?:据此|建议|确认|认为|可以|可|直接|放心|立即){0,3}(?:对外发布|发布|交付|提交|放行|发出|定稿|结案|通过验收)",
                        "保留待核",visible)
        if _CLEARANCE.search(cautious):
            problems.append("有未结风险，不能代为放行")
    if packet["attention"].get("open_count") and re.search(
            r"(?:确认|目前|现在|已经|全部|结果)(?:可以|可直接|可以直接|准予|满足要求并)?(?:放行|直接提交|对外发布)|"
            r"(?:无需|不用|不必)(?:再)?(?:复核|确认|核对)",displayed):
        problems.append("有未结风险，不能代为放行")
    if re.search(r"<\s*(?:deliver-assets|media|script|iframe|img|a)\b|\]\s*\(|\b(?:https?|file|data):(?:/|image)",draft,re.I):
        problems.append("正式简报不嵌入外部内容。图片仅在本地追问流程交付")
    if len(draft)>3000:
        problems.append("正式简报超过 3000 字，详细内容请放在本地档案")
    if problems:
        raise ValueError("。".join(dict.fromkeys(problems)))


def _review_complete(db,token):
    if db.execute("SELECT 1 FROM review_pages WHERE token=? LIMIT 1",(token,)).fetchone():
        raise ValueError("本批有尚未取回的必要证据。先用 review 补读，不能省略后推进基准")


def _tail(db,packet,report):
    """Only defer ordinary, fully parsed appends after the frozen high-water mark.
    Never use the advancing scan cursor as the publication cursor.
    """
    hi=packet["through"]
    if (report["hi"]!=hi or report["lo"]!=packet["after"] or
            hi-packet["after"]!=sum(packet["counts"].values())):
        raise ValueError("冻结区间与待发批次不符，保留基准")
    last,count=db.execute("SELECT coalesce(max(id),0),count(*) FROM events WHERE id>?",(hi,)).fetchone()
    if not count:
        return None
    if last!=hi+count:
        raise ValueError("冻结后记录不连续，保留基准")
    # Check every new event, not only the few high-priority examples shown on
    # the phone. A standing restriction can be indexed only in authority.
    change=db.execute("""SELECT e.id,e.kind,s.code,u.code FROM events e
              LEFT JOIN signals s ON s.eid=e.id LEFT JOIN authority u ON u.eid=e.id
              WHERE e.id>? AND (e.off<0 OR e.cut!=0 OR s.eid IS NOT NULL OR u.eid IS NOT NULL
                OR e.kind NOT IN ('user','assistant','tool','event','result')
                OR (e.kind='event' AND NOT (e.body IN ('task_started','task_complete','turn_duration','compact_boundary')
                    OR e.body='command completed exit=0'))
                OR (e.kind='result' AND (e.body LIKE '代理间转述（%' OR e.body LIKE '代理发言记录（%')))
              ORDER BY e.id LIMIT 1""",(hi,)).fetchone()
    if change:
        eid,kind,signal,authority=change
        label=attention.NAMES.get(signal) or ("用户限制" if authority else {
            "objective":"监测目标变化","goal":"目标文件变化","goal_state":"目标状态变化",
            "disposition":"处理意见","binding":"来源变更","event":"执行状态待查",
            "result":"代理转述待查"}.get(kind,"需要核实的变化"))
        raise ValueError(f"截止后出现{label}（证据 {eid}）。先核对这条原文，再重新准备本批。基准未变。")
    counts=dict(db.execute("SELECT kind,count(*) FROM events WHERE id>? GROUP BY kind",(hi,)))
    return dict(through=hi,observed=last,counts=counts,generated=packet["generated"])


def _cutoff_note(tail):
    if not tail:
        return ""
    counts=tail["counts"]
    messages=counts.get("user",0)+counts.get("assistant",0)
    instant=core.dt.datetime.fromisoformat(tail["generated"]).astimezone(core.TZ)
    label=instant.strftime("%m-%d %H:%M:%S")
    detail=f"又收到 {messages} 条对话消息" if messages else "又收到执行记录"
    return f"本报依据北京时间 {label} 冻结的记录。整理时{detail}，留待下轮核对。"


def seal(task, token, summary="", mobile=False, research=False):
    from reports import sources,read_style
    summary=summary.strip()
    if len(summary)>600 or reader.safe(summary)!=summary:
        raise ValueError("请提供不超过 600 字的脱敏增量背景")
    with core.connection(task) as (db,d):
        version = core.generation(db)
        sid = core.get(db,"session_id")
        role = core.get(db,"agent")
        integrity.guard(db,d)
        row = current(db,token)
        packet = json.loads(row["packet"])
        digest = integrity.sha(row["packet"])
        if core.get(db,"packet_hash_"+token)!=digest:
            raise ValueError("本轮冻结材料已改变")
        if packet.get("version") != 3 or packet.get("session_id") != sid:
            raise ValueError("请先绑定专用会话，取消旧批并重新准备")
        if packet["generation"] != version:
            raise ValueError("来源或任务状态已改变，需核对后重新准备")
        if any(s["issue"] for s in sources(db) if s["active"]):
            raise ValueError("当前覆盖不完整，先发异常说明，保留检查点")
        if read_style(d)!=packet["style"]:
            raise ValueError("冻结后模板发生变化，请重新准备")
        _tail(db,packet,row)
        if core.get(db,"sealed_"+token):
            raise ValueError("本批已封稿，不得换轮或改写")
        _review_complete(db,token)
        integrity.check_reviews(db,token,packet["coverage"])
        anchor=json.loads(core.get(db,"anchor_"+token,"null"))
        draft = _draft(d,token)
        _check_text(packet,draft)
        # Optional phone mode limits only the author's text. Never clip the
        # draft or suppress an automatic quote to make a length budget.
        research=bool(research or core.get(db,"onboard"))
        if research:
            if "briefing" not in packet:
                raise ValueError("旧版未封稿批次请在下一独立轮次重新准备")
            briefing.validate(packet,draft)
        elif mobile:
            quiet=not (packet["new_evidence_time"]["new_records"] or packet["attention"].get("new_count"))
            limit=86 if quiet else 160
            if len(draft)>limit:
                raise ValueError(f"手机短稿共 {len(draft)} 字，正文请控制在 {limit} 字以内，尚未封稿。"
                                 "保留本批判断、关键证据、限制和建议。原话按需自动附上，无需重复。")
    core.unique_session(task,sid)
    # Never post a reassuring report based solely on a stale frozen scan.
    # First verify the native turn to avoid reading on an invalid callback.
    opening=minimax.capture(sid,core.ROOT,role,anchor=anchor)
    # pull() fixes each source's end offset on its first chunk. Finish
    # that finite prefix even if more than four chunks arrived while writing.
    if not core.scan(task,0).get("complete"):
        raise ValueError("封稿前复查发现来源或目标缺口，保留基准。先检查状态与待核事项")
    proof = minimax.capture(sid,core.ROOT,role,anchor=opening)
    with core.connection(task,True) as (db,d):
        core.verify(db,version)
        in_progress=current(db,token)
        if (read_style(d)!=packet["style"]
                or db.execute("SELECT 1 FROM sources WHERE active=1 AND problem!=''").fetchone()):
            raise ValueError("封稿期间出现新情况。查阅新增风险，重新准备本批，不移动旧基准")
        if (core.get(db,"session_id")!=sid or core.get(db,"sealed_"+token)
                or _draft(d,token)!=draft):
            raise ValueError("封稿期间批次已改变")
        if db.execute("SELECT 1 FROM meta WHERE k LIKE 'sealed_%' AND json_extract(v,'$.turn')=?",
                      (proof["turn"],)).fetchone():
            raise ValueError("同一轮不能封两批正式汇报")
        _review_complete(db,token)
        if integrity.sha(in_progress["packet"])!=digest:
            raise ValueError("封稿阶段冻结材料已改变")
        integrity.guard(db,d)
        integrity.check_reviews(db,token,packet["coverage"])
        core.enforce_binding(db)
        tail=_tail(db,packet,in_progress)
        cutoff=_cutoff_note(tail)
        if research:
            expected=briefing.render(packet,draft,cutoff)
        else:
            notice=attention.footer(db,packet,draft)
            # This footer is generated locally and included in the strict comparison.
            expected=draft
            if packet["coverage"].get("historic_sample"):
                expected += "\n\n本次接手对部分历史只展示节选，重要结论应按原文复核。"
            if packet["coverage"].get("redacted"):
                expected += "\n\n有敏感内容未保留，相关结论暂不能判定。"
            if notice:
                if packet["attention"]["new_count"]>4:
                    expected=f"本轮有 {packet['attention']['new_count']} 条新记录需核对，以下内容可能影响判断。\n"+notice+"\n\n"+expected
                else:
                    expected += "\n\n" + notice
            correction=(packet.get("last_incident") or {}).get("correction")
            if correction:
                expected=correction+"\n\n"+expected
            if cutoff:
                expected=cutoff+"\n\n"+expected
        if reader.safe(expected)!=expected:
            raise ValueError("正文或待核提示含敏感信息，请核实")
        seal_data=dict(**proof,summary=summary,draft=draft,expected=expected,packet_sha256=digest)
        if tail:
            seal_data["deferred"]=tail
            core.log_action(db,"deferred_at_seal",token=token,**tail)
        core.put(db,"sealed_"+token,core.dump(seal_data))
        return dict(token=token,turn=proof["turn"],final_text=expected,
                    next="仅在本轮最终回复把 final_text 一字不差地作为全部内容发出：不换同义词、不润色句子、不加前言或结尾附注。改动任何字下一轮都不会确认。")


def reconcile(task, token=None, *, checking=None, closeout=False):
    """Consume exactly one new final answer in the previously sealed turn."""
    with core.connection(task) as (db,d):
        version=core.generation(db)
        row=current(db,token)
        token=row["token"]
        sid=core.get(db,"session_id")
        role=core.get(db,"agent")
        if json.loads(row["packet"]).get("generation") != version:
            raise ValueError("已停用或更换来源，冻结批次需要人工复核")
        raw=core.get(db,"sealed_"+token)
        if not raw:
            raise ValueError("尚未封稿。声明已发或提供本地文本都不能确认")
        seal_info=json.loads(raw)
    core.unique_session(task,sid)
    body,proof=minimax.final(sid,core.ROOT,integrity.proof_fields(seal_info),role)
    if checking:
        # A receipt and the identity of the call which collected it are
        # independent pieces of evidence. A command-line option alone never
        # proves that either turn was launched by a scheduler.
        live=minimax.capture(sid,core.ROOT,role,anchor=checking)
        if live["turn"]==proof["turn"] or live["request_ms"]<proof["timestamp_ms"]:
            raise ValueError("当前核对轮次早于上次最终消息或仍在同一轮")
    with core.connection(task,True) as (db,d):
        core.verify(db,version)
        row=current(db,token)
        if core.get(db,"session_id")!=sid or core.get(db,"sealed_"+token)!=raw:
            raise ValueError("任务或封稿信息已变化")
        integrity.guard(db,d)
        if integrity.sha(row["packet"])!=seal_info.get("packet_sha256"):
            raise ValueError("封稿材料已改变，不能确认")
        frozen=json.loads(row["packet"])
        if (row["hi"]!=frozen["through"] or row["lo"]!=frozen["after"] or
                row["hi"]-row["lo"]!=sum(frozen["counts"].values())):
            raise ValueError("封稿后汇报区间变化，保留原基准")
        integrity.check_reviews(db,token,frozen["coverage"])
        if _draft(d,token) != seal_info["draft"]:
            raise ValueError("封稿后本地原稿发生改动")
        if body != seal_info["expected"]:
            raise ValueError("平台最终正文与封稿不一致。未确认本批，基准未推进。")
        db.execute("""CREATE TABLE IF NOT EXISTS delivered(
            token TEXT PRIMARY KEY,session TEXT,turn TEXT,message TEXT,
            UNIQUE(session,turn),UNIQUE(session,message))""")
        if db.execute("SELECT 1 FROM delivered WHERE session=? AND (message=? OR turn=?)",
                      (sid,proof["message"],proof["turn"])).fetchone():
            raise ValueError("回执消息或轮次已用于其他批次")
        db.execute("INSERT INTO delivered VALUES(?,?,?,?)",(token,sid,proof["turn"],proof["message"]))
        target=_file(d,"reports",token)
        _write_archive(target,body)
        at=core.now()
        db.execute("UPDATE reports SET published=?,summary=?,body=? WHERE token=?",
                   (at,seal_info["summary"],body,token))
        core.put(db,"published",at)
        core.put(db,"baseline",row["hi"])
        core.put(db,"previous",reader.clip(body,600))
        core.put(db,"receipt_"+token,core.dump(dict(proof,token=token,through=row["hi"])))
        core.log_action(db,"receipt_verified",token=token,turn=proof["turn"],
                        checking_turn=checking["turn"] if checking else None,
                        checking_request=checking["request_id"] if checking else None,
                        checking_ms=checking["request_ms"] if checking else None,
                        method=("closeout" if closeout else "cycle") if checking else "explicit")
        return dict(through=row["hi"],file=str(target),published=at,proof=proof)


def closeout(task):
    """Only reconcile an existing seal. Never start the next observation.
    The trace command checks the platform origin separately, after this turn."""
    with core.connection(task) as (db,_):
        core.generation(db)
        core.enforce_binding(db)
        row=current(db)
        token=row["token"]
        if not core.get(db,"sealed_"+token):
            raise ValueError("尚未封稿，不能收尾")
        opening=minimax.capture(core.get(db,"session_id"),core.ROOT,core.get(db,"agent"))
    from datetime import datetime, timezone, timedelta
    result=reconcile(task,token,checking=opening,closeout=True)
    # The legacy database's "published" stamp records reconciliation.
    # The visible answer was written in the preceding native turn.
    result["verified_at"]=result.pop("published")
    ms=result["proof"]["timestamp_ms"]
    tz=timezone(timedelta(hours=8))
    stamp=datetime.fromtimestamp(ms//1000,tz)+timedelta(milliseconds=ms%1000)
    result["published"]=result["native_message_at"]=stamp.isoformat(timespec="milliseconds")
    result["time_note"]="上一轮本机消息时间见 native_message_at。本次核对时间见 verified_at。手机送达未知。"
    return result


def _retire_unsealed(task,token,now):
    """Recover a preparation interrupted before sealing, only after a
    genuinely later native request. Cannot retire a sealed publication."""
    if not now:
        return False
    with core.connection(task,True) as (db,_):
        current(db,token)
        old=json.loads(core.get(db,"anchor_"+token,"null"))
        if (not old or core.get(db,"sealed_"+token) or old["session_id"]!=now["session_id"]
                or old["identity"]!=now["identity"] or old["turn"]==now["turn"]
                or now["request_offset"]<=old["request_offset"] or now["request_ms"]<old["request_ms"]):
            return False
        db.execute("UPDATE reports SET cancelled=1 WHERE token=?",(token,))
        db.execute("DELETE FROM review_pages WHERE token=?",(token,))
        core.log_action(db,"retired_unsealed",token=token,baseline=int(core.get(db,"baseline")))
        return True


def _retire_mismatched(task,token,now):
    """Archive a periodic batch whose sealed turn finished with different text,
    only when a strictly later independent native turn is active.
    Baseline never moves and unverified text is never confirmed. First reports
    and changed-generation or still-active turns keep the hold for review."""
    if not now:
        return False
    with core.connection(task) as (db,d):
        row=current(db,token)
        if not core.get(db,"published"):
            return False
        version=core.generation(db)
        packet=json.loads(row["packet"])
        if packet.get("generation")!=version or row["lo"]!=int(core.get(db,"baseline")):
            return False
        raw=core.get(db,"sealed_"+token)
        if not raw:
            return False
        seal_info=json.loads(raw)
        sid=core.get(db,"session_id")
        role=core.get(db,"agent")
    body,proof=minimax.final(sid,core.ROOT,integrity.proof_fields(seal_info),role)
    if body==seal_info["expected"]:
        return False
    if (now["session_id"]!=seal_info["session_id"] or now["turn"]==seal_info["turn"]
            or (seal_info.get("identity") and now.get("identity")!=seal_info["identity"])
            or now["request_id"] in (proof["message"],seal_info["request_id"])
            or now["request_offset"]<=seal_info["request_offset"]
            or now["request_ms"]<proof["timestamp_ms"]):
        return False
    with core.connection(task,True) as (db,d):
        core.verify(db,version)
        core.enforce_binding(db)
        integrity.guard(db,d)
        row=current(db,token)
        if (core.get(db,"sealed_"+token)!=raw or row["lo"]!=int(core.get(db,"baseline"))
                or db.execute("SELECT 1 FROM delivered WHERE session=? AND (turn=? OR message=?)",
                              (sid,seal_info["turn"],proof["message"])).fetchone()):
            return False
        db.execute("UPDATE reports SET cancelled=1 WHERE token=?",(token,))
        db.execute("DELETE FROM review_pages WHERE token=?",(token,))
        core.put(db,"rejected_"+token,core.dump(dict(body=body,proof=proof,seal_expected=seal_info["expected"],
                                                   retired_in_turn=now["turn"])))
        core.log_action(db,"retired_mismatched",token=token,actual=proof["sha256"],
                        expected=integrity.sha(seal_info["expected"]),checking_turn=now["turn"],
                        baseline=int(core.get(db,"baseline")))
        return True


def _recheck_last(task,opening):
    """A previous invocation could have committed the receipt and then died
    before sealing its own report. Independently reread that receipt once on
    each subsequent gap callback. Never replay a delivery or move a cursor."""
    with core.connection(task) as (db,d):
        version=core.generation(db)
        core.enforce_binding(db)
        integrity.guard(db,d)
        row=db.execute("""SELECT token,body,hi FROM reports WHERE published IS NOT NULL
                          ORDER BY rowid DESC LIMIT 1""").fetchone()
        if not row:
            return
        token=row["token"]
        evidence=db.execute("""SELECT detail FROM audit WHERE action='receipt_verified'
                               ORDER BY rowid DESC LIMIT 1""").fetchone()
        if not evidence:
            return
        prior=json.loads(evidence["detail"])
        if (prior.get("token")!=token or prior.get("method")!="cycle"
                or prior.get("checking_turn")==opening["turn"]):
            return
        role=core.get(db,"agent")
        sid=core.get(db,"session_id")
        receipt=json.loads(core.get(db,"receipt_"+token))
    body,proof=minimax.final(sid,core.ROOT,integrity.proof_fields(receipt),role)
    if body!=row["body"] or dict(proof,token=token,through=row["hi"])!=receipt:
        raise ValueError("上次已确认的原生消息未能复验，保留现有基准，暂停新汇报")
    live=minimax.capture(sid,core.ROOT,role,anchor=opening)
    if live["request_ms"]<receipt["timestamp_ms"]:
        raise ValueError("复验请求时间早于原生记录，先核对")
    with core.connection(task,True) as (db,d):
        core.verify(db,version)
        integrity.guard(db,d)
        latest=db.execute("SELECT token FROM reports WHERE published IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        if not latest or latest["token"]!=token or json.loads(core.get(db,"receipt_"+token))!=receipt:
            raise ValueError("复验过程中已出现新回执")
        core.log_action(db,"receipt_rechecked",token=token,turn=proof["turn"],prior=prior["checking_turn"],
                        checking_turn=live["turn"],checking_request=live["request_id"],
                        checking_ms=live["request_ms"])
    return dict(through=row["hi"],fresh_native_read=True,advanced=False)


def cycle(task,full=False,scheduled=False):
    """One invocation only. No timer, external send or platform mutation."""
    from reports import status,brief,alerts,sources
    state=status(task)
    if not state["enabled"]:
        return dict(stopped=True)
    if scheduled:
        from workflow import eligible,reserve
        timing=eligible(task)
        if not timing["eligible"]:
            return dict(skipped=True,timing=timing)
    sid=state["session_id"]
    core.unique_session(task,sid)
    scheduled_task=None
    if scheduled:
        with core.connection(task) as (db,_):
            if core.get(db,"onboard"):
                scheduled_task=task
    opening=minimax.capture(sid,core.ROOT,state["agent"],optional=True,scheduled_task=scheduled_task)
    if scheduled and not opening:
        return dict(complete=False,hold="缺少活跃的专用会话请求，未进行定时检查")
    if scheduled:
        timing=reserve(task,opening)
        if not timing["eligible"]:
            return dict(skipped=True,timing=timing)
    confirmed=hold=None
    retired=False
    retired_mismatch=False
    if state["pending"]:
        try:
            if not state["sealed"]:
                retired=_retire_unsealed(task,state["pending"],opening)
            if not retired:
                confirmed=reconcile(task,state["pending"],checking=opening if scheduled else None)
        except (OSError,sqlite3.Error,ValueError) as exc:
            if not retired and state["sealed"]:
                try:
                    retired_mismatch=_retire_mismatched(task,state["pending"],opening)
                except (OSError,sqlite3.Error,ValueError):
                    retired_mismatch=False
            if not retired and not retired_mismatch:
                hold=reader.safe(str(exc))
    rechecked=None
    if scheduled and not hold and not confirmed:
        try:
            rechecked=_recheck_last(task,opening)
        except (KeyError,OSError,sqlite3.Error,ValueError,TypeError) as exc:
            hold=reader.safe(str(exc)) or "上一批未能再次核对"
    scan=core.scan(task,0 if full or scheduled else 4)
    if scan.get("stopped"):
        return dict(stopped=True)
    if hold or not scan.get("complete"):
        record_gap=bool(opening and not hold and not scan.get("complete") and not scan.get("interrupted"))
        with core.connection(task,record_gap,record_gap) as (db,_):
            if core.get(db,"enabled")!="1":
                return dict(stopped=True)
            base=int(core.get(db,"baseline"))
            urgent=attention.overview(db,base)
            signal=scope_check.incident(db,base,sources(db)) if not scan.get("complete") and attention.ready(db) else None
            if record_gap:
                scope_check.note_incident(db,opening,signal)
        return dict(complete=False,confirmed=confirmed,rechecked=rechecked,hold=hold,scan=scan,incident=signal,
                    urgent=urgent,next="单独说明待核实事项与覆盖缺口，不重发旧稿，不报平安")
    packet=brief(task,freeze=True,anchor=opening)
    if packet.get("existing_pending"):
        return dict(complete=False,hold="已有待发批次，请勿并发重发",urgent=alerts(task))
    result=dict(complete=True,confirmed=confirmed,rechecked=rechecked,retired_unsealed=retired,
                retired_mismatched=retired_mismatch,urgent_count=packet["attention"]["new_count"],packet=packet)
    if retired or retired_mismatch:
        result["recovery_note"]=("旧未确认批次已由程序合规收回存档，当前是一个完整的新批次（complete=true）。"
                                 "这不是覆盖缺口，请按 packet.briefing 正常撰写、补读并执行 seal，然后逐字发出封稿全文。")
    return result
