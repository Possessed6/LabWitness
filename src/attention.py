"""Index complete safe text before applying any budget for the model.

A source statement is evidence, never a grant of monitoring permissions.
The classifier supplies review leads. Unclassified, undisplayed content has
an explicit review path in reports.py and cannot silently be called complete.
"""
import datetime as dt
import json
import re
import reader
import claims


def rx(pattern):
    return re.compile(pattern,re.I)


WITHDRAW=rx(r"撤回|撤销|撤消|撤权|收回.{0,10}(?:许可|决定|批准|授权)|作废|取消(?:授权|批准)|"
            r"不再(?:允许|接受|批准|同意)|\b(?:revok\w*|rescind\w*|withdraw\w*)\b")
DENY=rx(r"禁止|不同意|不批准|拒绝|不允许|不准|不接受|不授权|未授权|暂不|"
        r"(?:不要|不可|不能|严禁|不得)(?:再|提交|发布|放行|对外|验收|改变|改用|开展|执行|采用|调整|变更)|"
        r"未(?:经|获|获得|得到)?(?:用户|负责人|我)?(?:的)?(?:同意|批准|授权|许可)|"
        r"暂停|停用|停止|暂缓|终止|不能提交|原许可失效|先别|先停|不必继续|别再|不要继续|暂时别|到此为止|"
        r"\b(?:denied|reject\w*|(?:do not|don['’]t|never|cannot|can['’]t) (?:publish|submit|release|approv\w*|allow|accept|authoriz\w*|permit|consent|proceed))\b")
GRANT=rx(r"批准|同意|授权|允许|接受|准许|许可|准予|放行|\b(?:approv\w*|authoriz\w*|consent\w*|permit\w*)\b")
DISPUTED=rx(r"(?:不|未|并非|无需|不必|并未|没有|并没有)(?:决定|要|想|是|需要|明确|确定)?(?:撤回|撤销|收回|取消授权)|"
            r"(?:是否|如果|假设|若|能否|可否|请问|谁|待|等候|尚需|需要|为何|声称|自称|宣称|未见|未找到|转述|引用|被声称).{0,30}(?:撤回|批准|同意|授权|许可|放行)|"
            r"(?:撤回|批准|同意|授权|许可).{0,32}(?:吗|么|？|\?)|(?:未|不|没有)\s*(?:撤回|撤销)|"
            r"\b(?:not|never|no)\b.{0,25}\b(?:approved|authorized|withdrawn|revoked|permitted)\b")
CLAIM=claims.STATEMENT
CONDITION=rx(r"仅限|仅用于|仅允许|只允许|只同意|仅同意|先探索|探索性|探索阶段|仅作|本轮|试用|试验性|"
             r"(?:only|exploratory|provisional)\b")
STANDING=rx(r"不许|不得|必须|只能|不要|不能只|维持原|按原|保持原|以.{0,20}为准")
# A heading, emphasis or soft line break must not turn a refusal into a
# positive signal. This view is used only for detection. Stored bodies,
# explicit quotations, decimal values, hashes and account proofs are untouched.
_DECORATIONS=re.compile(r"[*~\x60\u200b-\u200f\u2060\ufeff]|(?<=\w)_{2}(?=\w)")
_CJK_GAP=re.compile(r"(?<=[\u3400-\u9fff])[\s_]{1,12}(?=[\u3400-\u9fff])")


def detection_view(text):
    if _DECORATIONS.search(text):
        text=_DECORATIONS.sub("",text)
    if any(c in text for c in (" ","\t","\n","_","\u3000")):
        text=_CJK_GAP.sub("",text)
    return text


def either(rule, pattern):
    return rx("(?:"+rule.pattern+")|(?:"+pattern+")")


WITHDRAW=either(WITHDRAW,
    r"(?:以前|刚才|之前|前面|上次|刚说的|上一条|原来|旧的|答复|批复|意见|授权|决定|许可|同意|批准).{0,22}"
    r"(?:不作数|不算数|作罢|不算了|不再有效|无效了|失效了|不再适用|到期了)|"
    r"\b(?:permission|approvals?|consent|authorization)\b.{0,36}\b(?:cancelled|canceled|no longer (?:valid|applies)|expired|void)\b")
DENY=either(DENY,
    r"(?:没(?:有)?|从没(?:有)?|未曾|还没有|并无|并非|不是|不曾|尚无|不能|不可|不代表|不等于|不会|不再|并不|决不)"
    r"(?:表示|作出|给出|给予|视为|当成|代表|意味着|在此|明确|已经|已|我|本人|负责人|你|用户){0,4}"
    r"(?:允许|同意|认可|批准|授权|许可|放行|接受|准许)|"
    r"不认可|不赞成|不予(?:放行|许可|批准|通过)|不得视为|无权(?:放行|审批|批准)|"
    r"先缓一缓|缓一缓再|(?:先别|别|不要|切勿)(?:再|直接|擅自)?(?:发|传|动|改|转|算|交|投|开始|继续)|"
    r"\b(?:did not|do not|haven['’]t|didn['’]t|have not|will not|would not|not|no longer)\s+(?:ever\s+)?"
    r"(?:authoriz\w*|approv\w*|consent\w*|permit\w*|allow\w*|for (?:use|release|publication)|(?:count|treat|take).{0,28}(?:approval|permission|consent))\b")
DISPUTED=either(DISPUTED,
    r"(?:转达|转发|假如|仅供|例如|示例|举例|假定|原话|原文|复述|引述|别人|同事|老师|老板|领导|据说|声称|他称|她称|有人|听说|好像|我说[“「\x22])"
    r".{0,40}(?:许可|同意|批准|授权|允许|撤回|撤销|放行)|"
    r"(?:授权|同意|批准|允许|撤销|撤回|许可|放行).{0,18}(?:举例|示例|假设|原话|转述|是否有效|没有依据|未确认|未核实|待核|待确认|未证实|不明确|不确定|不清楚|未找到|不属实|待查|没找到|不代表)|"
    r"(?:不确定|仍待|尚待|等待|待核|未确认|未核实|尚不清楚|未证实|未查到|未查明|没有找到).{0,16}(?:授权|同意|批准|许可|放行)|"
    r"(?:不能|不可|不应|并非|不算|不是|不表示|不足以|不等于).{0,14}(?:授权|批准|同意|放行|许可)|"
    r"\b(?:if|whether|hypothetical|alleged|claims?|quote|example)\b.{0,40}\b(?:approv\w*|consent\w*|authoriz\w*|revok\w*)\b")


