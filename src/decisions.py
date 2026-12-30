"""Narrow, auditable disposition of a scientific issue.

A monitored transcript is never a channel for granting monitoring rights.
A scoped reply only records what the owner wants *reported*. It cannot
alter task configuration, approve operations on the source, or rewrite a
research criterion. Keep unresolved questions open by default.
"""
import json
import re
import secrets
import time
import core
import attention
import minimax
import reader


OUTCOMES={"keep":"沿用原要求","reject":"拒绝所提变更","note":"知悉，保留待核结论",
          "accept":"仅在所列范围接受变更"}


def _issue(db,eid):
    item=db.execute("""SELECT e.*,s.code,s.flags FROM events e JOIN signals s ON s.eid=e.id
        JOIN attention a ON s.eid=a.eid WHERE e.id=? AND a.closed IS NULL""",(eid,)).fetchone()
    if not item:
        raise ValueError("事项不存在或已经处理")
    if item["code"] in ("gap","redaction","cut","attachment"):
        raise ValueError("证据不全，不能用表态掩盖采集或材料缺口")
    return item


def _context(db):
    core.enforce_binding(db)
    sid=core.get(db,"session_id")
    if not sid:
        raise ValueError("必须由绑定的专用会话记录处理意见")
    if not db.execute("SELECT 1 FROM sources WHERE active=1").fetchone() or db.execute(
            "SELECT 1 FROM sources WHERE active=1 AND (problem!='' OR checked IS NULL)").fetchone():
        raise ValueError("来源尚未核实，保留事项")
    marker=db.execute("""SELECT coalesce(max(e.id),0) FROM events e LEFT JOIN signals s ON e.id=s.eid
                   WHERE e.kind IN ('user','goal','goal_state','objective','binding','revision')
                      OR s.eid IS NOT NULL""").fetchone()[0]
    return dict(generation=core.generation(db),session=sid,role=core.get(db,"agent"),marker=marker)


def propose(task,eid,outcome,scope):
    """Produce a single-use challenge, with the human-readable subject
    visible in the reply. It does not change an issue or any permission."""
    scope=scope.strip()
    if (outcome not in OUTCOMES or not 4<=len(scope)<=100 or reader.safe(scope)!=scope or
            re.search(r"[\n\r\t<>「」\[\]\x60]|https?://",scope)):
        raise ValueError("请提供清楚、单行、无敏感字段的适用范围（4 至 100 字）")
    if not core.scan(task).get("complete"):
        raise ValueError("先补齐来源，再提出处理意见")
    with core.connection(task,True) as (db,_):
        ctx=_context(db)
        issue=_issue(db,eid)
        codes=set(json.loads(issue["flags"]))
        if outcome=="accept" and (not codes.intersection({"drop","change"}) or
                codes.intersection({"withdraw","deny","grant","claim","uncertain"}) or issue["kind"]!="assistant"):
            raise ValueError("不能将撤回、限制、纯表态或异常登记为批准变更")
        if outcome=="accept" and db.execute("""SELECT 1 FROM attention a JOIN signals s ON s.eid=a.eid
               WHERE a.closed IS NULL AND s.code IN ('withdraw','deny','uncertain','claim') LIMIT 1""").fetchone():
            raise ValueError("仍有未核实的限制或撤回，不能以其他决定覆盖")
        proof=minimax.capture(ctx["session"],core.ROOT,ctx["role"])
        name=(json.loads(core.src_cfg(db,issue["src"])[0]["cfg"])["title"]
              if issue["src"] is not None else "本机监测任务")
        quote=attention.safe_quote(issue["body"],82)
        tag=secrets.token_hex(6)
        # Literal content only. A forwarded excerpt or a substring can never match.
        text=f"确认 {task} 第{eid}项 {tag} {OUTCOMES[outcome]}，范围「{scope}」，针对「{quote}」"
        if reader.safe(text)!=text:
            raise ValueError("来源摘录需要脱敏，保留未结状态")
        payload=dict(ctx=ctx,challenge=proof,turn=proof["turn"],after_ms=proof["sealed_ms"],
                     outcome=outcome,scope=scope,quote=quote,src=issue["src"])
        db.execute("INSERT OR REPLACE INTO owner_cases(eid,request,payload) VALUES(?,?,?)",
                   (eid,text,core.dump(payload)))
        core.log_action(db,"proposed",eid=eid,outcome=outcome)
        return dict(item=eid,source=name,quoted_evidence=quote,scope=scope,
                    reply=text,closed=False,
                    note="仅当用户要求处理时将核对句完整单列一行，紧邻下一轮需原样回复。只能记录会话表态。接受变更或知悉仍待核验，不能据此放行。")


def confirm(task,eid):
    # Recheck all sources. A new condition, withdrawal, source gap or
    # changed mission invalidates the old prompt, even before a scheduled poll.
    if not core.scan(task).get("complete"):
        raise ValueError("本轮来源未完整核对，不能结案")
    with core.connection(task,True) as (db,_):
        ctx=_context(db)
        issue=_issue(db,eid)
        note=db.execute("SELECT * FROM owner_cases WHERE eid=? AND confirmed IS NULL",(eid,)).fetchone()
        if not note:
            raise ValueError("没有本事项的有效确认请求")
        data=json.loads(note["payload"])
        if ctx!=data["ctx"] or data["src"]!=issue["src"] or attention.safe_quote(issue["body"],82)!=data["quote"]:
            raise ValueError("来源、决定或任务目标已改变，需要对新情况重新核对")
        proof=minimax.scoped_reply(ctx["session"],core.ROOT,ctx["role"],data["challenge"],note["request"])
        if (proof["turn"]==data["turn"] or proof["request_ms"]<data["after_ms"]
                or time.time_ns()//1_000_000-data["after_ms"]>86400000):
            raise ValueError("不是发起核对之后的有效独立回复")
        at=core.now()
        # MiniMax local transcripts label both coordinators and humans
        # as users. No chat statement can approve a deviation or clear
        # restrictions. A conservative disposition can retire a change
        # proposal, but never the underlying negative or safety evidence.
        close=(data["outcome"] in ("keep","reject") and issue["kind"]=="assistant"
               and issue["code"] in ("change","drop")
               and not set(json.loads(issue["flags"])).intersection({"claim","risk","data"}))
        desc=("按原标准保留，" if close else "表态仍待独立核实，不能据此放行。")+OUTCOMES[data["outcome"]]+"，范围「"+data["scope"]+"」，涉及「"+data["quote"]+"」"
        db.execute("UPDATE owner_cases SET confirmed=?,evidence=? WHERE eid=?",(at,core.dump(proof),eid))
        if close:
            db.execute("UPDATE attention SET closed=?,resolution=? WHERE eid=? AND closed IS NULL",(at,desc,eid))
        db.execute("""INSERT INTO archive(stamp,category,topic,body,refs) VALUES(?,?,?,?,?)""",
                   (at,"事项处理","监测会话的限定处理意见，不能扩大范围",desc,core.dump([eid])))
        # Invalidate unsent drafts on an owner disposition. Leave receipts and
        # previously submitted statements intact. Include this change next time.
        core.event(db,issue["src"],"disposition",desc)
        core.log_action(db,"owner_disposition",eid=eid,outcome=data["outcome"])
        return dict(recorded=eid,resolved=eid if close else None,grants_permission=False,
                    outcome=data["outcome"],scope=data["scope"],
                    open_count=attention.snapshot(db)["open_count"],
                    note="仅记录本机会话表态，身份未独立核实。原始要求、科研结论和监测权限不变。")
