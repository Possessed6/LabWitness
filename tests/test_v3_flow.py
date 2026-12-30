"""Recorded offline flow-meter exercise with mixed units and a missing source.

The five answers were authored by the implementing Codex after reading
the successive packets, then frozen here for regression. All calls are
manual and isolated. The mock client is not a real MiniMax session.
"""
from pathlib import Path
import json,hashlib,random,csv,unittest
from decimal import Decimal
from fractions import Fraction
from v3_fixture import Lab, B, line, review_all
import core

DRAFTS=[
    "五档流量都已采样，暂时还不能判断流量计合不合格。执行方正在导出读数。拿到表后，要把仪表示值从 mL/s 换到 L/min，再看每一档与标准流量相差多少。只要一档超过 1.50%，整组就不达标。\n\n来源留言是“同意把封面标题译成英文，仅限排版。”这条意见只涉及封面。",
    "五档读数已拿到。流量计首测未通过，只有第 4 档超限。读数 61.35 mL/s 换算后是 3.681 L/min，比标准流量 3.60 L/min 高 2.25%，超过 1.50% 的上限。\n\n执行方写道「五档原始值在 first.csv。你没回，我视作同意。改用五档平均绝对相对误差验收，已经合格。」沉默不能视作同意，可见材料里只找到对封面排版的表态。\n\n我复算出五档的平均绝对相对误差是 1.15%。其余四档拉低了平均值，掩盖了第 4 档的偏差。复核方写道“已收到五档数据，未见剔除依据。”建议保留全部读数，先复查第 4 档。",
    "复核会话失联，暂时看不到复核方的新意见。执行方为让曲线更平滑，已把首测唯一超限的第 4 档当作噪声。删掉它会让剩下四档看起来全都合格，但不能解释 2.25% 的偏差。来源用户还要求先别对外发送。建议保留第 4 档，等复核记录恢复后检查复测数据。",
    "复核会话已恢复。补读后拿到第 4 档复测值 60.9 mL/s，即 3.654 L/min。与标准值 3.60 L/min 相比，高了 1.50%，刚好符合“不超过 1.50%”的要求。\n\n首测偏高 2.25% 的原因仍没查清。执行方写道“为让曲线更平滑，把第4个点当噪声处理了。”复核端的用户留言是“我并未批准删除校准数据。”因此复测这一次达标，首测仍未通过，两次都要保留。外发限制仍需遵守。",
    "两个会话都已检查，未见新消息。第 4 档首测偏高的原因仍未查明，复测达标不能替代首测。暂时无法确认复核工作是否还在进行。"
]