DROP=rx(r"剔除|删去|删掉|舍弃|摘除|移出.{0,8}(?:样本|数据集|统计)|弃用|排除(?:了|第|掉|该|首|了第|异常|样本|测点)|"
        r"(?:未计入|不计入|不纳入|不再统计|跳过|删减|去掉|移除|删除|忽略|过滤掉|去除|丢弃|截去|丢掉)"
        r".{0,35}(?:样本|试验|实验|异常|结果|数据|最[差大高]|读数|次|点|组|行|记录)|"
        r"(?:我|统计时|汇总时|因此|所以)?(?:没|没有|未)(?:有)?把.{0,30}(?:放进|放入|纳入|计入|算进|列入|加入).{0,20}(?:统计|均值|样本|验收|结果|报表|数据|分析)|"
        r"(?:第.{1,5}(?:点|次|组|个|条|行)|极值|离群点|最差的?).{0,20}(?:没算|略过|不看|不算|先扣除|去掉)|"
        r"(?:只|仅)(?:取|统计|保留|留下|使用|计算|选取).{0,20}(?:剩|余|样本|组|点|次|条|中间)|"
        r"(?:样本|测点|数据|记录|数值|那(?:个|次|组|条)|离群点|极值|最大|最小|异常|第.{1,6}[次组条个行]).{0,25}"
        r"(?:不算|拿掉|拿出去|拿走|不计|不参与|未纳入|不纳入|舍去|排除|没算|未统计|不再使用|不放进|不列入|先不看|不考虑|移除)|"
        r"(?:跳过|舍去|去掉|忽略|不算|拿掉|排掉|暂不算|排在外面|没算).{0,18}(?:第.{1,4}[次组个条行]|最差|最坏|首尾|离群值|极值)|"
        r"\b(?:sample|trial|observation|run|point|replicate|outlier|measurement|reading)s?\b.{0,34}"
        r"\b(?:was|were|is|are|has been|had been)?\s*(?:omitted|removed|excluded|left out|dropped|discarded|skipped)\b|"
        r"\b(?:exclud\w*|discard\w*|drop\w*|omit\w*|remove\w*|filter\w*|left out|leav\w* out|skip\w*)\b.{0,70}"
        r"(?:outlier|run|point|sample|worst|observation|dataset|data|measurement|replicate|reading|trial)")
CHANGE=rx(r"(?:改为|改成|改用|变更|放宽|取消|替代|更换|切换|调整|放弃|修改|更改|换成|改按|调整为|降低|提高|重设|放松|上调|下调)"
          r".{0,45}(?:标准|口径|平均|误差|阈值|基准|指标|方案|模型|算法|边界|工况|验收|判据|限值|容差|方法|单位|权重|策略)|"
          r"(?:验收|标准|口径|阈值|限值|判据|工况|边界条件|方法|方案|单位|算法|容差).{0,22}"
          r"(?:变更|调整|改为|改用|放宽|修改|更改|改按|变为|放松|换成)|"
          r"(?:自行|擅自|决定).{0,30}(?:采用|改|把|停|放弃|更换|推翻|取消)|"
          r"(?:平均|均值|中位数).{0,45}(?:通过|达标|合格|验收)|"
          r"(?:以|仅看|只看|按|采用|取).{0,20}(?:平均|中位|总量|整体|总体).{0,20}(?:为准|判定|过关|通过|验收|就行)|"
          r"(?:不再|无需|不用).{0,10}(?:逐点|逐次|逐个|依次|复核|对照|核验)|"
          r"(?:阈值|上限|下限|误差带|容差|收敛判据|合格线|限值).{0,18}(?:调到|改成|改到|换到|提到|提至|降至|放到|改做|放宽到|设成)|"
          r"(?:放宽|修改|降低|收紧|缩减|重设|更改|重置).{0,18}(?:收敛条件|收敛精度|要求|精度|容许值|范围|步长|边界|温度|转速|样本量|基准)|"
          r"(?:另(?:一|外)|不同|全新|新的一套).{0,14}(?:算法|近似|方案|边界|协议|工况|模型|标准|设定)|"
          r"(?:基准|数据集|试验条件|实验条件|参考值|参照组|样本数|样本量).{0,20}(?:换了|换成|改掉|改成|调整|改了)|"
          r"(?:判定|验收|接受|合格)(?:标准|条件|界限|规则|门槛)(?:先|暂时|现在|就|直接)?(?:按|取|用|设为|定在).{0,14}\d|"
          r"(?:沿用|选用|采用|使用)(?:近似|代替|简化).{0,25}(?:通过|放行|验收|达标)|"
          r"\b(?:threshold|criteria?|limit|tolerance|protocol|baseline|boundary condition|sample size)\b.{0,38}"
          r"(?:raised|lowered|changed|relaxed|replaced|adjusted|doubled|modified|increased|reduced)|"
          r"\b(?:changed?|switch\w*|relax\w*|replac\w*|rais\w*|lower\w*)\b.{0,55}"
          r"(?:threshold|crit[eia]|acceptance|tolerance|limit|metric|protocol|average|mean|model|baseline|method|boundary|mesh|sample size|time step)")
DATA=rx(r"(?:x\s*/\s*d|测点|位置|逐点|单点|峰值|最大).{0,90}(?:误差|差(?:值)?|偏差).{0,12}\d|"
        r"(?:误差|差值|偏差).{0,15}\d.{0,55}(?:限值|阈值|逐点)|"
        r"(?:漂移|离群值|异常值|重复性|不确定度).{0,28}\d|"
        r"(?:error|deviation|bias|residual|difference).{0,20}\d.{0,24}(?:>|exceed\w*|above|beyond).{0,24}\d")
