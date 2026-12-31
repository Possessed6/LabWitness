"""Reader-facing research briefs. Never transform evidence or signed receipts."""
import datetime as dt
import re
import unicodedata

HEADINGS = ("总目标", "总体进度", "本轮进展及其意义", "当前工作与 AI 的关键决策",
            "风险与独立判断", "下一步与是否需要你介入")
DECISION = ("选择与归属", "执行方理由", "影响与代价")
DEFAULT = """先用一两句话说清物理上现在怎么看、哪个判断变了、旧结论还能不能用。重大变化先说风险和需要的选择。
读者懂物理，懂网格、时间步、边界条件、收敛等基本仿真概念，但不熟悉求解算法细节和代码实现。用物理图像说话，不要复述对话或代码流水账。
有进展时依次用六个独立行标题，不要编号。标题后另起一行写实质内容。标题如下
""" + "\n".join(HEADINGS) + """
目标写最终要回答的物理或工程问题，以及怎样才算回答。总体进度写已弄清什么、卡在哪、离目标还差什么。对照上次判断，解释物理上发生了什么、为什么会这样、排除了哪种解释。首报交代历史转折、判据和未查材料。
算法或代码做法（离散格式、通量处理、网格分块细节、脚本操作等）必须翻译成物理后果来写，只有确有必要时才点出名称并用一句大白话解释。避免只有执行方才懂的简称（如首半格、格间差、分带归因、片壁分层），改用物理位置和现象描述。
少放数字，只放关键数字：每句话最多保留一两个核心数值，给直观量级（如“约 420 Pa”“约 5%”）。不要把几组平行结果的小数逐对罗列，也不要连续写多个百分位小数；改写成“两组结果都降了约 420 Pa”“几乎没变”这类可读的对比，其余数据留在本地供追问。
第四节按决定分别写三行，行首依次是“选择与归属”“执行方理由”“影响与代价”。分清用户要求、AI 自主决定、建议和已执行，依据不明就写未说明。理由与代价用物理或算力后果解释。没有新选择时写“本轮未见新决策”并交代现状。
第五节分别写“核对依据”“独立判断”，说明核对了什么、能排除什么、还不能断言什么。第六节写具体下一步和是否需要你介入，触发条件写成看得懂的物理或工程风险。不得把执行方自述当作批准。
仅无新增时不用六节。交代检查范围、最后可靠判断和能否确认仍在运行。
用物理条件、对象和方法替换内部代号和文件名，含义不详就说明缺什么。时间按本批证据。不要复制旧正文或日志。"""

# Match opaque identifiers after normalizing typography, without changing the
# actual draft. Keep chemical species, SI units and mathematical variables.
_OPAQUE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,12}[-_ ]?\d+[A-Za-z0-9_-]*|\d+[A-Z]+\d+[A-Za-z0-9_-]*)(?![A-Za-z0-9])"
    r"|(?<![a-zA-Z0-9])[a-fA-F0-9]{10,}(?![A-Za-z0-9])"
    r"|[A-Za-z0-9]+_[A-Za-z0-9_]+|(?:watch|trial|case|run|task|batch|agent)-[\w-]+"
    r"|(?:[A-Za-z]:[\\/]|\\\\|/(?:home|users|mnt|tmp|var|opt|data)/)"
    r"|[\w-]+\.(?:py|md|csv|jsonl?|log|txt|dat|sqlite3?|sh|yaml|png|svg|xlsx?)(?![A-Za-z0-9])"
    r"|证据\s*\d+|(?:任务|批次|会话|记录|事件|证据|来源)(?:号|编号|ID|#)\s*[:#]?\s*\w+"
    r"|(?:第\s*)?\d+(?:\s*[、,和及与/]\s*\d+)*\s*行(?!为|星)"
    r"|(?:工况|算例|方案|阶段|试验组|网格组|问题|版本|路线)\s*(?:编号|号|#)?\s*(?:\d+|[A-Z])(?![a-zA-Z])"
    r"|(?<![a-zA-Z])[A-Z]\s*(?:版|方案|导热|方法|路线|组|网格|模型|算法|工况|算例|仅|则|通过|改为|仍|已|与[A-Z])"
    r"|(?<![a-zA-Z])[A-Z]\s*(?:、|和|对比|相比|比|vs\.?)\s*[A-Z](?![a-zA-Z])")
