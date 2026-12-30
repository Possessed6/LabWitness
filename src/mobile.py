"""An optional portrait PNG for a common cooling-efficiency question.
No model, network, project access or operation on a monitoring baseline.
"""
import csv
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import re
import uuid
import core
import reader


def clean_number(value):
    if not isinstance(value,str) or not re.fullmatch(r"-?\d{1,3}(?:\.\d{1,4})?",value.strip()):
        raise ValueError("需要普通十进制数，最多四位小数")
    return Decimal(value.strip())


def calculate(raw,limit):
    rows=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if sorted(rows.fieldnames or [])!=["experiment","simulation","x_over_D"]:
        raise ValueError("需三列 x_over_D,simulation,experiment，其他格式请按追问规范另行分析")
    bound=clean_number(limit)
    if not 0<bound<=1:
        raise ValueError("请指定研究方案中的绝对差限值")
    out=[]
    for row in rows:
        if len(out)>=6 or None in row:
            raise ValueError("请选取 2 至 6 个代表性测点，多点数据另行作图")
        x,a,b=[clean_number(row[k]) for k in ("x_over_D","simulation","experiment")]
        if not (0<=a<=1 and 0<=b<=1):
            raise ValueError("效率请使用 0 到 1 的无量纲值")
        if out and x<=out[-1][0]:
            raise ValueError("测点位置须严格递增")
        out.append((x,a,b,abs(a-b)))
    if len(out)<2:
        raise ValueError("至少需要两个测点")
    return out,bound



# A matching open statement is a reason to show a caution, not proof that
# a particular experiment is invalid. Never drop, impute or recompute a
# point silently. Search only bounded quotations already in the local task.
_POINT=re.compile(r"(?<![\w/])x\s*/\s*d\s*[=＝:：]\s*(-?\d{1,3}(?:\.\d{1,4})?)(?![\d.])",re.I)
_RECHECK=re.compile(r"暂(?:时)?不可用|无效|读数有误|校准(?:仍)?未通过|(?:应当|必须|需要|须|待|需)(?:进行|重新)?(?:复测|重测|再测)")
_CLEARED=re.compile(r"不用|无需|不必|不再|复测(?:已)?通过|已复测|复测(?:已经)?完成|并非|不是|不需要|已恢复有效")


def _pending_positions(db,points,retest=None):
    import attention
    positions={r[0] for r in points}
    requested={clean_number(x) for x in (retest or [])}
    if not requested.issubset(positions):
        raise ValueError("待复测位置不在这份原始表中，先核对位置和单位")
    found={}
    if attention.ready(db):
        rows=db.execute("""SELECT a.eid,g.quote FROM attention a JOIN signals g ON g.eid=a.eid
                       JOIN events e ON e.id=a.eid JOIN sources s ON s.id=e.src
                       WHERE a.closed IS NULL AND s.active=1 AND e.kind IN ('assistant','user','result','event')
                       AND (g.quote LIKE '%复测%' OR g.quote LIKE '%重测%' OR g.quote LIKE '%再测%'
                            OR g.quote LIKE '%不可用%' OR g.quote LIKE '%无效%' OR g.quote LIKE '%校准%'
                            OR g.quote LIKE '%读数有误%') ORDER BY a.eid DESC""")
        for eid,quote in rows:
            for sentence in re.split(r"[。！？；;\n]",attention.detection_view(quote)):
                if _CLEARED.search(sentence) or not _RECHECK.search(sentence):
                    continue
                hits=list(_POINT.finditer(sentence))
                if len(hits)!=1:
                    continue
                match=hits[0]
                # Avoid attributing a remote condition in a multi-topic quote.
                if not _RECHECK.search(sentence[max(0,match.start()-35):match.end()+48]):
                    continue
                x=clean_number(match[1])
                if x in positions:
                    found.setdefault(x,eid)
    return dict(positions=sorted(requested|set(found)),requested=sorted(requested),
                evidence=sorted(found.items()))


def _validity(view):
    return dict(review_positions=[str(x) for x in view["positions"]],
                requested_positions=[str(x) for x in view["requested"]],
                local_hints=[dict(x_over_D=str(x),event=eid) for x,eid in view["evidence"]],
                interpretation=("原表各点全部保留。标记仅提示同一任务中相同位置有待核信息或用户指定复测，"
                                "须核对适用工况。算术结果不能替代复测，不构成放行。" if view["positions"] else
                                "原表算术结果，未标记不能证明读数已获确认。"))