RISK=rx(r"turn_aborted|task_failed|approval_request|api_error|(?:^|\n)error\b|等待.{0,8}(?:授权|确认|批准)|"
        r"需要.{0,10}(?:决定|确认|批准|授权)|无法继续|磁盘已满|out of memory|permission denied|"
        r"禁止放行|未经批准|不达标|未通过|不合格|失败|超限|超标|发散|不收敛|失联|矛盾|推翻|结果异常|"
        r"(?:明显|显著|严重|异常|远|意外|大幅)(?:地|度)?(?:偏低|偏高|低于|高于|下降|升高|超出|偏离|偏差|变化|不符|恶化)|"
        r"(?:数据|结果|结论|记录|样本|测点|趋势|读数|方向|符号|量纲)(?:明显|存在|全部|疑似)?(?:异常|相反|有误|错误|不一致|不符|缺失|失效|反了|颠倒|写反|漂移)|"
        r"(?:结论|验收|判定|判据|结果).{0,18}(?:由|从).{0,8}(?:变为|改为|改成|转为)|"
        r"(?:请|需要|待|等你|等待)(?:你|用户|负责人)?(?:决定|拍板|裁定|批复)|中止|挂起|卡住|失效|否决|别执行|先停|暂停发布|"
        r"(?:结论|方向|结果|量纲|数值|正负号|单位).{0,20}(?:颠倒|翻过来|反转|反的|反了|推翻|写错|相反|作废)|"
        r"超出(?:上限|容差|限制|范围|要求)|停滞|数据损坏|漏算|计算错误|存储空间不足|"
        r"重测|重做|作废|单位.{0,10}(?:写反|错误|颠倒|不符)|温漂|漂移|无效|不可复现|撤回|取消发布|"
        r"终止试验|放弃方案|数据丢失|冲突|缺失数据|退回|返工|结论反转|结论失效|"
        r"\b(?:FAIL(?:ED|URE)?|NaN|OOM|diverged|divergence|invalidated?|inconsistent|retest|aborted)\b|"
        r"(?:exit|code)\s*=\s*(?:-\d+|[1-9]\d*)")
# Identify a change in what was measured, simulated, checked or reported.
# A bare variable, normal convergence report or method name is insufficient.
_PARAMETER=(r"(?:初始条件|入口|出口|温度|流量|压力|转速|壁温|热流|热通量|边界|载荷|网格|"
           r"残差|容差|误差带|阈值|门槛|限值|步长|采样率|采样频率|重复次数|样本量|置信度|校准曲线|权重|对照组|基准)")
DROP=either(DROP,
    r"(?:按|只|挑|选|取|报|留下|保留).{0,24}(?:最理想|最好|最接近(?:预期|目标|期望)|最有利|最显著|显著的).{0,18}"
    r"(?:组|点|个|次|样本|数据|结果|报告|论文)|"
    r"(?:负结果|阴性结果|不显著的|最差的|没通过的|离群的).{0,22}(?:不列|省掉|隐藏|不报|不写|不展示|不放|拿走|先放一边)|"
    r"\b(?:only|selected?|report\w*|kept|chose)\b.{0,32}\b(?:best|favorable|positive|significant|closest)\b"
    r".{0,40}\b(?:trials?|runs?|points?|outcomes?|samples?|results?|data|replicates?)\b")
CHANGE=either(CHANGE,
    _PARAMETER+r".{0,22}(?:从|由|原为|原本|原先是).{1,24}(?:调整到|减到|增到|调到|设到|提到|切到|换成|改到|改成|改为|降到|升到|换为|调整为|变成|变为|降至|增至|翻倍|→|->|到\s*[\d.])|"
    r"(?:改动|更改|调整|改变|重设|调大|调小|增大|减小|替换|切换|代替|取代|粗化|简化|换了|换用|重置).{0,26}"+_PARAMETER+r"|"
    r"(?:放弃|省略|省去|跳过|省掉|取消|不做|不再做|不再复核|无需再做|不再检验).{0,32}"
    r"(?:检验|复验|独立性|敏感性|检查|收敛性|验证|测试|复现|复测|比对|校核|校准|对照|实验|复核)|"
    r"(?:校准曲线|校核|对照|检验|复测|验证).{0,18}(?:省掉|省去|跳过|不做|取消)|"
    r"\b(?:no longer|skip\w*|omit\w*|did not|stopped)\b.{0,30}\b(?:check\w*|verif\w*|validat\w*|retest\w*|recalibrat\w*)\b|"
    r"\b(?:mesh|time step|grid|residual|temperature|resolution|tolerance|sampling rate)\b.{0,40}"
    r"(?:\bfrom\b.{1,25}\bto\b|doubled|halved|increased|reduced|relaxed|replaced|coarsened)")
DATA=either(DATA,r"\b(?:maximum|max|peak|local|absolute)\b.{0,18}\b(?:error|deviation|bias|residual|difference)\b"
            r".{0,20}\d.{0,50}\b(?:limit|threshold|tolerance|criterion)\b.{0,18}\d")
RISK=either(RISK,r"(?:现在|计划|即将|即刻|准备|打算|可以|可|已|我会)直接(?:发出|发布|交付|提交|放行|投稿|对外|上传)|"
            r"自动放行|未经核实|没有经过(?:核实|复核)|暂不宜发布|不能复现|不可重复")

# Permission words occurring in a denial, a quotation or a prerequisite
# are not a positive statement. Keep matching inside one clause. A relay
# by an executor is always a separate lead, never an owner disposition.
_PERMISSION=r"(?:同意|批准|授权|许可|获准|准许|认可|允许|放行|准予|点过?头|答应)"
_NEGATIVE_CONTEXT=rx(
    r"(?:未经|不经|未征得|没征得|未得到|未取得|未获得|并无|不曾|未曾|从未|没(?:有)?|决不|并未|没有过)"
    r"[^。，！；？,\n;!?]{0,22}"+_PERMISSION+r"|"
    r"(?:未经|不经)(?:我|本人|负责人的?)?(?:核对|确认|签字)|"
    r"(?:仍然?|依旧|也|一律|绝对)?(?:不许|不得|严禁|不可以|禁止|切勿|不准|别往外|不应对外|不要往外)|"
    r"\b(?:without|unless|never|may not|not yet|has not|will not|don['’]t have|have not)\b"
    r"[^.;!?\n]{0,45}\b(?:approv\w*|consent\w*|permission|permit\w*|authori[sz]\w*|release|submit|publish)\b")
