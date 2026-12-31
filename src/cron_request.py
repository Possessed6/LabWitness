"""Narrow exception for proven native scheduled requests in local MiniMax v2.

The JSONL user role alone is not provenance. Correlate the immutable run input,
turn ingress and the UI's one cron message, then validate the transcript.
Never treat an extra chat request as a runtime notice or an approval.
"""
from collections import Counter
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import re
import sqlite3

GUARD = "c7216c0edae917678eb1ec5c52959f0853538046421d36250ed63aa8045b64d4"
PERSONA = "09323e17dc8055775d775e2629f5f53bb7ad51aa3cad08b53760c5ecf07d387f"
# Complete, non-interactive updates: catalog extended or catalog reset.
TOOL_UPDATES = frozenset({
    "66c0316caa1ad1d75868c46d041984b236bc51bd678aacf8859f80e7a029e6a6",
    "447060b30616aa40a85775d0cf7800d957e7d0bda6ab2a01e2a7b4d847ffe004",
})
ERROR = "当前轮次或请求标识不唯一，或无法独立核实定时指令和系统提醒。保留原批次。"
MARKER = "[System CronTask]\n"


class UnverifiedContext(ValueError):
    """An unfamiliar wrapper is not evidence of duplicate user requests."""


def require(ok):
    if not ok:
        raise ValueError(ERROR)


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj)==len(pairs))
    return obj


def parse(raw):
    return json.loads(raw,object_pairs_hook=unique_object)


def platform(db,sid,turn,role,workspace,task,finished):
    # No time-proximity matching. The NUL-delimited ID links the two stores.
    rows=db.execute("""SELECT r.run_id,r.cron_id,r.scheduler_trigger_id,r.created_at_ms,
        r.delivered_at_ms,r.scheduled_for_ms,r.delivery_input_json,i.accepted_at_ms,
        i.completed_at_ms,i.status,i.input_metadata_json
        FROM local_runtime_turn_ingress i JOIN local_runtime_v2_cron_runs r
          ON i.client_request_id='steer:cron:'||r.cron_id||char(0)||r.run_id
          AND i.session_id=r.session_id
        WHERE i.turn_id=? AND i.session_id=? AND i.source='turn'
          AND r.trigger_source='scheduled' AND r.manual_request_id IS NULL
          AND r.status='delivered' AND r.failed_at_ms IS NULL LIMIT 2""",(turn,sid)).fetchall()
    require(len(rows)==1 and role=="research-monitor-v3")
    run=rows[0]
    require(run["cron_id"] and run["run_id"] and run["scheduler_trigger_id"])
    require(db.execute("""SELECT count(*) FROM local_runtime_v2_cron_runs
        WHERE run_id=? OR scheduler_trigger_id=? OR (cron_id=? AND scheduled_for_ms=?)""",
        (run["run_id"],run["scheduler_trigger_id"],run["cron_id"],run["scheduled_for_ms"])).fetchone()[0]==1)
    require(db.execute("""SELECT count(*) FROM local_runtime_turn_ingress
        WHERE session_id=? AND (turn_id=? OR client_request_id=?)""",
        (sid,turn,"steer:cron:"+run["cron_id"]+"\0"+run["run_id"])).fetchone()[0]==1)
    require(run["status"]==("completed" if finished else "accepted"))
    require((type(run["completed_at_ms"]) is int) if finished else run["completed_at_ms"] is None)
    meta=parse(run["input_metadata_json"])
    require(meta["source"]=="cron" and meta["hasContent"] is True and meta["attachmentCount"]==0)
    data=parse(run["delivery_input_json"])
    prompt=data["prompt"]
    require(data["agentName"]==role and data["sessionTarget"]==dict(mode="sessionId",sessionId=sid)
            and Path(data["project"]).absolute()==workspace.resolve() and isinstance(prompt,str) and prompt)
    if not finished:
        defs=db.execute("""SELECT name,prompt FROM local_runtime_v2_cron_definitions
            WHERE cron_id=? AND target_session_id=? AND agent_name=? AND session_target_mode='sessionId'
              AND deleted_at_ms IS NULL LIMIT 2""",(run["cron_id"],sid,role)).fetchall()
        require(len(defs)==1 and defs[0]["name"]==data["cronName"] and defs[0]["prompt"]==prompt)
        if task:
            import onboard
            require(data["cronName"]=="科研监测-"+task and
                    prompt in (onboard.instruction(task,False),onboard._legacy_instruction(task,False)))
    messages=db.execute("""SELECT msg_id,created_at_ms,source,source_context_json,data_json
        FROM local_runtime_message_rows WHERE session_id=? AND turn_id=? AND role='user'
        LIMIT 2""",(sid,turn)).fetchall()
    require(len(messages)==1)
    msg=messages[0]
    context=dict(cronId=run["cron_id"],runId=run["run_id"])
    payload=parse(msg["data_json"])
    require(msg["source"]=="cron" and parse(msg["source_context_json"])==context
            and payload["source"]=="cron" and payload["sourceContext"]==context
            and payload["msg_id"]==msg["msg_id"] and payload["turnId"]==turn
            and payload["timestamp"]==msg["created_at_ms"] and payload["role"]=="user"
            and payload["msg_type"]==1 and payload["msg_content"]==prompt)
    require(0<run["created_at_ms"]<=run["accepted_at_ms"]<=msg["created_at_ms"]<=run["delivered_at_ms"])
    return run,msg,prompt


def persona(text,home,role):
    path="Path: "+str(home/"agents"/role/"PERSONA.md")
    return (text.count(path)==1 and digest(text.replace(path,"Path: {path}"))==PERSONA)


