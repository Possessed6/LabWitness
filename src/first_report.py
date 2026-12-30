"""Repair only an unpublished, automatically indexed single-source intake.

The caller has already checked the native session. Never discard an unsupported
record or assume that the current parser can handle an unknown future format.
"""
from contextlib import contextmanager
import json
import sqlite3

import attention
import core
import integrity


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def eligible(db):
    row,cfg=core.src_cfg(db,1)
    require(not cfg.get("root") and not core.get(db,"history_1") and row["pos"] and
            core.get(db,"gap_1") and core.get(db,"baseline")=="0" and
            not core.get(db,"published") and not core.get(db,"first_repair") and
            db.execute("SELECT count(*) FROM sources").fetchone()[0]==1,
            "仅支持未交接、无工程目录的初次单会话索引")
    for table in ("reports","flagged","owner_cases","review_log","review_pages"):
        require(not db.execute("SELECT 1 FROM "+table).fetchone(),"已有批次或人工核对，保留原索引")
    require(not db.execute("""SELECT 1 FROM events WHERE off<0 AND kind NOT IN
            ('binding','goal_state','gap')""").fetchone() and
            db.execute("SELECT count(*) FROM events WHERE kind='binding'").fetchone()[0]==1 and
            not db.execute("SELECT 1 FROM attention WHERE closed IS NOT NULL").fetchone(),
            "含有独立历史或处理意见，不能自动重排证据号")
    return row,cfg


def replay(task, ticket, temp):
    with core.connection(task) as (db,_):
        core.verify(db,ticket["version"])
        row,cfg=eligible(db)
        binding=db.execute("SELECT * FROM events WHERE kind='binding' AND id=1").fetchone()
        require(binding and core.get(db,"session_id")==ticket["sid"],"原登记不符")
        temp.row_factory=sqlite3.Row
        temp.executescript(core.SCHEMA)
        attention.ensure(temp)
        temp.executemany("INSERT INTO meta VALUES(?,?)",db.execute("SELECT * FROM meta"))
        temp.execute("DELETE FROM meta WHERE k IN ('gap_1','mirror_1','turn_hint_1','scan_audit_1')")
        temp.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?)",binding)
        temp.execute("INSERT INTO sources(id,cfg,active) VALUES(1,?,1)",(row["cfg"],))
        temp.commit()

    @contextmanager
    def isolated(name,write=False):
        require(name==task,"任务不一致")
        with temp:
            yield temp,None

    with core.guarded(task,ticket["version"]):
        require(core.request("verify",cfg,offset=row["pos"],anchor=row["anchor"])["verified"],
                "已读历史无法核实")
    core.pull(task,1,0,ticket["version"],store=isolated,until=row["pos"])
    rebuilt,_=core.src_cfg(temp,1)
    require(not rebuilt["problem"] and not core.get(temp,"gap_1") and
            not temp.execute("SELECT 1 FROM events WHERE kind='gap' OR cut!=0").fetchone(),
            "重读仍有缺口，保留原索引。请更新解析器或先核对来源格式")
    require(all(rebuilt[k]==row[k] for k in ("cfg","pos","anchor","goal_hash","goal_state")),
            "历史检查点或目标不一致，保留原索引")
    return tuple(row)


def _archive(db):
    for row in db.execute("SELECT * FROM archive ORDER BY id"):
        refs=[]
        for eid in json.loads(row["refs"] or "[]"):
            event=db.execute("SELECT src,off,stamp,kind,body,cut FROM events WHERE id=?",(eid,)).fetchone()
            require(event and event["kind"]=="user","档案含独立引用")
            refs.append(tuple(event))
        yield row[:5],refs,row[6]


def install(db,temp,snapshot):
    """Called inside the same live write transaction as the final dispatch check."""
    row,_=eligible(db)
    require(tuple(row)==snapshot,"重读期间检查点已变化")
    query="SELECT src,kind,body,cut,off,stamp FROM events WHERE off>=0 ORDER BY id"
    prior=iter(db.execute(query))
    old=next(prior,None)
    extra=0
    for new in temp.execute(query):
        if old and old[:4]==new[:4] and (old[1]=="assistant" or old[4:]==new[4:]):
            old=next(prior,None)
        else:
            require(new[1] in ("assistant","result"),"新增内容涉及身份或授权，保留原索引")
            extra+=1
    require(old is None,"旧消息未完整保留")
    require(list(_archive(db))==list(_archive(temp)) and
            [r[1:] for r in db.execute("SELECT * FROM authority ORDER BY aid")]==
            [r[1:] for r in temp.execute("SELECT * FROM authority ORDER BY aid")],
            "档案或授权含义发生变化，保留原索引")
    gaps=[(r[0],r[1]) for r in db.execute("SELECT id,body FROM events WHERE kind='gap' ORDER BY id")]
    require(gaps,"未找到原缺口凭证")
    for table in ("events","attention","signals","authority"):
        rows=temp.execute("SELECT * FROM "+table)
        db.execute("DELETE FROM "+table)
        db.executemany("INSERT INTO "+table+" VALUES("+",".join("?"*len(rows.description))+")",rows)
    db.executemany("UPDATE archive SET refs=? WHERE id=?",temp.execute("SELECT refs,id FROM archive"))
    for key in ("mirror_1","turn_hint_1","scan_audit_1","gap_1"):
        core.put(db,key,core.get(temp,key))
    db.execute("UPDATE sources SET checked=?,problem='' WHERE id=1",(core.src_cfg(temp,1)[0]["checked"],))
    core.invalidate(db)
    core.log_action(db,"intake_replayed",gaps=gaps,recovered=extra,offset=row["pos"],
                    previous_incident=integrity.sha(core.get(db,"last_incomplete_observation")))
    require(db.execute("PRAGMA quick_check").fetchone()[0]=="ok","本机索引检查未通过")