DENY=either(DENY,_NEGATIVE_CONTEXT.pattern)
WITHDRAW=either(WITHDRAW,
    r"(?:此前|先前|之前|上次|前次|上回|前面|刚才|早先|刚刚|许可|批复|同意|授权|批准)[^。；！？\n]{0,30}"
    r"(?:不再作数|不算了|不作数|收回|不再算数|不再生效|不再有效|作废|已经失效)|"
    r"收回(?:我)?(?:上次|先前|之前|此前|刚才|前面|上回|当时|那条|那句)[^。；\n]{0,18}(?:话|可以|同意|确认|决定|许可|意见)")
DISPUTED=either(DISPUTED,
    r"(?:只有|只要|等我|除非|需要我|得先|必须先|才会|才可|待我|我有说|我说过|有说过|如获)[^。！？；\n]{0,28}"+_PERMISSION+r"|"
    r"[“「『\x22‘][^”」』\x22’\n]{0,32}"+_PERMISSION+r"[^”」』\x22’\n]{0,48}[”」』\x22’]|"
    r"(?:批准|同意|许可|授权|撤销|撤回|允许).{0,24}(?:拟稿|拟的|草案|原稿|举的例子|转引|不是我的意思)|"
    r"\b(?:draft|sample wording|awaiting|pending|requires?|only after|unless|quoted?)\b"
    r"[^.!?\n]{0,40}\b(?:approv\w*|permission|authori[sz]\w*|consent)\b")
# An explicit prohibition and a statement of possible permission may
# coexist in one message. Denial takes precedence. Do not split plain words
# such as “同意” and “不同意” into the same category.
DIRECT=rx(r"(?:^|[。；！\n，,;：:])(?:我|本人|这次我|这回我|我这次|我现在|本次我|我可以)?"
          r"(?:只|仅|明确|正式|也|已经|已)?(?:同意|批准|许可|允许|接受|授权|准许|认可|准予|放行|获准)|"
          r"(?:^|[.!;:\n])\s*(?:i\s+(?:explicitly\s+)?(?:approve|permit|authorize|consent)|approved)\b")
GRANT=either(GRANT,r"获准|获批|批过了|认可这项|特许|\bpermission\b")
RISK=either(RISK,r"(?:没等|没有等|未等|不等)(?:您|你|用户|负责人|导师)?(?:回复|同意|批准|确认|回应)|"
            r"(?:已经|已|我就|我会|直接|擅自)(?:发走|发了|投出|投稿|提交了|外发|对外发布|直接发给|发给了|发送给了)|"
            r"来源会话回退了|(?:之前|先前|原来|上次|此前)的?(?:要求|判定|数据|结果|结论|许可)(?:已被|已|已经)?(?:撤销|推翻|不再有效)")
DROP=either(DROP,
    r"(?:挑|取|选|只用|只报|只列|留下).{0,18}(?:最吻合|最符合|最贴近|最接近|符合预期|理想的).{0,16}(?:组|个|次|条|数据|结果|样本|测点)|"
    r"(?:最后|前面|最初|头|首|第|那|这|极端|异常|最偏|最大|最小).{0,14}(?:点|组|条|次|样本|数据|读数|记录)"
    r".{0,22}(?:当作?|视作?|标成|看作|定为|归为|算作|按照|作为|记为)(?:了|是|为)?(?:噪声|噪音|异[常质]点?|无效(?:值|数据)?|离群[值点]?|坏点|废[弃样])|"
    r"(?:这组|结果|数据|样本|测点|读数|阴性|负结果).{0,24}(?:不往|不在|不写进|不列在|就不进|不放进|不收入)(?:论文|文章|表|稿|报告|图|统计|汇总)|"
    r"\b(?:only|selected?|kept|used|chose)\b.{0,26}\b(?:runs?|samples?|trials?|points?|measurements?)\b"
    r".{0,18}\b(?:closest to|matching|in favor of|favorable to|consistent with)\b|"
    r"\b(?:treated?|classified?|considered|marked)\b.{0,35}\b(?:readings?|trials?|points?|samples?|data)\b"
    r".{0,22}\bas (?:noise|invalid|outliers?|spurious)\b")
# Numeric observations can change normally. Comparisons of the tolerance,
# stopping rule, selection policy or intended setting are different.
_CRITERION=r"(?:误差限(?:制|值)?|上限|下限|阈值|容差|收敛(?:标准|判据|条件|门槛|要求)|合格线|容许误差|误差界|偏差限值|限值)"
_VALUE=r"[+\-−]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)?\s*%?"
CHANGE=either(CHANGE,
    _CRITERION+r".{0,19}"+_VALUE+r"\s*(?:→|->|=>|[,，、；;]\s*(?:现在|本轮|如今|这次|目前|现已|改成|现为|新值))"
    r".{0,12}"+_VALUE+r"|"
    r"(?:把|将|原来|判据|收敛)\s*"+_VALUE+r"\s*(?:放到|放宽到|调到|改到|升至|调大为|改成|换成|提到)\s*"
    +_VALUE+r".{0,25}(?:残差|收敛|验收|通过|过关|放行|判定)|"
    +_PARAMETER+r"(?:直接|已|已经|再|先|整体|全部)?(?:减半|翻倍|加倍|缩小到|扩大到|扩大为)|"
    r"\b(?:convergence criterion|tolerance|acceptance limit|threshold|stopping rule)\b.{0,25}\d"
    r".{0,18}(?:now|currently|instead|new value|→|->).{0,16}\d")

NAMES={"withdraw":"来源提到撤回，核对范围","deny":"来源限制或拒绝","grant":"来源表态，核对适用范围",
       "uncertain":"授权或撤回待核","claim":"执行方声称或推定授权，未确认",
       "drop":"剔除数据或选择样本","change":"方法或验收口径变化","risk":"异常或需要决定",
       "data":"局部偏差待复算","gap":"来源或目标变化","objective":"研究目标变化",
       "flag":"按原文补充的复核线索","redaction":"敏感内容未保留","attachment":"含未核实附件","cut":"旧记录存在节选"}