def envelope(text,prompt,stamp,home,role):
    # The platform may prepend an agent context to the *same* text part.
    # Never strip arbitrary markup or accept a substring of the prompt.
    suffix=MARKER+prompt
    require(text.endswith(suffix))
    prefix=text[:-len(suffix)]
    if not prefix:
        return False
    if prefix.startswith("<system-reminder>\n<tool-availability-update>"):
        first,sep,prefix=prefix.partition("</system-reminder>\n\n")
        if not sep or digest(first+"</system-reminder>") not in TOOL_UPDATES:
            raise UnverifiedContext("未识别定时请求附带的工具列表提示，无法核实完整指令。未确认本批。")
    start="<system-reminder>\n<agent-context>\n  date: "
    end="\n</system-reminder>\n\n"
    require(prefix.startswith(start) and prefix.endswith(end))
    date,sep,extra=prefix[len(start):-len(end)].partition("\n</agent-context>")
    require(sep)
    # A delayed client may prepare the header a little before the log append.
    instant=datetime.fromtimestamp(stamp/1000,timezone(timedelta(hours=8)))
    def clock(at):
        day="Mon Tue Wed Thu Fri Sat Sun".split()[at.weekday()]
        month="Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[at.month-1]
        return f"{day} {month} {at:%d %Y %H:%M} GMT+0800 (中国标准时间)"
    require(any(date==clock(instant-timedelta(minutes=i)) for i in range(6)))
    if not extra:
        return False
    require(extra.startswith("\n\n") and persona(extra[2:],home,role))
    return True


def read_user(f,row):
    f.seek(row["offset"])
    line=f.readline(256*1024)
    require(line.endswith(b"\n"))
    raw=parse(line)
    b=raw["message"]
    require(set(raw)=={"turn_id","message_id","message"} and raw["turn_id"]==row["turn"]
            and raw["message_id"]==row["message"] and b["role"]=="user"
            and type(b["timestamp"]) is int and b["timestamp"]==row["timestamp_ms"])
    return b,hashlib.sha256(line).hexdigest()


def verify(db,path,home,workspace,sid,role,rows,turn,now,task=None,prior=None,answer=None):
    """Return the platform-selected JSONL row and append-only evidence."""
    try:
        db.execute("BEGIN")
        try:
            run,msg,prompt=platform(db,sid,turn,role,workspace,task,answer is not None)
        except (KeyError,IndexError,TypeError,ValueError,sqlite3.Error,AttributeError,OSError) as exc:
            if len([r for r in rows if r["turn"]==turn and r["role"]=="user"])>1:
                raise
            raise UnverifiedContext("定时运行、会话入口、显示消息或指令未能交叉核实。未确认本批。") from exc
        group=[r for r in rows if r["turn"]==turn]
        users=[r for r in group if r["role"]=="user"]
        ids=Counter(r["message"] for r in rows)
        require(1<=len(users)<=3 and all(ids[r["message"]]==1 for r in group))
        require(group==users+([answer] if answer else []))
        # No intervening request in a different turn, even if a later
        # injected notice happens to refer to the original turn.
        pos=rows.index(group[0])
        require(rows[pos:pos+len(group)]==group)
        bound=[u for u in users if u["message"]==msg["msg_id"]]
        require(len(bound)==1)
        user=bound[0]
        require(user==users[0] and user["message"].startswith("msg-user-v1-"))
        last=msg["created_at_ms"]
        end=answer["timestamp_ms"] if answer else now+2000
        if answer:
            require(end<=run["completed_at_ms"] and prior is not None)
        notices=[]
        with path.open("rb") as f:
            b,checksum=read_user(f,user)
            require(set(b)=={"role","content","timestamp","canonicalTextRange"})
            parts=b["content"]
            require(type(parts) is list and len(parts)==1 and set(parts[0])=={"type","text"}
                    and parts[0]["type"]=="text" and isinstance(parts[0]["text"],str))
            text=parts[0]["text"]
            n=len(text.encode("utf-16-le"))//2
            require(b["canonicalTextRange"]==dict(startOffset=n,endOffset=n))
            try:
                seen_identity=envelope(text,prompt,b["timestamp"],home,role)
            except UnverifiedContext:
                raise
            except ValueError as exc:
                raise UnverifiedContext("定时指令正文或附带的身份、时间信息未能核实。未确认本批。") from exc
            require(last<=b["timestamp"]<=end)
            last=b["timestamp"]
            seen_guard=False
            for extra in users[1:]:
                note,stamp=read_user(f,extra)
                require(set(note)=={"role","timestamp","content"} and type(note["content"]) is str
                        and last<=note["timestamp"]<=end
                        and extra["message"].startswith("msg-") and not extra["message"].startswith("msg-user-"))
                last=note["timestamp"]
                if digest(note["content"])==GUARD:
                    require(not seen_guard)
                    seen_guard=True
                else:
                    require(not seen_guard and not seen_identity and persona(note["content"],home,role))
                    seen_identity=True
                notices.append([extra["offset"],stamp])
        evidence=dict(task=task,run=run["run_id"],job=run["cron_id"],request=checksum,
                      input=digest(run["delivery_input_json"]),notices=notices)
        if prior is not None:
            count=len(prior["notices"])
            require(dict(evidence,notices=notices[:count])==prior)
            if answer:
                require(all(r["timestamp_ms"]>=now for r in users[1+count:]))
        return user,evidence
    except UnverifiedContext:
        raise
    except (KeyError,IndexError,TypeError,OverflowError,ValueError,sqlite3.Error,AttributeError,OSError) as exc:
        raise ValueError(ERROR) from exc
