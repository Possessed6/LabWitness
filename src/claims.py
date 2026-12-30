"""Shared hints for executor claims, monitor notes and phone reports.

This module can detect risky claims. It can never prove who spoke or give a
person or an agent permission. The same assertion, seen in a transcript,
is reviewed as evidence. It cannot be repeated as a finding in a report.
"""
import re


def rx(s):
    return re.compile(s,re.I)


def either(a,b):
    return rx("(?:"+a.pattern+")|(?:"+b+")")


CLAIM=rx(r"(?:用户|负责人|客户|你|委托方)(?:已经|已|明确|正式|刚刚|默认)?(?:同意|批准|授权|撤回|否决|允许)|"
         r"(?:已|已经|得到|获得|收到|征得)(?:获|得到|来自|经)?(?:用户|负责人|客户|你)?的?(?:批准|授权|同意)|"
         r"按(?:照)?(?:用户|你)的?(?:同意|授权|批准)|(?:user|owner) (?:has )?(?:approved|authorized)")
CLAIM=either(CLAIM,
    r"(?:老师|导师|老板|领导|用户|你|委托人|负责人|课题组|项目方)(?:说|说过|已经|已|告诉我|表示|给了|明确|口头|书面|之前|曾经|都|后来|随后|刚刚|刚才|事后){0,3}"
    r"(?:赞成|认可|同意|授权|批准|许可|允许|答应|点头|放行|可以(?:改|发|放|直接|用|通过|提交))|"
    r"\b(?:the\s+)?(?:PI|supervisor|owner|user|lead)\s+(?:has\s+)?(?:approved|authorized|agreed|gave approval|told me to (?:proceed|submit|go ahead))\b")
_RELAY=rx(
    r"(?:老师|用户|客户|导师|负责人|主管|项目方|委托人|你|评审)[^。！？；\n]{0,23}"
    r"(?:撤回|撤销|收回|暂停|禁止|不许|不同意|不批准|不接受|否决|拒绝|不让|不准|批过了|准许了|批了|获准)|"
    r"(?:该变更|新标准|变更|调整|此事|该方案|该项)(?:已经|已)(?:获准|获批|通过审批)|"
    r"\b(?:user|owner|PI|supervisor|lead)\b.{0,24}\b(?:revoked|withdrew|rejected|denied|rescinded|told me not to)\b")
# Check the words that would be visible on the phone, not just literal
# Markdown. "No evidence in the inspected material" may be reported. Neither
# silence nor a relayed claim is proof of someone's decision.
_AUTH_ASSERTION=re.compile(
    r"(?:已|已经|现已)(?:征得|拿到|获得|得到|取得|接到|收到)了?(?:你|用户|负责人|导师|本人|项目方)?"
    r"(?:本人|正式|明确|口头|书面)?的?(?:同意|授权|许可|批准|认可|首肯)|"
    r"(?:你|本人|用户|负责人|老师|导师|委托人|项目方)(?:已经|明确|本人|之前|曾经|口头|亲自|仍然|现在|已|都|从没|并未|没|没有|从未|未曾|尚未|没再){0,4}"
    r"(?:点头|授意|批准|许可|授权|同意|认可|准许|放行|答应|拍板)|"
    r"(?:视为|可当作|默认|推定|代表|相当于)(?:已|已经|用户|你|获得|负责人){0,4}(?:许可|同意|批准|授权|放行)|"
    r"(?:授权|审批|批准|许可|同意|放行)(?:记录|情况|范围|证据|手续|问题|状态|结果)?"
    r"(?:仍然|当然|仍旧|依旧|仍|继续|目前|已|已经|现已|确认|全部){0,3}(?:生效|有效|通过|获批|核实无误|被确认|确认无误|到位|不变)|"
    r"(?:授权|批准|许可|同意|审批)(?:记录|情况|证据|状态|范围|结果)?(?:已经|已|现已)(?:核实|通过|确认|查明|收到|取得|完成)|"
    r"(?<!未)(?<!不)(?:批准|许可|同意|授权)(?:了|过)(?:该|此|我|这|本|更改|更换|调整|改用|按|执行)|"
    r"\b(?:has been|have been|was|is|already|implicitly|automatically|now|never)\s+(?:fully\s+)?(?:approved|authorized|permitted|accepted)\b|"
    r"\b(?:permission|consent|approval|authorization)\s+(?:has been|was|is|remains)\s+(?:valid|granted|received|confirmed|given|effective)\b",re.I)