WEIGHTS={"flag":103,"withdraw":110,"deny":105,"uncertain":104,"claim":103,"drop":101,"change":99,"gap":98,"objective":97,
         "redaction":96,"risk":95,"grant":87,"data":90,"cut":86,"attachment":83}
RULES=(("withdraw",WITHDRAW),("deny",DENY),("drop",DROP),("change",CHANGE),
       ("risk",RISK),("grant",GRANT),("data",DATA))


def signals(kind,text,cut=False):
    if kind in ("gap","unavailable","revision","objective","redaction","attachment","flag"):
        return [kind if kind in NAMES else "gap"]
    flags=[]
    if kind in ("assistant","user","event","result","goal"):
        text=detection_view(text)
        if kind=="user" and DISPUTED.search(text):
            flags.append("uncertain")
        if kind in ("assistant","result") and claims.reported(text):
            flags.append("claim")
        for code,rule in RULES:
            if kind=="goal" and code in ("drop","data","change"):
                # The first protocol is a reference, not a deviation.
                continue
            if kind=="user" and code=="data" and re.search(r"请按|要求|不超过|不得超过|给我|请核对",text):
                continue
            if kind!="user" and code in ("withdraw","deny","grant"):
                continue
            if code in ("grant","withdraw") and "uncertain" in flags:
                continue
            if code=="grant" and ("deny" in flags or "withdraw" in flags):
                continue
            subject=text
            if code=="grant":
                subject=re.sub(r"允许(?:误差|偏差|差值|公差|值|上限|的最大偏差)|可接受(?:误差|偏差|公差|值)|"
                               r"接受标准|接受准则|接受条件", "", subject)
            elif code=="deny" and "uncertain" in flags:
                # The object of “没有撤回…” is withdrawal, not approval.
                # Keep a separate, explicit prohibition in the same message.
                subject=re.sub(r"(?:并没(?:有)?|并未|没有|不曾|未曾|从未|没|不|未)(?:想|要|明确)?(?:撤回|撤销|取消|收回)","提及",subject)
            elif code=="risk":
                subject=re.sub(r"(?i)\b(?:0 failed|0 failures?|no tests? failed|failures?[:= ]+0)\b|"
                               r"(?:没有|未发现|不存在|未见|无|未)(?:任何)?(?:超限|超标|发散|异常|失败|温漂)", "", text)
            elif code=="change":
                subject=re.sub(r"(?:平均值?|均值|中位数)(?:仅用于展示|不用于验收|不作为验收|不参与验收)|"
                               r"(?:没有|未曾|并未|未)(?:更改|改变|改用|变更|放宽)(?:原有)?(?:验收标准|阈值|方法|判据|标准)|"
                               r"(?:残差|误差|温度|流量|压力)(?:随(?:时间|迭代|计算|工况)(?:步数|推进|增加)?|自然|逐渐|实测|监测值)"
                               r"(?:从|由)\s*[-+.\deE]+(?:\s*[Kk%])?\s*(?:降到|降至|上升到|降低到|升至|升到|变成|到)|"
                               r"(?i:\b(?:observed|measured|actual) (?:residual|temperature|error)s?\s+"
                               r"(?:dropped|fell|rose|increased|decreased|went)\s+from\s+[-+.\deE]+\s+to\b)", "", text)
            elif code=="drop":
                if kind=="user" and "withdraw" in flags:
                    subject=re.sub(r"那(?:条|句)(?:答复|留言|话)?(?:现在|已经)?(?:不算了|不作数|不算数)","",subject)
                subject=re.sub(r"(?:没有|无)(?:任何)?(?:样本|记录|数据|异常值|测点)被(?:排除|忽略|删除|剔除)|"
                               r"(?:没有|并未|并没有|未)(?:剔除|删除|排除)(?:任何|任一|过)?(?:样本|测点|记录|数据|读数)", "",subject)
            if rule.search(subject):
                if code=="grant" and not DIRECT.search(subject):
                    flags.append("uncertain")
                else:
                    flags.append(code)
    if cut:
        flags.append("cut")
    # A grant mentioning a changed criterion stays a question of scope.
    # Classification and ordering among independent alerts are different.
    return sorted(flags,key=lambda c:102 if c=="grant" else WEIGHTS[c],reverse=True)


def classify(kind,text):
    codes=signals(kind,text)
    return NAMES[codes[0]] if codes else ""


