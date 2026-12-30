"""Read-only correlation of scheduled runs, local turns and verified reports.

Observed MiniMax v2 key format, not a published service guarantee. Do not match
by time proximity, message content, CLI flags, names or schedule run_count.
This module cannot create a job, send anything, or acknowledge a report.
"""
from collections import Counter, defaultdict
from contextlib import closing
import json
import sqlite3

import core
import integrity
import minimax


def platform_rows(db,sid):
    # Explicit columns: do not fetch prompts, job inputs, tools, other
    # sessions or scheduler messages. Concatenation preserves the NUL.
    rows=db.execute("""SELECT r.run_id,r.cron_id,r.trigger_source,r.scheduler_trigger_id,
        r.manual_request_id,r.scheduled_for_ms,r.status AS outcome,r.failed_at_ms,
        r.created_at_ms,r.delivered_at_ms,r.session_id,d.agent_name,d.session_target_mode,
        i.turn_id,i.accepted_at_ms,i.completed_at_ms,i.source,i.status
        FROM local_runtime_v2_cron_definitions d JOIN local_runtime_v2_cron_runs r USING(cron_id)
        LEFT JOIN local_runtime_turn_ingress i ON i.session_id=d.target_session_id
             AND i.client_request_id='steer:cron:'||r.cron_id||char(0)||r.run_id
        WHERE d.target_session_id=? AND d.deleted_at_ms IS NULL
        ORDER BY r.created_at_ms,r.run_id LIMIT 10001""",(sid,)).fetchall()
    if len(rows)>10000:
        raise ValueError("定时历史过长，不能用部分记录确认全程")
    return [dict(r) for r in rows]


def _eligible(r,sid,role):
    if (r["trigger_source"]!="scheduled" or r["manual_request_id"] is not None
            or not r["scheduler_trigger_id"] or not r["turn_id"] or not r["run_id"]
            or not r["cron_id"] or r["session_id"]!=sid or r["session_target_mode"]!="sessionId"
            or r["agent_name"]!=role or r["source"]!="turn" or r["status"]!="completed"
            or r["outcome"]!="delivered" or r["failed_at_ms"] is not None):
        return False
    keys=("scheduled_for_ms","created_at_ms","accepted_at_ms","delivered_at_ms","completed_at_ms")
    return (all(type(r[k]) is int and r[k]>0 for k in keys)
            and r["created_at_ms"]<=r["accepted_at_ms"]<=r["delivered_at_ms"]
            and r["completed_at_ms"]>=r["accepted_at_ms"])


def _unique(rows):
    keys=("run_id","turn_id","scheduler_trigger_id")
    counts={k:Counter(r[k] for r in rows) for k in keys}
    times=Counter((r["cron_id"],r["scheduled_for_ms"]) for r in rows)
    return [r for r in rows if all(counts[k][r[k]]==1 for k in keys)
            and times[(r["cron_id"],r["scheduled_for_ms"])]==1]


def _events(db):
    calls=defaultdict(list)
    reviews=defaultdict(list)
    rereads=defaultdict(list)
    for category,detail in db.execute("""SELECT action,detail FROM audit
                                       WHERE action IN ('scheduled_observation','receipt_verified','receipt_rechecked')"""):
        d=json.loads(detail)
        if category=="scheduled_observation":
            calls[d["turn"]].append(d)
        elif category=="receipt_rechecked":
            rereads[d["token"]].append(d)
        else:
            reviews[d["token"]].append(d)
    reports=[]
    for (key,) in db.execute("SELECT token FROM reports WHERE published IS NOT NULL ORDER BY rowid"):
        reports.append(json.loads(core.get(db,"receipt_"+key)))
    return calls,reviews,rereads,reports