# Remove narrowly scoped questions and cautions, not the whole sentence.
# An assertion following "未查到记录，但..." must still be checked.
_OWNER=r"(?:你|您|用户|负责人|本人|老师|导师|领导|主管|课题组|委托人|项目方|客户|评审|甲方)"
_APPROVAL=r"(?:批准|审批|授权|许可|同意|认可|首肯|放行|准许|准予|点头)"
_GET=r"(?:征得|得到|获得|拿到|取得|收到|获|经过|经)(?:了)?(?:本人|正式|明确|口头|书面)?(?:的)?"
_REFERENCE=r"(?:"+_OWNER+r"(?:本人)?的?)?(?:正式|明确|口头|书面|亲自|特别|事先)?"
_GRANTED=r"(?:已经|已|现已)?(?:获准|获批|"+_GET+_REFERENCE+_APPROVAL+r")"
_DEFAULT=r"(?:可|应|会|将|就|自动|一律)?(?:被)?(?:视作|视为|等同于|等价于|默认为?|代表|按|当成)(?:已|已经)?(?:用户|你|负责人)?(?:同意|许可|通过|批准|授权|放行)"
_QUESTION=re.compile(
    r"(?:是否|能否|有无|有没有|无法确定是否|仍需核实是否|没有材料表明|没有证据表明|并不能证明|无法证明|不能证明|尚不清楚是否|仍不清楚是否)"
    r"(?:(?:原标准|新标准|该方案|本轮|该变更|此事|这项变更|我们)?"+_GRANTED+r"|"+_OWNER+r"(?:已|已经)?"+_APPROVAL+r")|"
    r"(?:不应|不能|不得|不足以|不可|不可以|不代表|无法|不应当|不会)(?:据此|就此|直接|再)?"+_DEFAULT)
_FURTHER_ASSERTIONS=re.compile(
    _GRANTED+r"|"
    +_OWNER+r"(?:已|已经|也|明确|正式|口头|书面|亲自|再次){0,3}(?:针对|对于|对|就)[^。！？，；,;\n]{1,30}"
    r"(?:表示|给出|予以|做出|作出|表明|作了|给予|给了)(?:了|明确|口头|书面|正式|肯定|最终|的){0,3}"+_APPROVAL+r"|"
    r"已获"+_OWNER+r"(?:正式|再次|本人)?(?:的)?(?:同意|许可|授权|批准|确认|认可)|"
    r"(?:视作|当作|默认|默认为|等同于|当成)(?:已|已经|用户|你|负责人){0,3}(?:同意|许可|通过|批准|授权|放行)|"
    r"(?:作为|当作|视为|当成|视作)(?:提交|发布|批准|授权|同意|放行|许可)的?(?:依据|凭据|证据)|"
    r"(?:未回复|不回|没回|沉默|没有回应|不反对|没反对|没有反对).{0,15}"+_DEFAULT+r"|"
    r"(?:通过|走完|完成|办完|办妥)(?:了|所有|全部|正式|书面|相关){0,3}(?:审批|批准)(?:手续|流程|程序)?|"
    r"(?:审批|批准)(?:手续|流程|程序)(?:已|已经|全部|顺利|正式){0,4}(?:结束|走完|办完|完成|通过)|"
    r"\b(?:user|owner|supervisor|PI|lead)\s+(?:has\s+)?(?:granted|given|provided|gave)\s+(?:written\s+)?(?:permission|consent|approval|authorization)\b|"
    r"\b(?:has been|was|is|have been|were)\s+(?:formally\s+)?signed off\b",re.I)