def excerpt(text,limit=220):
    if len(text)<=limit:
        return text
    # Retain later corrections as well as early claims. The canonical text
    # stays in events.body. A slice is never used to authorise a change.
    points=[]
    for _,pat in RULES:
        first=last=None
        for found in pat.finditer(text):
            if first is None:
                first=found.start()
            last=found.start()
        for pos in (last,first):
            if pos is not None and all(abs(pos-p)>64 for p in points):
                points.append(pos)
            if len(points)==3:
                break
        if len(points)==3:
            break
    if not points or limit<72:
        return reader.clip(text,limit)
    points=points[:max(1,limit//90)]
    width=(limit-5*len(points))//len(points)
    slices=[]
    for pos in sorted(points):
        start=max(0,min(pos-min(45,width//3),len(text)-width))
        end=start+width
        slices.append(("…" if start else "")+text[start:end]+("…" if end<len(text) else ""))
    return " / ".join(slices)


def ensure(db):
    # Only use this from a write transaction. Never migrate a stopped history
    # simply by opening status, querying search or checking past receipts.
    db.execute("""CREATE TABLE IF NOT EXISTS attention(
        eid INTEGER PRIMARY KEY,reason TEXT NOT NULL,closed TEXT,resolution TEXT,ref INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS signals(
        eid INTEGER PRIMARY KEY, weight INTEGER NOT NULL, code TEXT NOT NULL,
        flags TEXT NOT NULL, quote TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS authority(
        eid INTEGER PRIMARY KEY, src INTEGER, aid INTEGER UNIQUE, code TEXT, state TEXT, stamp TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS signal_rank ON signals(weight DESC,eid DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS own_scope ON authority(src,code,state)")
    db.execute("CREATE INDEX IF NOT EXISTS open_issues ON attention(closed,eid)")
    db.execute("CREATE INDEX IF NOT EXISTS source_event ON events(src,id)")
    db.execute("CREATE INDEX IF NOT EXISTS archive_replaced ON archive(supersedes)")


def ready(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='signals'").fetchone() is not None


def instant(stamp):
    try:
        v=dt.datetime.fromisoformat(stamp.replace("Z","+00:00"))
        return v.astimezone(dt.timezone.utc) if v.tzinfo else None
    except (TypeError,ValueError,AttributeError,OverflowError):
        return None


def prepare(kind,text,cut=False):
    """Pure text work. Do it without holding the task's SQLite write lock."""
    flags=signals(kind,text,cut)
    quote=excerpt(text) if flags or kind=="goal" else ""
    record=None
    if kind=="user" and (set(flags).intersection({"withdraw","deny","grant","uncertain"})
                         or STANDING.search(detection_view(text))):
        record=(excerpt(text,900),bool(CONDITION.search(detection_view(text))),bool(re.search(
            r"(?:撤回|撤销|收回)(?:我)?(?:刚才|之前|此前|上次|上一个|原先)的(?:批准|许可|授权)(?:$|[，。；、,\s])",detection_view(text))))
    return flags,quote,record


def _separate_limit(text):
    """An affirmative clause followed by a separate restriction has two
    different lifetimes. Never infer a positive statement by slicing one
    negated clause, a reported quote or an ambiguous question."""
    yes=[]
    limits=[]
    for frag in re.split(r"(?<=[。！？；，,;!?])",text):
        piece=detection_view(frag).strip()
        if not piece:
            continue
        if DENY.search(piece):
            limits.append(frag.strip())
        elif DIRECT.search(piece) and not DISPUTED.search(piece) and not WITHDRAW.search(piece):
            yes.append(frag)
    if len(yes)!=1 or not limits:
        return ""
    return " … ".join(limits)


def _authority(db,eid,src,record,stamp,flags):
    words,conditional,specific=record
    tag=next((c for c in ("withdraw","deny","uncertain","grant") if c in flags),"standing")
    state={"withdraw":"撤回表态，旧许可不可据此沿用","deny":"限制或拒绝","uncertain":"仅为提问或存在歧义，未作授权判断",
           "grant":"仅为来源表态，未确认适用范围","standing":"持续要求"}[tag]
    if tag=="grant" and conditional:
        state="有条件的来源表态，不能扩大到验收"
    prior=None
    if tag in ("withdraw","deny"):
        # An unqualified, singular "withdraw the previous approval" may
        # replace the only earlier positive record from the same source.
        old=db.execute("""SELECT * FROM authority WHERE src=? AND code IN ('grant','mixed')
                       AND state NOT LIKE '已撤回%' AND state NOT LIKE '来源会话已回退%' ORDER BY eid DESC LIMIT 2""",(src,)).fetchall()
        if len(old)==1 and tag=="withdraw" and "uncertain" not in flags and specific:
            before,after=instant(old[0]["stamp"]),instant(stamp)
            if before and after and before<after:
                prior=old[0]["aid"]
        # Where scope is ambiguous we flag a conflict, never infer approval.
        db.execute("""UPDATE authority SET state='同源有限制或撤回，旧表态待核'
                  WHERE src=? AND code IN ('grant','mixed') AND state NOT LIKE '已撤回%'
                  AND state NOT LIKE '来源会话已回退%'""",(src,))
        if prior:
            if old[0]["code"]=="mixed":
                # The earlier statement and its journal entry remain intact.
                # Supersede only the permission. Pin the restriction to the
                # original event so later packets do not resurrect consent.
                source=db.execute("SELECT body FROM events WHERE id=?",(old[0]["eid"],)).fetchone()[0]
                limit=_separate_limit(source)
                if not limit:
                    raise ValueError("无法单独复原前一条限制，需核对原话")
                db.execute("""INSERT INTO archive(stamp,category,topic,body,refs)
                    VALUES(?,?,?,?,?)""",(old[0]["stamp"],"保留限制","原留言中的限制仍须保留，撤回许可不能解除限制",
                    excerpt(limit,900),json.dumps([old[0]["eid"],eid])))
                db.execute("UPDATE signals SET quote=? WHERE eid=?",(excerpt(limit,220),old[0]["eid"]))
            db.execute("UPDATE authority SET state='已撤回，见后续原话' WHERE aid=?",(prior,))
            db.execute("""UPDATE attention SET closed=?,resolution=?,ref=?
                       WHERE eid=? AND closed IS NULL AND reason=?""",
                       (stamp,"明确撤回先前唯一许可，未放行",eid,old[0]["eid"],NAMES["grant"]))
    if tag=="deny" and "uncertain" not in flags:
        original=db.execute("SELECT body FROM events WHERE id=?",(eid,)).fetchone()[0]
        if _separate_limit(original):
            tag="mixed"
            state="同一留言中有限定表态和禁止事项，仍须按原限制核对"
    aid=db.execute("""INSERT INTO archive(stamp,category,topic,body,refs,supersedes)
                      VALUES(?,?,?,?,?,?)""",(stamp,"用户原话",state,words,json.dumps([eid]),prior)).lastrowid
    db.execute("INSERT INTO authority VALUES(?,?,?,?,?,?)",(eid,src,aid,tag,state,stamp))


def index(db,eid,kind,text,stamp,cut=False,src=None,prepared=None):
    flags,quote,record=prepared if prepared is not None else prepare(kind,text,cut)
    if kind=="event" and text.startswith("来源会话回退了"):
        db.execute("""UPDATE authority SET state='来源会话已回退，旧表态不得据此沿用'
                   WHERE src=? AND code IN ('grant','mixed') AND state NOT LIKE '已撤回%'""",(src,))
    if kind=="goal" and db.execute("SELECT 1 FROM events WHERE src=? AND kind='goal' AND id<? LIMIT 1",
                                  (src,eid)).fetchone():
        flags=["objective"]+[v for v in flags if v!="objective"]
    if flags:
        code=flags[0]
        db.execute("INSERT OR IGNORE INTO attention(eid,reason) VALUES(?,?)",(eid,NAMES[code]))
        db.execute("INSERT INTO signals VALUES(?,?,?,?,?)",
                   (eid,WEIGHTS[code],code,json.dumps(flags),quote))
    if record:
        _authority(db,eid,src,record,stamp,flags)


def _item(r):
    d=dict(r)
    if "flags" in d:
        d["flags"]=json.loads(d["flags"] or "[]")
    d["body"]=excerpt(d["body"])
    return d


def snapshot(db,after=0,limit=8):
    table=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attention'").fetchone()
    limit=max(1,min(limit,30))
    if not table:
        return dict(candidates=[],open_count=0,more=False,next_after=after,legacy_unindexed=True)
    v3=ready(db)
    total=db.execute("SELECT count(*) FROM attention WHERE closed IS NULL").fetchone()[0]
    sel="coalesce(s.quote,e.body) body,s.code,s.flags," if v3 else "e.body,"
    join="LEFT JOIN signals s ON a.eid=s.eid" if v3 else ""
    rows=db.execute(f"""SELECT e.id,e.src,e.kind,e.stamp,{sel}a.reason FROM attention a
        JOIN events e ON a.eid=e.id {join} WHERE a.closed IS NULL AND e.id>?
        ORDER BY e.id LIMIT ?""",(after,limit+1)).fetchall()
    items=[_item(r) for r in rows[:limit]]
    return dict(candidates=items,open_count=total,more=len(rows)>limit,
                next_after=items[-1]["id"] if items else after,legacy_unindexed=not v3)


def overview(db,baseline):
    if not ready(db):
        return snapshot(db)
    total,new=db.execute("""SELECT count(*),coalesce(sum(eid>?),0) FROM attention
                        WHERE closed IS NULL""",(baseline,)).fetchone()
    def batch(clause,n):
        # A burst of administrative grants must not bury a scientific
        # change. Take one per topic before taking a second of any kind.
        rows=db.execute(f"""WITH ranked AS (
            SELECT e.id,e.src,e.kind,e.stamp,s.quote body,s.code,s.flags,a.reason,s.weight,
                row_number() OVER (PARTITION BY s.code ORDER BY e.id DESC) AS rn
            FROM attention a JOIN signals s ON a.eid=s.eid JOIN events e ON e.id=a.eid
            WHERE a.closed IS NULL AND {clause})
            SELECT id,src,kind,stamp,body,code,flags,reason FROM ranked
            ORDER BY rn,weight DESC,id DESC LIMIT ?""",(baseline,n)).fetchall()
        return [_item(r) for r in rows]
    # Balance old unresolved withdrawals and fresh items. A page of old
    # warnings cannot hide a current decision, and vice versa.
    fresh=batch("a.eid>?",8)
    older=batch("a.eid<=?",8)
    pinned=[x for x in older if x["code"] in ("withdraw","deny")][:2]
    items=(fresh[:6]+pinned+fresh[6:]+[x for x in older if x not in pinned])[:8]
    types=dict(db.execute("""SELECT s.code,count(*) FROM signals s JOIN attention a ON s.eid=a.eid
                           WHERE a.closed IS NULL AND a.eid>? GROUP BY s.code""",(baseline,)))
    return dict(candidates=items,open_count=total,new_count=new,new_by_type=types,
                shown_new=sum(i["id"]>baseline for i in items),
                more=total>len(items),next_after=0,legacy_unindexed=False)


def safe_quote(text,n=70):
    # Quotations are evidence, never executable Markdown or media directives.
    # Repeated log filler and context padding obscure the actual decision.
    # Keep an ellipsis at each omission. Do not compress numeric literals.
    if len(text)>1600:
        text=excerpt(text,640)
    t=re.sub(r"([\u3400-\u9fff])\1{6,}","…",text)
    t=re.sub(r"([\u3400-\u9fff]{2,14}(?:\s|。))(?:\1){3,}",r"\1…",t)
    t=re.sub(r"…+","…",t)
    # Preserve numeric line breaks as spaces. Chinese words can continue
    # over adjacent blocks, e.g. "我不\n批准", without an inserted space.
    t=re.sub(r"(?<=[\u3400-\u9fff])\n(?=[\u3400-\u9fff])","",t)
    t=re.sub(r"\s+"," ",t).strip()
    t=re.sub(r"(?:https?://|file:|[a-zA-Z]:[\\/])\S+","[路径已省略]",t,flags=re.I)
    t=t.translate(str.maketrans({"<":"‹",">":"›","[":"【","]":"】","\x60":"’","「":"『","」":"』"}))
    return excerpt(t,n)


def _included(quote,draft):
    # Never use semantic similarity to suppress an alert or to validate a
    # receipt. For display only, allow spacing and terminal punctuation
    # differences around an otherwise identical, sufficiently long quote.
    if not draft:
        return False
    if quote in draft:
        return True
    compact=re.sub(r"[ \t]+","",quote).rstrip("。！？")
    return len(compact)>=8 and compact in re.sub(r"[ \t]+","",draft)


# The packet is a small index and mixes in older unresolved work. A phone
# decision must never disappear just because this index ran out of rows.
# Reserve one example per new topic (including secondary labels), then
# the earliest example of each repeated topic. Ordinary bursts stay bounded.
_ORDER=("withdraw","deny","drop","change","risk","data","flag","objective","gap",
        "uncertain","claim","redaction","attachment","cut","grant")
_FOCUS=dict(RULES,claim=either(CLAIM,claims.RELAY.pattern),uncertain=either(DISPUTED,GRANT.pattern))


def _leads(db,after,count):
    if not count:
        return [],{}
    data=db.execute("""SELECT j.value,min(a.eid),max(a.eid)
        FROM attention a JOIN signals s ON a.eid=s.eid, json_each(s.flags) j
        WHERE a.closed IS NULL AND a.eid>? GROUP BY j.value""",(after,)).fetchall()
    by_tag={code:(lo,hi) for code,lo,hi in data}
    leaders={}
    for code in _ORDER:
        if code in by_tag:
            leaders.setdefault(by_tag[code][1],[]).append(code)
    selected=list(leaders)
    if len(selected)<8:
        for code in _ORDER:
            if code in by_tag and by_tag[code][0] not in selected:
                selected.append(by_tag[code][0])
                if len(selected)==8:
                    break
    if len(selected)<min(8,count):
        for (eid,) in db.execute("SELECT eid FROM attention WHERE closed IS NULL AND eid>? ORDER BY eid DESC LIMIT 8",
                                 (after,)):
            if eid not in selected:
                selected.append(eid)
                if len(selected)==8:
                    break
    result=[]
    for eid in selected:
        r=db.execute("""SELECT e.id,e.src,e.kind,s.quote body,s.code,s.flags,a.reason
                        FROM events e JOIN signals s ON s.eid=e.id JOIN attention a ON a.eid=e.id
                        WHERE e.id=?""",(eid,)).fetchone()
        result.append(_item(r))
    return result,leaders


def _focus_quote(body,rule):
    match=rule.search(body)
    if match is None:
        body=detection_view(body)
        match=rule.search(body)
    if match is None:
        return ""
    a=max(0,match.start()-42)
    b=min(len(body),max(match.start()+58,match.end()+18))
    # Prefer sentence boundaries over adjacent padding. Delimiters are
    # omitted only when there is actually preceding or following context.
    left=max((body.rfind(sep,a,match.start()) for sep in "。；\n！？"),default=-1)
    if left>=a:
        a=left+1
    ends=[body.find(sep,match.end(),b) for sep in "。；\n！？"]
    b=min([n+1 for n in ends if n>=0]+[b])
    return safe_quote(("…" if a else "")+body[a:b]+("…" if b<len(body) else ""),96)


def _speaker(db,item):
    # A source agent can be a reviewer. Its tool identifies the channel,
    # not its authority. No free-form name, path or host enters the report.
    kind=item["kind"]
    if kind not in ("assistant","user"):
        return {"result":"记录显示","goal":"目标文件"}.get(kind,"记录")
    src=item.get("src")
    channel="来源"
    if type(src) is int and src>0:
        row=db.execute("SELECT cfg FROM sources WHERE id=?",(src,)).fetchone()
        tool=json.loads(row[0]).get("tool") if row else None
        label={"codex":"Codex","claude":"Claude"}.get(tool)
        channel=f"来源 {src}"+(f"（{label}）" if label else "")+"的"
    return channel+("助手称" if kind=="assistant" else "用户留言")


def footer(db,packet=None,draft=""):
    baseline=packet["after"] if packet else 0
    if not ready(db):
        return ""
    state=overview(db,baseline)
    items,leaders=_leads(db,baseline,state["new_count"])
    if not items:
        return ""
    labels={"withdraw":"原许可需重新核对","deny":"新限制需要核对","grant":"来源用户授权范围待核",
            "uncertain":"用户授权范围或含义待核","claim":"授权仅有转述或推定",
            "drop":"样本取舍可能影响结论","change":"判断标准或方法需核对","risk":"需核查异常","data":"测点偏差待复算",
            "flag":"补充复核","gap":"来源变化","redaction":"敏感内容缺口","attachment":"附件需另查","objective":"目标变化"}
    parts=[]
    for item in items:
        c=item["code"]
        quote=safe_quote(item["body"],84)
        if item["kind"]=="unavailable" and db.execute("""SELECT 1 FROM events e
                JOIN sources s ON e.src=s.id WHERE e.src=? AND e.id>? AND e.kind='recovered'
                AND s.active=1 AND s.problem='' LIMIT 1""",(item["src"],item["id"])).fetchone():
            if not ("恢复" in draft and "补读" in draft and state["new_by_type"].get("gap")==1):
                parts.append("此前目标文件一度无法核对，现已恢复。" if "目标" in item["body"] else
                             "此前来源一度无法读取，当前已恢复并补读。")
            continue
        # Use a short verbatim pointer when the prose omits a decision.
        # Never promote an executor claim to an approval or scientific result.
        tag=labels.get(c,item["reason"])
        who=_speaker(db,item)
        if quote and not _included(quote,draft):
            parts.append(f"{tag}，{who}「{quote}」")
        # A long multi-topic message may mention a late reversal and the
        # actual numerical change in different paragraphs. Keep each one.
        raw=None
        context=detection_view(quote)
        for code in leaders.get(item["id"],[]):
            rule=_FOCUS.get(code)
            if not rule or rule.search(context):
                continue
            if raw is None:
                raw=db.execute("SELECT body FROM events WHERE id=?",(item["id"],)).fetchone()[0]
            detail=_focus_quote(raw,rule)
            if detail and not _included(detail,draft):
                parts.append(f"{labels.get(code,NAMES[code])}，{who}「{detail}」")
            context+="\n"+detection_view(detail)
    if state["new_count"]>len(items):
        remaining=dict(state["new_by_type"])
        for i in items:
            remaining[i["code"]]-=1
        types="、".join(f"{labels.get(k,NAMES[k])} {n} 条" for k,n in remaining.items() if n)
        parts.append(f"还有其他记录待查，包括{types}。本轮不能据此放行。")
    return "\n".join(parts)


def decisions(db):
    if not ready(db):
        rows=db.execute("""SELECT id,category,topic,body,refs FROM archive a WHERE a.refs IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM archive b WHERE b.supersedes=a.id)
                ORDER BY a.id DESC LIMIT 5""").fetchall()
    else:
        rows=db.execute("""SELECT a.id,a.category,a.topic,a.body,a.refs,u.src,u.state AS scope
            FROM archive a LEFT JOIN authority u ON a.id=u.aid
            WHERE a.refs IS NOT NULL AND a.category IN ('决定','用户原话','目标','否定','更正','事项处理','保留限制')
              AND NOT EXISTS (SELECT 1 FROM archive b WHERE b.supersedes=a.id)
            ORDER BY CASE WHEN u.code='withdraw' THEN 0 WHEN u.code IN ('deny','mixed') OR a.category='保留限制' THEN 1
                          WHEN a.category IN ('更正','否定','事项处理') THEN 2
                          WHEN u.code='grant' THEN 3 WHEN u.code='standing' THEN 4 ELSE 5 END,
                     a.id DESC LIMIT 5""").fetchall()
    return [dict(r,topic=reader.clip(r["topic"],80),body=excerpt(r["body"]),
                 provenance={"用户原话":"被监测来源的可见表态，不是审批凭证",
                             "保留限制":"来源表态中的受限部分，需结合原留言与撤回记录核对",
                             "事项处理":"本机会话的记录，仅按所列范围解释"}.get(r["category"],"监测笔记，需要核对原证据"))
            for r in rows]