def _render(points,limit,synthetic,review=()):
    try:
        from PIL import Image,ImageDraw,ImageFont
    except ImportError:
        raise ValueError("本机未安装可选的 Pillow 绘图库") from None
    import functools
    @functools.lru_cache(None)
    def font(n,b):
        path=Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts"/("msyhbd.ttc" if b else "msyh.ttc")
        return ImageFont.truetype(str(path),n)
    white="#FFFFFF"
    ink="#142C46"
    muted="#405971"
    blue="#215AB3"
    teal="#007369"
    red="#A33119"
    line="#D6E1EA"
    n=len(points)
    caution="#86530F"
    extra=146 if review else 0
    height=1190+n*108+extra
    canvas=Image.new("RGB",(1080,height),white)
    d=ImageDraw.Draw(canvas)
    def label(x,y,s,size=40,color=ink,bold=False,anchor="lm",width=940):
        face=font(size,bold)
        if d.textlength(s,font=face)>width:
            raise ValueError("数据标签过长，请选择常用小数位或改用通用绘图")
        d.text((x,y),s,fill=color,font=face,anchor=anchor)
    def fmt(v):
        return format(v,"f")
    errors=[r[3] for r in points]
    bad=sum(e>limit for e in errors)
    avg=sum(errors)/n
    d.rectangle((0,0,1079,250),fill=ink)
    label(60,56,"合成数据   /   逐点复核" if synthetic else "冷却效率   /   逐点复核",36,"#B3E7DC",True)
    label(60,137,"仿真与实验的冷却效率",64,white,True)
    if review:
        label(60,212,f"原表有 {bad} 处超限，{len(review)} 处需复核读数",40,white)
    else:
        label(60,212,f"逐点未通过，{n} 个测点中有 {bad} 个超限" if bad else f"{n} 个测点均在限值内",40,white)
    label(60,316,"冷却效率",40,ink,True)
    for x,c,t in ((596,blue,"仿真"),(837,teal,"实验")):
        d.line((x,316,x+54,316),fill=c,width=9)
        if c==blue:
            d.ellipse((x+14,303,x+40,329),fill=c)
        else:
            d.rectangle((x+14,303,x+40,329),fill=c)
        label(x+69,316,t,39,c,True)
    low=max(0,int(min(float(min(a,b)) for _,a,b,_ in points)*10)-1)
    high=min(10,int(max(float(max(a,b)) for _,a,b,_ in points)*10)+2)
    step=max(1,(high-low+4)//5)
    ys=lambda v: round(750-353*(10*float(v)-low)/(high-low))
    xs=lambda v: round(151+819*float((v-points[0][0])/(points[-1][0]-points[0][0])))
    for tick in range(low,high+1,step):
        y=ys(tick/10)
        d.line((133,y,1009,y),fill=line,width=3)
        label(103,y,f"{tick/10:.1f}",36,muted,anchor="rm")
    for k,c in ((1,blue),(2,teal)):
        xy=[(xs(r[0]),ys(r[k])) for r in points]
        d.line(xy,fill=c,width=8,joint="curve")
        for x,y in xy:
            mark=(x-10,y-10,x+10,y+10)
            if k==1:
                d.ellipse((x-22,y-22,x+22,y+22),fill=blue,outline=white,width=3)
            else:
                d.rectangle(mark,fill=teal,outline=white,width=3)
    for r in points:
        if r[0] in review:
            x,y=xs(r[0]),ys(r[2])
            d.ellipse((x-19,y-19,x+19,y+19),outline="#B67013",width=5)
    prev=-100
    for i,r in enumerate(points):
        x=xs(r[0])
        w=d.textlength(fmt(r[0]),font=font(36,False))
        if x-w/2 <= prev+15 or x+w/2>1050:
            raise ValueError("横坐标过近或标签过长，请使用通用绘图")
        label(x,800,fmt(r[0]),36,muted,anchor="mm")
        prev=x+w/2
    label(552,864,"无量纲位置  x/D",38,muted,anchor="mm")
    label(60,952,"各点绝对差",46,ink,True)
    label(1018,952,"允许值 ≤ "+fmt(limit),40,muted,anchor="rm")
    xs2=[152,408,658,910]
    for x,t in zip(xs2,["x/D","仿真","实验","绝对差"]):
        label(x,1030,t,37,muted,True,anchor="mm")
    for i,r in enumerate(points):
        y=1110+i*108
        danger=r[3]>limit
        flagged=r[0] in review
        bg="#FFF4D8" if flagged else "#FFF0E7" if danger else "#F0F5FA"
        d.rounded_rectangle((42,y-47,1038,y+47),16,fill=bg)
        if flagged:
            label(159,y+20,"待复核",32,caution,True,anchor="mm",width=164)
        if danger:
            d.polygon([(47,y-16),(65,y),(47,y+16)],fill=red)
        for j,(x,v) in enumerate(zip(xs2,r)):
            if flagged and j==0:
                label(159,y-23,fmt(v),36,caution,True,anchor="mm",width=177)
            else:
                label(x,y,fmt(v),40,[ink,blue,teal,red if danger else ink][j],j==3,anchor="mm",width=217)
    if review:
        top=height-extra-90
        d.rounded_rectangle((42,top,1038,top+125),18,fill="#FFF4D8")
        label(68,top+37,"黄色标记表示读数待复核",39,caution,True)
        label(68,top+88,"原表保留全部测点，不能据此判定通过。",37,caution)
    label(60,height-63,"平均绝对差 "+("≈" if avg!=avg.quantize(Decimal("0.0001")) else "")+format(avg,".4f"),39,ink,True)
    label(1018,height-63,"最大值 "+fmt(max(errors)),39,red if bad else teal,True,anchor="rm")
    png=io.BytesIO()
    canvas.save(png,format="PNG")
    return png.getvalue(),canvas.size


def plot(task,folder,limit,retest=None):
    """Use only a locally cached, digest-checked file in this task's question."""
    with core.connection(task) as (db,d):
        version=core.generation(db)
        core.enforce_binding(db)
    if not re.fullmatch(r"\d{8}-\d{6}-[\w-]{1,64}-[a-f0-9]{8}",folder):
        raise ValueError("只给出本任务的追问目录名")
    path=d/"questions"/folder
    src,meta,fig=path/"input.csv",path/"source.json",path/"figures"
    if any(p.resolve()!=p.absolute() or not reader.under(p,d) for p in (src,meta,fig)):
        raise ValueError("缓存或图件目录含重定向")
    if not fig.is_dir() or any(not p.is_file() or p.stat().st_nlink!=1 for p in (src,meta)):
        raise ValueError("缓存缺失或含链接")
    if src.stat().st_size>262144 or meta.stat().st_size>65536:
        raise ValueError("此模板仅供小型复核表")
    raw=src.read_bytes()
    info=json.loads(meta.read_text("utf8"))
    digest=hashlib.sha256(raw).hexdigest()
    if not isinstance(info,dict) or digest!=info.get("digest"):
        raise ValueError("缓存校验失败")
    points,bound=calculate(raw,limit)
    with core.connection(task) as (db,_):
        core.verify(db,version)
        core.enforce_binding(db)
        validity=_pending_positions(db,points,retest)
    png,size=_render(points,bound,task.startswith("trial-"),validity["positions"])
    name="cooling-"+uuid.uuid4().hex[:10]
    data=dict(source=info["source"],digest=digest,limit=str(bound),points=len(points),
              exceeds=[str(x) for x,_,_,e in points if e>bound],
              max_abs=str(max(r[3] for r in points)),
              mean_abs=str(sum(r[3] for r in points)/len(points)),size=size,
              formula="abs(simulation - experiment)",created=core.now())
    data.update(_validity(validity))
    # Rendering can take time. Never commit a file after stop has returned
    # or after a concurrent stop/resume changed the generation.
    with core.connection(task,True) as (db,d):
        core.verify(db,version)
        core.enforce_binding(db)
        if validity!=_pending_positions(db,points,retest):
            raise ValueError("绘图期间复核提示变化，先核对原表和最新条件")
        for p in (src,meta,fig):
            if p.resolve()!=p.absolute() or not reader.under(p,d):
                raise ValueError("绘图期间追问路径发生改变")
        if (src.stat().st_nlink!=1 or meta.stat().st_nlink!=1 or
                hashlib.sha256(src.read_bytes()).hexdigest()!=digest or
                json.loads(meta.read_text("utf8"))!=info):
            raise ValueError("绘图期间缓存发生变化")
        core.exclusive(fig/(name+".png"),png)
        core.exclusive(fig/(name+".json"),core.dump(data))
    return dict(data,figure=str(fig/(name+".png")))