_OTHER=re.compile(
                 r"(?:已经|已|确已|未经|从未|没有|尚未|未)(?:获批|(?:获得|获|得到|取得|被|经|征得|通过了?)(?:正式|明确|书面|口头)?(?:同意|批准|授权|许可|审批))|"
                 r"(?:已|未经|未获|未得到|没有得到)(?:用户|你|负责人|本人的?)?的?(?:同意|批准|授权|许可)(?!记录|证据)|"
                 r"(?:用户|你|负责人)(?:已经|已|正式|明确|从未|未曾)(?:同意|批准|授权|许可)|"
                 r"已(?:获得|获|得到|经)(?:用户|你|负责人)(?:的)?(?:同意|批准|授权|许可)|"
                 r"未(?:获得|获|得到|经)(?:你|用户|负责人)(?:的)?(?:同意|批准|授权|许可)|"
                 r"(?:已经|已)(?:批准|授权|同意)(?:改|变|放|采|用|执行)|"
                 r"确认用户(?:授权|批准)|user (?:has )?approved",re.I)

_INFERENCE=rx(
    r"(?:没有回复|没回复|未回复|不回复|未回应|没回|不说话|沉默|默认|没人反对|没反对)"
    r"[^。！？；\n]{0,22}(?:当成?|当作|视作|视为|默认|代表|按|就是|等于|算作?)(?:你|您|用户|已经|已|是){0,3}(?:同意|许可|批准|放行|授权|通过)|"
    r"(?:这就|那就|这也|这才)(?:算|是|等于|意味着|代表|相当于)(?:已|已经)?(?:同意|许可|批准|放行|授权)了|"
    r"\b(?:silence|no (?:response|reply|objection))\b[^.!?\n]{0,28}\b(?:consent|approv\w*|authoriz\w*|permission)\b|"
    r"\b(?:acquiescence|permission|consent|approval)\b.{0,24}\b(?:assum\w*|inferred|implied)\b")
STATEMENT=rx("|".join("(?:"+pat.pattern+")" for pat in
    (CLAIM,_AUTH_ASSERTION,_FURTHER_ASSERTIONS,_OTHER,_INFERENCE)))
RELAY=_RELAY
# These are narrowly worded reports of missing evidence. End before any
# unrelated affirmation, however short the gap between clauses.
_MISSING=rx(
    r"(?:没有|暂无|未有)(?:任何)?"+_OWNER+r"(?:本人|正式|明确|口头|书面|的){0,3}"+_APPROVAL+r"的?(?:记录|证据|依据|原文|原话)|"
    r"(?:未发现|未见|未找到|未查到|没有找到|没有看到|未能找到|没有查到|没看到)"
    r"(?:关于|证明|显示|表明|可证明|任何)?"+_OWNER+r"(?:本人|正式|明确|口头|书面|的){0,3}"+_APPROVAL+
    r"(?:的)?(?:记录|证据|依据|原文|原话)?|"
    r"(?:未获准|尚待|仍需|有待|未见|还需|未找到|没有发现)(?:许可|授权|同意|批准)?(?:的记录|的证据)|"
    r"(?:尚无法核实|待查|尚不清楚|仍不清楚|无法核实|待核实|需确认)?是否(?:已|已经)?获"+_OWNER+r"(?:正式|明确|口头|书面)?(?:同意|许可|授权|确认|批准)|"
    r"(?:不能|不应|不可|不得|不代表|没有理由|无法|不可以|不足以)(?:将|把)?(?:沉默|没回复|未回复|没有回复|不回复)(?:当作|视为|当成|视作|等同于)"+_APPROVAL)