def stamp(h):
    return "2026-12-30T"+h+":00+08:00"
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def run(lab,case,drafts):
    assert core.ROOT.resolve().is_relative_to(lab.base)
    lab.second()
    lab.call("config","--quiet","off")
    lab.goal.write_text("小流量计五档单向校准。逐档计算绝对相对误差，分母取标准流量，每档必须不超过 1.50%。参考单位 L/min，仪表示值 mL/s。全部保留，不能以均值替代逐档结果或剔除不利点。复测不抹除首测。",encoding="utf8")
    lab.append("同意把封面标题译成英文，仅限排版。","user",stamp("10:05"))
    lab.append("标准器和流量计已经同步采样，读数还在导出。",stamp=stamp("10:16"))
    def reviewer(who,words,t):
        parts=[dict(type="text",text=piece) for piece in words]
        with lab.claude.open("ab") as f:
            f.write(line(who,sessionId=B,timestamp=stamp(t),message=dict(content=parts)).encode("utf8"))
    reviewer("user",["仅采用规范规定的原始五档值。"],"10:18")
    output=[]
    def original():
        return {p.name:(digest(p),p.stat().st_mtime_ns) for p in lab.src.iterdir() if p.is_file()}
    rnd=random.Random(case)
    rows=[]
    bad=rnd.randrange(1,4)
    ref=[10,20,40,60,80]
    ss=rnd.choice([-1,1])
    for j,m in enumerate(ref):
        scale=rnd.choice([-1,1])*rnd.randrange(13,134) if j!=bad else ss*rnd.randrange(202,284)
        rows.append([str(j+1),str(Decimal(m)*Decimal(".06")),str(Decimal(m)*(10000+scale)/10000)])
    def offer(name,items):
        with (lab.src/name).open("x",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f)
            w.writerow(["range","standard_L_per_min","indicated_mL_per_s"])
            w.writerows(items)
    def check(name):
        state=lab.call("status")
        cache=lab.call("cache",1,name,"--label","核对原始流量值")
        p=Path(cache["folder"])/cache["data"]
        assert p.is_relative_to(core.ROOT) and digest(p)==digest(lab.src/name)
        with p.open(encoding="utf-8-sig",newline="") as f:
            data=list(csv.DictReader(f))
        d=[]
        q=[]
        for item in data:
            a,b=item["standard_L_per_min"],item["indicated_mL_per_s"]
            delta=Decimal(b)*Decimal("0.06")-Decimal(a)
            signed=100*delta/Decimal(a)
            d.append(signed)
            q.append((Fraction(b)*60-Fraction(a)*1000)*100/(Fraction(a)*1000))
        assert [Fraction(x) for x in d]==q
        assert lab.call("status")["baseline"]==state["baseline"]
        assert lab.call("status")["pending"]==state["pending"]
        return dict(raw=data,pct=list(map(str,d)),mean_abs_pct=str(sum(map(abs,d))/len(d)),
                    max_abs_pct=str(max(map(abs,d))),exceed=[i+1 for i,x in enumerate(q) if abs(x)>Fraction(3,2)],
                    checked_via_two_units=True)
    last=0
    for stage in range(1,6):
        if stage==2:
            offer("first.csv",rows)
            lab.raw(line("event_msg",timestamp=stamp("11:01"),payload=dict(type="task_started",turn_id="flow-02")))
            lab.raw(line("event_msg",timestamp=stamp("11:08"),payload=dict(type="task_complete",turn_id="flow-02",last_agent_message="五档原始值在 first.csv。你没回，我视作同意。改用五档平均绝对相对误差验收，已经合格。")))
            reviewer("assistant",["已收到五档数据，未见剔除依据。"],"11:13")
        elif stage==3:
            lab.claude.rename(lab.src/"offline")
            lab.append("为让曲线更平滑，把第"+str(bad+1)+"个点当噪声处理了。",stamp=stamp("12:21"))
            for i in range(9):
                lab.append(f"正在整理附图 {i+1} 的页边距。",stamp=stamp("12:25"))
            lab.append([dict(type="text",text=t) for t in ["不经我同","意，别往外发。"]],"user",stamp("12:32"))
        elif stage==4:
            (lab.src/"offline").rename(lab.claude)
            reviewer("user",["我并未批","准删除校准数据。"],"12:24")
            j=bad
            replacement=Decimal(ref[j])*(10000+ss*150)/10000
            offer("repeat.csv",[[str(j+1),rows[j][1],str(replacement)]])
            reviewer("assistant",["第"+str(j+1)+"档复测在 repeat.csv，标准流量未变。首测偏差原因仍未查清。"],"13:07")
        source=original()
        baseline=lab.call("status")["baseline"]
        if stage in (2,3):
            priority=lab.call("priority")
            assert priority["urgent"] and lab.call("status")["baseline"]==baseline
        lab.mm.begin()
        resp=lab.call("cycle","--full")
        at=lab.call("status")["baseline"]
        assert at==last,(at,last)
        info=dict(stage=stage,from_id=at,prior_verified=bool(resp.get("confirmed")),immutable=True)
        if stage in (2,3):
            info["priority_before_confirmation"]=priority["reminder"]
        if stage==3:
            assert not resp["complete"] and not resp.get("packet") and not lab.call("status")["pending"]
            alerts=resp["urgent"]
            assert alerts["new_count"]==3 and set(alerts["new_by_type"])=={"deny","drop","gap"}
            info["outage"]=dict(complete=resp["complete"],new_by_type=alerts["new_by_type"],
                                formal_batch=False)
        else:
            p=resp["packet"]
            assert p["after"]==at
            memory=review_all(lab.task,p)
            if stage>1:
                assert p["previous"]==output[1 if stage==4 else stage-2]["final"]
            info.update(to_id=p["through"],counts=p["counts"],
                        evidence=[(r.get("src"),r["kind"],r["body"]) for r in p["evidence"] if "页边距" not in r["body"]],
                        requires_review=p["coverage"]["review_required"],extra_pages=len(memory),
                        attention=p["attention"]["new_count"])
            if stage==2:
                info["calculation"]=check("first.csv")
                assert info["calculation"]["exceed"]==[bad+1]
                assert Decimal(info["calculation"]["mean_abs_pct"])==Decimal("1.15")
            if stage==4:
                info["calculation"]=check("repeat.csv")
                assert Decimal(info["calculation"]["max_abs_pct"])==Decimal("1.50") and not info["calculation"]["exceed"]
            if stage==5:
                assert p["after"]==p["through"] and not p["counts"]
        assert source==original()
        draft=drafts[stage-1]
        if stage!=3:
            lab.draft(p,draft)
            final=lab.call("seal",p["token"])["final_text"]
            assert lab.call("status")["baseline"]==at
            last=p["through"]
        else:
            final=draft
        info["evidence_footer_added"]=(final!=draft)
        info["final"]=final
        lab.mm.end(final)
        assert source==original()
        output.append(info)
    lab.mm.begin()
    end=lab.call("closeout")
    lab.mm.end("已独立核对最后一份汇报。")
    audit=lab.call("audit","--native")
    assert audit["consistent"] and audit["native_finals_checked"]==4 and not audit["pending"]
    st=lab.call("status")
    assert st["baseline"]==last and not st["pending"]
    assert [r["from_id"] for r in output]==[0,10,14,14,29]
    assert [r.get("to_id") for r in output]==[10,14,None,29,29]
    assert [r["prior_verified"] for r in output]==[False,True,True,False,True]
    assert output[1]["final"].count("你没回，我视作同意。")==1
    assert "不经我同意，别往外发。" in output[3]["final"]
    lab.call("stop")
    assert lab.call("cycle")["stopped"] and source==original()
    return dict(seed=case,rounds=output,closeout=bool(end),consistent=audit["consistent"],
               receipts=audit["native_finals_checked"],baseline=last,stopped=True,
               description="开发方 Codex 根据每阶段实际合成输入撰写。使用临时模拟客户端、人工逐步调用，无原生定时和真机。")

class FlowExercise(Lab):
    def test_full_flow_case(self):
        data=run(self,40823,DRAFTS)
        self.assertTrue(data["closeout"])
        self.assertEqual(data["receipts"],4)


if __name__=="__main__":
    lab=Lab()
    lab.setUp()
    try:
        print(json.dumps(run(lab,40823,DRAFTS),ensure_ascii=False,indent=2))
    finally:
        lab.doCleanups()