_SPECIES = re.compile(r"(?:(?:H|O|N|C|F|S|Cl|Br|Si|He|Ar|Fe|Al|Ca|Na|Ti|Mg|Cu|Zn|Li|P)\d*)+")
_UNITS = {"m2","m3","cm2","cm3","mm2","mm3","km2","km3","s2","R2","CO2","H2O"}

def opaque(text):
    plain = unicodedata.normalize("NFKC", text)
    plain = "".join(c for c in plain if unicodedata.category(c) != "Cf" and c not in "*\x60")
    plain = re.sub("[‐‑‒–—−]", "-", plain)
    for m in _OPAQUE.finditer(plain):
        value = m.group()
        if value in _UNITS or (_SPECIES.fullmatch(value) and
                (re.search(r"[a-z]|[A-Z].*[A-Z]",value) or value in {"H2","N2","O2","O3","Cl2","F2","S8"})):
            continue
        return True
    return False


def safe_title(title):
    title = title.strip()
    if (not title or len(title)>42 or opaque(title) or
            re.search(r"[^\u3400-\u9fffA-Za-z0-9 （）()·-]",title) or not re.search(r"[\u3400-\u9fff]",title)):
        return "科研进展"
    return title


def after_quiet(previous, current, quiet):
    if not previous or quiet == "off":
        return False
    start,end = (dt.time.fromisoformat(k) for k in quiet.split("-"))
    now = dt.datetime.fromisoformat(current)
    last = dt.datetime.fromisoformat(previous)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))
    last = last.replace(tzinfo=now.tzinfo) if last.tzinfo is None else last.astimezone(now.tzinfo)
    boundary = now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if boundary > now:
        boundary -= dt.timedelta(days=1)
    return start != end and last < boundary <= now


def plan(style, first, changes, previous, current, quiet, automatic):
    if first:
        mode, length = "首次接手", "800–1500"
    elif not changes:
        mode, length = "无新增短报", "60–150"
    elif after_quiet(previous,current,quiet):
        mode, length = "静默后首报", "400–800"
    else:
        mode, length = "增量简报", "350–600"
    custom = style.strip() != DEFAULT.strip()
    return dict(version="3.6", mode=mode, automatic=automatic, custom=custom,
                guidance="沿用本任务自定义模板。" if custom else
                f"建议 {length} 字，重大决策可展开。以本批规范替代旧任务中的短稿字数。"+(
                    "直接写状态，勿推断进程正常。" if mode=="无新增短报" else DEFAULT),
                language="面向懂物理和基本仿真概念、但不熟算法与代码的读者：先讲物理图像和因果，一句话最多一两个关键数字，算法术语翻成物理后果。不用内部代号、行号、路径或原始日志。")


def plain(text):
    if opaque(text):
        raise ValueError("正文疑含内部代号、行号或路径。改用科研对象、物理条件和方法描述，未知含义不得猜测。")