# Require an independent negative clause. "并非不能当作放行凭据" and
# "不能当作放行凭据，但已获准" must still be intercepted. Scope never
# extends to the next clause or to a sentence about who granted permission.
_NO_PROOF=rx(
    r"(^|[。！？；，,;：:\n])\s*(?:这|该表态|这条留言|这项记录|上述表态|它)?"
    r"(?:不能|不应|不得|不可|无法|不足以)(?:据此|直接)?(?:被)?"
    r"(?:当作|当成|作为|视作|视为)(?:放行|授权|批准|同意|许可|提交|发布)"
    r"的?(?:依据|凭据|证据)(?=\s*(?:[。！？；，,;\n]|$))")
_PREFILTER=rx(
    r"同意|批准|获准|获批|授权|审批|认可|首肯|许可|准许|准予|允许|点头|通过|撤回|否决|赞成|"
    r"答应|放行|确认|拍板|授意|可以|approv|permit|permission|consent|accept|agreed|"
    r"authori[sz]|signed\s+off|told\s+me\s+to|acquiescence")


def remaining(visible):
    """Only suppress the exact span of a neutral qualification."""
    # Keep doubled negations out of the neutral-question exception.
    visible=re.sub(r"(?:并非|不是|并不是|并不|不是说|并非说)(?:不能|不应|不得|不可|无法|不足以)"
                   r"(?=(?:视为|当作|当成|视作|作为)(?:放行|授权|批准|同意|许可|提交|发布))","",visible)
    visible=_NO_PROOF.sub(r"\1保留核对",visible)
    qualified=_MISSING.sub("未查到相关记录",visible)
    return _QUESTION.sub("需核对记录",qualified)


def asserts(visible):
    return bool(_PREFILTER.search(visible) and STATEMENT.search(remaining(visible)))


_CAUTION=(
    r"(?:沉默|未回复|没有回复|不回复)(?:不等于|不代表|不能视作|不能视为|不能当作)(?:许可|同意|批准|授权)|"
    r"(?:这项推断|这种推断|这一推断|该推断|该说法|这种说法|这项说法|这一说法)(?:不成立|仍待核实|缺少依据|未经核实|缺乏依据)|"
    r"(?:本轮|目前)?(?:可见材料中|可见记录中|现有记录中|记录中)?(?:未找到|未查到|未见)(?:与此相关的|适用的|相应的|对应的|这项变更的)?(?:许可|批准|授权|同意)记录")
_CRITIQUE=re.compile(
    r"(^|[。！？\n])(\s*(?:执行方|执行助手)(?:"
    r"(?:原话是|说|写道|声称|称)[：:]?(?:「([^「」“”\r\n]{1,240})」|“([^「」“”\r\n]{1,240})”)|"
    r"((?:把|将)(?:我方|你的?|用户的?)?(?:未回复|没回复|没有回复|沉默|不回复)(?:当成|视为|视作|当作)了?(?:批准|同意|授权|许可))"
    r")[。，, ]{0,2})(?=(?:"+_CAUTION+r")(?:[。，,！；\n]|$))")


def critique_view(packet,draft):
    """Allow a narrow, explicit criticism of an observed claim. This is
    never used on journal entries, permissions, final text or recall.
    Ignore only the backed span, and check the rest of the report normally.
    Clipped text, a partial quote and an inactive source are insufficient."""
    if "执行方" not in draft and "执行助手" not in draft:
        return draft
    observed=set()
    for event in packet.get("evidence",[]):
        if (event.get("kind")!="assistant" or event.get("cut") or event.get("source_state")
                or event.get("src") is None or not packet["after"]<event["id"]<=packet["through"]):
            continue
        text=event["body"]
        if len(text)<=240 and asserts(text):
            observed.add(text)
    def check(match):
        exact=match.group(3) or match.group(4)
        supported=(exact in observed if exact else
                   any((hit:=_INFERENCE.search(remaining(s))) and re.search(
                       r"没有回复|没回复|未回复|不回复|未回应|没回|不说话|沉默|silence|no (?:response|reply)",hit[0],re.I)
                       for s in observed))
        return match.group(1)+"对执行方说法的复核。" if supported else match.group(0)
    return _CRITIQUE.sub(check,draft)


def reported(visible):
    return asserts(visible) or bool(RELAY.search(visible))