def _match(rows, sid, role, calls, reviews, rereads, reports):
    # Keep failed, unmatched and manual runs in the denominator. A repeated
    # identifier or ambiguous scheduled slot invalidates both candidate rows.
    unique=_unique(rows)
    valid={r["turn_id"]:r for r in unique if _eligible(r,sid,role)}
    stopped={r["turn_id"]:r for r in unique if r["status"]=="interrupted"
             and _eligible(dict(r,status="completed"),sid,role)}
    recovered=0
    def invoked(turn,mid,ms):
        r=valid.get(turn)
        return (bool(r) and type(ms) is int and isinstance(mid,str) and bool(mid)
                and r["created_at_ms"]<=ms<=r["completed_at_ms"])
    def scheduled(turn,mid,ms):
        matches=calls.get(turn,[])
        return (invoked(turn,mid,ms) and len(matches)==1 and matches[0].get("request_id")==mid
                and matches[0].get("request_ms")==ms)
    links=[]
    for proof in reports:
        turn=proof["turn"]
        origin=scheduled(turn,proof["request_id"],proof["request_ms"])
        origin=origin and proof["timestamp_ms"]<=valid[turn]["completed_at_ms"]
        further=reviews.get(proof["token"],[])
        via=further[0] if len(further)==1 else {}
        after=via.get("checking_turn")
        via_request=via.get("checking_request")
        via_ms=via.get("checking_ms")
        how=via.get("method")
        later=(origin and via.get("turn")==turn and after!=turn and
               invoked(after,via_request,via_ms) and proof["timestamp_ms"]<=via_ms
               and valid[turn]["scheduled_for_ms"]<valid[after]["scheduled_for_ms"])
        if later and how=="cycle":
            later=scheduled(after,via_request,via_ms) and valid[turn]["cron_id"]==valid[after]["cron_id"]
        elif later and how=="closeout":
            later=not calls.get(after)
        else:
            later=False
        if (not later and origin and via.get("turn")==turn and how=="cycle"
                and after in stopped and stopped[after]["cron_id"]==valid[turn]["cron_id"]
                and len(calls.get(after,[]))==1 and calls[after][0].get("request_id")==via_request
                and calls[after][0].get("request_ms")==via_ms and type(via_ms) is int
                and stopped[after]["created_at_ms"]<=via_ms<=stopped[after]["completed_at_ms"]
                and via_ms>=proof["timestamp_ms"]):
            # Never replace or upgrade the interrupted run. Only count the
            # independent successful read, on a later exact platform call.
            for extra in rereads.get(proof["token"],[]):
                next_turn=extra.get("checking_turn")
                if (extra.get("turn")==turn and extra.get("prior")==after
                    and scheduled(next_turn,extra.get("checking_request"),extra.get("checking_ms"))
                    and valid[next_turn]["cron_id"]==valid[turn]["cron_id"]
                    and valid[turn]["scheduled_for_ms"]<stopped[after]["scheduled_for_ms"]
                    <valid[next_turn]["scheduled_for_ms"]
                    and via_ms<extra["checking_ms"]):
                    recovered+=1
                    break
        links.append((turn,origin,after if later else None,how))
    number=longest=0
    previous=None
    for turn,origin,after,how in links:
        if not origin or not after:
            number=0
        else:
            number=number+1 if previous==turn else 1
            longest=max(longest,number)
        previous=after
    linked={a for a,b,c,d in links if b}
    closeouts={c for a,b,c,d in links if c and d=="closeout"}
    observed={k for k,v in calls.items() if len(v)==1 and
              scheduled(k,v[0].get("request_id"),v[0].get("request_ms"))}
    return dict(platform_runs=len({r["run_id"] for r in rows}),
                manual_runs=len({r["run_id"] for r in rows if r["trigger_source"]=="manual"}),
                scheduled_runs=len({r["run_id"] for r in rows if r["trigger_source"]=="scheduled"}),
                exact_scheduled_turns=len(valid),observations=sum(map(len,calls.values())),
                matched_observations=len(observed),
                unmatched_observations=sum(map(len,calls.values()))-len(observed),
                scheduled_reports=len(linked),other_reports=len(reports)-len(linked),
                verified_by_scheduled_cycle=sum(1 for a,b,c,d in links if c and d=="cycle"),
                verified_by_scheduled_closeout=len(closeouts),
                verified_after_interruption=recovered,
                manual_or_unmatched_receipts=sum(1 for a,b,c,d in links if not c)-recovered,
                longest_confirmed_chain=longest,
                scheduled_observations_without_confirmed_report=len(observed-linked),
                other_scheduled_turns=len(set(valid)-observed-closeouts))


def trace(task):
    """Independent evidence, not an authorization or a release decision."""
    with core.connection(task) as (db,_):
        version=core.generation(db)
        core.enforce_binding(db)
        sid=core.get(db,"session_id")
        role=core.get(db,"agent")
        core.unique_session(task,sid)
        calls,reviews,rereads,reports=_events(db)
    audit=integrity.audit(task,native=True)
    if not audit["consistent"] or audit["native_finals_checked"]!=len(reports):
        raise ValueError("请先核对本地归档与原生最终消息，不能凭运行次数推断自动确认")
    try:
        with closing(minimax._db()) as platform:
            rows=platform_rows(platform,sid)
    except sqlite3.Error as error:
        raise ValueError("当前客户端缺少可核实的运行来源字段。保留已核验正文，不推定为定时触发") from error
    with core.connection(task) as (db,_):
        core.verify(db,version)
        if (sid!=core.get(db,"session_id") or role!=core.get(db,"agent")
                or (calls,reviews,rereads,reports)!=_events(db)):
            raise ValueError("核对期间本机记录已改变，请重试")
    data=_match(rows,sid,role,calls,reviews,rereads,reports)
    return dict(task=task,agent=role,verified_reports=audit["verified"],pending=audit["pending"],
                baseline=audit["baseline"],latest=audit["latest"],unresolved=audit["unresolved"],
                **data,production_qualified=False,
                scope="只读关联已绑定会话中未删除的定时定义与本机回执。连续数指已核对的相邻简报，不保证时段无漏触发。未匹配可能是手动、在途或证据不足。不能证明真机收到、读懂、系统权限或生产资格。")