def validate(packet, draft):
    plain(draft)
    spec = packet["briefing"]
    if spec["custom"]:
        return
    if spec["mode"]=="无新增短报":
        if not re.search(r"未见|未发现|无新|无增|没有新|未收到|未读到|未观察到|未有",draft):
            raise ValueError("短报须写清未见新记录及当前能确认的范围。")
        return
    lines = [re.sub(r"\s+","",s.strip(" #*：:")) for s in draft.splitlines() if s.strip()]
    labels = [h.replace(" ","") for h in HEADINGS]
    if [s for s in lines if s in labels]!=labels:
        raise ValueError("请在本批未封稿草稿中按 briefing 重写，旧短稿字数已取消。六个独立标题依次为\n"+"\n".join(HEADINGS))
    points = [lines.index(h) for h in labels]+[len(lines)]
    parts = ["\n".join(lines[a+1:b]) for a,b in zip(points,points[1:])]
    if not points[0] or any(len(s)<6 for s in parts):
        raise ValueError("开头先写本轮判断和影响，六节分别给出具体内容。")
    decisions = parts[3]
    if "本轮未见新决策" not in decisions or any(key in decisions for key in DECISION):
        keys = [m[1] for m in re.finditer(r"^(选择与归属|执行方理由|影响与代价)[:：，,。]?(.+)$",decisions,re.M)
                if len(m[2].strip("：:，,。"))>=3]
        fields = sum(1 for line in decisions.splitlines() if line.startswith(DECISION))
        if not keys or fields!=len(keys) or keys!=list(DECISION)*(len(keys)//3):
            raise ValueError("每项决策逐行写选择与归属、执行方理由、影响与代价。理由不明写未说明。无新决策时如实标明本轮未见新决策。")
    if not all(re.search("^"+key+r"[:：，,。]?.{4,}",parts[4],re.M) for key in ("核对依据","独立判断")):
        raise ValueError("风险节分别以核对依据、独立判断开头写两行，说明实查范围和未解风险。")
    if not re.search("介入|你|请确认|请决定|请裁定",parts[5]):
        raise ValueError("末节写清下一步、是否需要你介入和触发条件。")
    body="\n".join(parts)
    for sentence in re.split(r"[。！？；\n]",body):
        if len(re.findall(r"\d+(?:\.\d+)?",sentence))>=6:
            raise ValueError("有一句话堆了过多数字，读者难以抓住重点。请先写物理变化和原因，只保留一两个关键数值，其余留待追问。")


def topics(db, after):
    # Multiple signals may belong to one event. Preserve even secondary
    # warnings outside the displayed sample, without exporting raw quotes.
    return [r[0] for r in db.execute("""SELECT DISTINCT j.value FROM attention a
        JOIN signals s ON s.eid=a.eid, json_each(s.flags) j
        WHERE a.closed IS NULL AND a.eid>? ORDER BY j.value""",(after,))]


def reminder(state, draft="", historical=False):
    kinds = set(state.get("topics",())) | set(state.get("new_by_type",{}))
    groups = (
        (("withdraw",),"许可撤回","撤回|撤销|收回"),
        (("deny",),"限制条件","限制|禁止|暂停"),
        (("grant","claim","uncertain"),"许可范围","许可|授权|批准|用户要求"),
        (("objective",),"研究目标变动","目标改变|目标变动|改变目标"),
        (("drop",),"样本取舍","取舍|剔除|筛选|样本|排除测点"),
        (("change",),"方法或标准","方法|判据|标准|口径|改用|选择与归属"),
        (("data","risk","flag"),"异常或数据偏差","偏差|异常|差异|相差|误差|波动"),
        (("gap",),"来源连续性","补读|中断|缺口"),
        (("redaction",),"脱敏缺口","脱敏|敏感内容"),
        (("attachment",),"附件内容","附件"))
    topics = [name for keys,name,words in groups if kinds.intersection(keys) and not re.search(words,draft)]
    if not topics:
        return ""
    return ("历史材料" if historical else "本轮材料")+"另有待核线索，涉及"+"、".join(topics)+"。这些提示不能单独证明发生了变更。"


def render(packet, draft, cutoff=""):
    validate(packet,draft)
    mode = packet["briefing"]["mode"]
    stamp = dt.datetime.fromisoformat(packet["generated"]).strftime("%m-%d %H:%M")
    blocks = [f"【{safe_title(packet['title'])}】{stamp} · {mode}",
              (packet.get("last_incident") or {}).get("correction"),cutoff,draft]
    coverage = packet["coverage"]
    if coverage.get("historic_sample"):
        blocks.append("接手时部分历史按需查阅，重大结论仍需核对原文。")
    if coverage.get("redacted"):
        blocks.append("有敏感内容未保留，相关结论暂不能判定。")
    blocks.append(reminder(packet["attention"],"".join(blocks[3:]),mode=="首次接手"))
    text = "\n\n".join(b for b in blocks if b)
    plain(text)
    return text
