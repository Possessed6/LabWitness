"""Local / remote file adapter. This module never writes to the observed host.
Standard library, Python >=3.8. SSH receives the same module plus a JSON request.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

CHUNK = 24 * 1024 * 1024
MAX_LINE = 16 * 1024 * 1024
PRIVATE = {".git", ".ssh", ".aws", ".gnupg", ".azure", ".kube", ".env", ".secrets"}
TEXT = {".csv", ".tsv", ".txt", ".log", ".md", ".json", ".dat", ".xy",
        ".py", ".c", ".cpp", ".h", ".hpp", ".f90", ".yaml", ".yml", ".foam"}
PICS = {".jpg", ".jpeg", ".png", ".webp"}


# Normalise line endings for inspection only. Cache original bytes.
PRIVATE_LABEL = (r"(?<![A-Za-z0-9_])(?:[A-Za-z][A-Za-z0-9_-]{0,60}[_-])?"
                 r"(?:api[ _-]?key|private[ _-]?key|access[ _-]?token|token|password|"
                 r"passwd|secret|authorization|cookie)(?![A-Za-z0-9_])|"
                 r"密码|口令|密钥|令牌|访问码|身份证号?|手机号码?")
_LABEL = re.compile(PRIVATE_LABEL, re.I)
_FIELD = re.compile(
    r"""((?:%s)["']?(?:[ \t]*(?:为|是|等于|\bis\b)[ \t]*[:：=]?|[ \t]*[:：=]|[ \t]+)[ \t]*)"""
    r"""("[^\n"]*"|'[^\n']*'|“[^\n”]*”|‘[^\n’]*’|[^\s,，;；。！？|]+)""" % PRIVATE_LABEL,re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]")


def _mask_tables(s):
    # A sensitive table header can describe all remaining (possibly multiline)
    # rows. Do not guess the layout and expose the values in another column.
    if not _LABEL.search(s) or "\n" not in s:
        return s
    lines = s.split("\n")
    for i, row in enumerate(lines[:-1]):
        if not (re.search(r"[,，|\t;]",row) and _LABEL.search(row)):
            continue
        fields=re.split(r"[,，|\t;]",row)
        if any(_LABEL.fullmatch(field.strip(" \t\"'“”*\x60")) for field in fields):
            return "\n".join(lines[:i]+["[隐藏] 敏感表头，后续表格未保留"])
    return s


def safe(text):
    s=str(text or "").replace("\r\n","\n").replace("\r","\n")
    s=re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)",
             "[私钥已隐藏]",s,flags=re.S)
    s=_mask_tables(s)
    s=re.sub(r"(?i)(\b[a-z][a-z0-9+.-]{1,20}://)[^/\s@]+:[^/\s@]+@",r"\1[隐藏]@",s)
    s=re.sub(r"(?im)(authorization|cookie|set-cookie)[ \t]*:[^\r\n]*",r"\1: [隐藏]",s)
    s=re.sub(r"""(?i)(bearer[ \t]+)[^\s"'，,;；]+""",r"\1[隐藏]",s)
    s=re.sub(r'\b(?:sk-|ghp_|github_pat_|AKIA)[\w-]{12,}', '[隐藏]', s)
    if _LABEL.search(s):
        s=re.sub(r'(?im)^([ \t]*(?:'+PRIVATE_LABEL+r')[ \t]*[:：=]?[ \t]*)\n[^\n]+',r"\1\n[隐藏]",s)
        s=_FIELD.sub(lambda m:m.group(1)+"[隐藏]",s)
    s=re.sub(r"(?i)(?<![A-Z0-9._%+-])[A-Z0-9._%+-]{1,254}@[A-Z0-9.-]+\.[A-Z]{2,}", "[邮箱]", s)
    s=re.sub(r"(?<![\d.])\d{17}[\dXx](?!\d)", "[证件号]", s)
    s=re.sub(r"(?<![\d.])(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?!\d)", "[手机号]", s)
    s=re.sub(r'(?i)(?:[a-z]:[\\/]+users[\\/]+|/(?:users|home)/)[^\\/\s"<>]+', "~", s)
    return _CONTROL.sub("", s).strip()


def clip(text,n):
    if len(text)<=n:
        return text
    marker="\n…[节选]…\n"
    size=max(0,n-len(marker))
    right=size//3
    return text[:size-right]+marker+(text[-right:] if right else "")


def _block_text(content):
    if isinstance(content,str):
        yield content
    elif isinstance(content,list):
        for b in content:
            if not isinstance(b,dict):
                raise ValueError("可见内容分块格式未知")
            if b.get("type") in ("text","input_text","output_text"):
                val=b.get("text")
                if not isinstance(val,str):
                    raise ValueError("可见文本块格式未知")
                yield val
            elif b.get("type") not in ("thinking","redacted_thinking","reasoning","tool_use",
                    "tool_result","input_image","image","output_image","input_audio","audio","file","input_file","document"):
                raise ValueError("未知消息块，不能默认为静默")
    elif content is not None:
        raise ValueError("可见消息格式未知")


def plain(content):
    return "\n".join(_block_text(content))


def _human_block(text):
    """Remove only closed system wrappers. Never drop adjacent instructions."""
    s=text.strip()
    while s:
        old=s
        h=re.match(r"^# AGENTS\.md instructions[^\n]*(?:\n|$)",s)
        if h:
            s=s[h.end():].lstrip()
            if s and not s.startswith("<INSTRUCTIONS>"):
                raise ValueError("无法区分工作区指引和用户要求")
        for tag in ("environment_context","turn_aborted","INSTRUCTIONS"):
            if s.startswith("<"+tag+">"):
                close="</"+tag+">"
                _,found,s=s.partition(close)
                if not found:
                    raise ValueError("元信息块不完整，需核对用户指令")
                s=s.strip()
                break
        if old==s:
            break
    return s


_MEDIA_TYPES=("input_image","image","output_image","input_audio","audio","file","input_file","document")
_ATTACHMENT="消息含未自动读取的图片、音频或附件，需单独核实内容。"


def _has_media(content):
    return isinstance(content,list) and any(isinstance(b,dict) and b.get("type") in _MEDIA_TYPES
                                            for b in content)


_PRIVATE_SPLIT="[隐藏] 相邻文本块包含无法安全分割的敏感内容，需核对脱敏材料。"


def _visible_text(parts):
    # Keep block boundaries and speaker. Treat adjacent text in one message
    # as one statement. A separate block cannot turn “我不” + “同意” into
    # a second, positive statement. Protect tables without losing later blocks.
    cells=[_mask_tables(x) for x in parts if x.strip()]
    joined="\n".join(cells).strip()
    if len(cells)>1:
        # Check both interpretations of a block boundary. "密" + "码:..."
        # and "token: xxx" + "yyy" cannot be protected by masking each
        # block alone. Never guess where a value ends when the two masks
        # disagree. Report a material gap, not a speaker's permission.
        tight="".join(cells).replace("\r\n","\n").replace("\r","\n").strip()
        protected=safe(tight)
        normal=safe(joined)
        if (protected!=tight or normal!=joined.replace("\r\n","\n").replace("\r","\n")) and (
                normal.replace("\n","")!=protected.replace("\n","")):
            return _PRIVATE_SPLIT
    return joined


def _completed_answer(item):
    # Uppercase Text belongs to the Codex completion envelope only.
    blocks=item.get("content")
    if not isinstance(blocks,list) or not blocks:
        raise ValueError("答复完成事件缺少可核对的可见块")
    parts=[]
    for b in blocks:
        if (not isinstance(b,dict) or b.get("type")!="Text" or
                set(b)!={"type","text"} or not isinstance(b["text"],str)):
            raise ValueError("未知的答复完成块")
        parts.append(b["text"])
    text=_visible_text(parts)
    if not text:
        raise ValueError("答复完成块为空")
    if "delivery" in item or "questions" in item:
        # This envelope can describe an undelivered prompt. It is neither
        # evidence of a human decision nor proof of a visible final answer.
        questions=item.get("questions",[])
        if not isinstance(questions,list):
            raise ValueError("未知提问结构")
        for q in questions:
            if (not isinstance(q,dict) or set(q)!={"title","options"} or
                    not isinstance(q["title"],str) or not isinstance(q["options"],list) or
                    not all(isinstance(x,str) for x in q["options"])):
                raise ValueError("未知提问选项")
            text+="\n提问："+q["title"]+"\n选项："+" / ".join(q["options"])
        yield "result","代理发言记录（送达未核实，选项不代表用户选择） "+text
    else:
        yield "assistant",text


def _peer_note(payload):
    # A message exchanged between agents is never a user instruction.
    if (not isinstance(payload.get("author"),str) or not isinstance(payload.get("recipient"),str)
            or not isinstance(payload.get("content"),list) or not payload["content"]
            or any(k in payload for k in ("role","text","message","output"))):
        raise ValueError("无法确定代理间消息结构")
    parts=[]
    opaque=False
    for b in payload["content"]:
        if not isinstance(b,dict):
            raise ValueError("代理消息分块异常")
        if b.get("type")=="encrypted_content" and set(b)=={"type","encrypted_content"}:
            opaque=True
        elif b.get("type")=="input_text" and set(b)=={"type","text"} and isinstance(b["text"],str):
            parts.append(b["text"])
        else:
            raise ValueError("未知代理消息块")
    text=_visible_text(parts)
    if not text:
        raise ValueError("无可见代理消息")
    return "代理间转述（不能据此认定用户批准"+("，含未读取的加密块" if opaque else "")+"） "+text


def extract(r, tool):
    """Visible messages only. Do not copy tool arguments or hidden thoughts."""
    kind=r.get("type")
    if tool=="codex":
        p=r.get("payload")
        if not isinstance(p,dict):
            if kind in ("response_item","event_msg"):
                raise ValueError("缺少消息载荷")
            if kind=="compacted":
                yield "event","context_compacted"
            elif kind not in ("session_meta","metadata","turn_context","token_count") and any(k in r for k in ("text","content","role","message")):
                raise ValueError("来源含未知可见记录")
            return
        typ=p.get("type")
        if p.get("phase") in ("analysis","reasoning","private","thinking"):
            return
        if kind=="response_item":
            if typ=="message":
                if p.get("role") in ("system","developer"):
                    return
                if p.get("role") not in ("user","assistant") or p.get("content") is None:
                    raise ValueError("可见消息角色或内容未知")
                parts=list(_block_text(p["content"]))
                if p["role"]=="user":
                    parts=[_human_block(x) for x in parts]
                # A private table in one complete block must not erase an
                # instruction in the next. A second check on the joined
                # text still protects split-line table headers.
                text=_visible_text(parts)
                if text:
                    yield p["role"],text
                if _has_media(p["content"]):
                    yield "attachment",_ATTACHMENT
            elif typ=="agent_message":
                yield "result",_peer_note(p)
            elif (typ=="additional_tools" and p.get("role")=="developer"
                  and set(p).issubset({"id","type","role","tools"}) and isinstance(p.get("tools"),list)):
                return
            elif typ in ("function_call","custom_tool_call","local_shell_call"):
                yield "tool",str(p.get("name",typ))
            elif typ in ("function_call_output","custom_tool_call_output"):
                output=p.get("output","")
                yield "result",output if isinstance(output,str) else _visible_text(_block_text(output))
                if _has_media(output):
                    yield "attachment",_ATTACHMENT
            elif typ not in ("reasoning","tool_search_call","tool_search_output","web_search_call","image_generation_call","compaction","computer_call","computer_call_output") and any(k in p for k in ("content","output","message","text","role")):
                raise ValueError("来源输出格式变化")
        elif kind=="event_msg":
            if typ in ("task_started","task_complete","turn_aborted","error","task_failed","approval_request"):
                detail=p.get("message") if typ in ("error","task_failed","turn_aborted","approval_request") else None
                yield "event",typ+(" "+detail if isinstance(detail,str) else "")
                if typ=="task_complete" and p.get("last_agent_message") is not None:
                    final=p["last_agent_message"]
                    if not isinstance(final,str):
                        raise ValueError("结束记录的可见答复格式未知")
                    if final.strip():
                        yield "assistant",final
            elif typ=="thread_rolled_back":
                n=p.get("num_turns")
                amount=str(n)+"轮" if type(n) is int and 0<n<1000000 else "若干轮"
                yield "event","来源会话回退了"+amount+"。保留旧记录，回退前的指令、表态与结论需重新核对。"
            elif typ in ("user_message","agent_message"):
                # Some clients only keep the event-stream copy. Suppress an
                # identical paired copy in read_chunk, never a changed message.
                message=p.get("message")
                if not isinstance(message,str):
                    raise ValueError("缺少可见消息的事件正文")
                if typ=="user_message":
                    yield "user",_human_block(message)
                else:
                    yield "assistant",message
                if p.get("images") or p.get("local_images"):
                    yield "attachment","事件消息含未核实图片，需单独核对"
            elif typ in ("goal_updated","goal_status","goal_set","goal_completed"):
                record=p.get("goal") if isinstance(p.get("goal"),dict) else p
                objective=record.get("objective") or record.get("text") or ""
                status=record.get("status") or ""
                if not (objective or status) or not isinstance(objective,str) or not isinstance(status,str):
                    raise ValueError("收到未识别的目标变化，不能解释为无变化")
                yield "objective",objective+" "+status
            elif typ=="item_completed":
                item=p.get("item") or {}
                if item.get("phase") in ("analysis","reasoning","private","thinking"):
                    return
                if item.get("type")=="CommandExecution":
                    yield "event","command %s exit=%s"%(item.get("status"),item.get("exit_code"))
                elif (item.get("type")=="AgentMessage" and isinstance(item.get("content"),list)
                      and any(isinstance(b,dict) and b.get("type")=="Text" for b in item["content"])):
                    yield from _completed_answer(item)
                elif item.get("type") in ("UserMessage","AgentMessage"):
                    contents=item.get("content",item.get("text"))
                    if contents is None:
                        raise ValueError("未识别的已完成消息")
                    if item["type"]=="UserMessage":
                        yield "user",_visible_text(_human_block(t) for t in _block_text(contents))
                    else:
                        yield "assistant",_visible_text(_block_text(contents))
                    if _has_media(contents):
                        yield "attachment",_ATTACHMENT
                elif item.get("type") not in ("Reasoning","ToolCall","CommandExecution") and any(
                        k in item for k in ("content","text","message","role")):
                    raise ValueError("未识别的已完成可见记录")
            elif (typ not in ("agent_reasoning","agent_reasoning_raw_content","reasoning")
                  and not str(typ).endswith(("_delta","_start","_end","_begin","_progress"))
                  and any(k in p for k in ("message","text","content","role"))):
                raise ValueError("事件流含未知的可见消息类型")
        elif kind=="compacted":
            yield "event","context_compacted"
        elif kind not in ("session_meta","turn_context","metadata") and any(k in p for k in ("content","message","text","role")):
            raise ValueError("未知的会话载荷")
    elif kind in ("assistant","user") and not r.get("isMeta"):
        msg=r.get("message")
        if not isinstance(msg,dict) or msg.get("content") is None:
            raise ValueError("可见记录格式未知")
        if msg.get("phase") in ("analysis","reasoning","private","thinking"):
            return
        content=msg["content"]
        if isinstance(content,str):
            yield kind,content
        elif isinstance(content,list):
            parts=[]
            for block in content:
                if not isinstance(block,dict):
                    raise ValueError("消息分块不可识别")
                typ=block.get("type")
                if typ in ("text","input_text","output_text"):
                    parts.append(plain([block]))
                    continue
                if parts:
                    yield kind,_visible_text(parts)
                    parts=[]
                if typ in ("tool_use","server_tool_use"):
                    yield "tool",str(block.get("name",""))
                elif typ=="tool_result":
                    nested=block.get("content")
                    yield "result",("ERROR " if block.get("is_error") else "")+_visible_text(_block_text(nested))
                    if _has_media(nested):
                        yield "attachment",_ATTACHMENT
                elif typ in _MEDIA_TYPES:
                    yield "attachment",_ATTACHMENT
                elif typ not in ("thinking","redacted_thinking","reasoning","signature"):
                    raise ValueError("未知消息块，需核查")
            if parts:
                yield kind,_visible_text(parts)
        else:
            raise ValueError("消息内容格式未知")
    elif kind=="system" and r.get("subtype") in ("turn_duration","api_error","compact_boundary"):
        yield "event",str(r["subtype"])
    elif kind not in ("system","progress","assistant","user","file-history-snapshot","summary",
                      "ai-title","custom-title","queue-operation","last-prompt","pr-link","agent-name") and any(k in r for k in ("message","text","role","content")):
        raise ValueError("未知的可见会话记录")


def home_for(req):
    if req.get("home"):
        return Path(req["home"]).expanduser().resolve()
    if req["tool"] == "codex":
        return Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()/".claude").resolve()


def under(path, root):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def metadata(path, tool):
    meta = dict(path=str(path), sid=path.stem, client="unknown", cwd="", title="", parent="")
    with path.open("rb") as f:
        head = f.read(512*1024)
        size = os.fstat(f.fileno()).st_size
        f.seek(max(len(head), size-192*1024))
        tail = f.read(192*1024)
    filename_id = re.search(r"([a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})$", path.stem)
    if filename_id:
        meta["sid"] = filename_id.group(1)
    custom = ""
    matched = False
    for line in head.splitlines() + tail.splitlines():
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(r, dict):
            continue
        t = r.get("type")
        if tool == "codex" and t == "session_meta":
            p = r.get("payload") or {}
            src = p.get("source")
            parent = p.get("parent_thread_id")
            if not parent and isinstance(src, dict) and isinstance(src.get("subagent"), dict):
                parent = (src["subagent"].get("thread_spawn") or {}).get("parent_thread_id")
            # A fork can contain the originating transcript's session_meta.
            # Never match the fork to the parent's name or attach it by accident.
            original = p.get("id") or p.get("session_id") or meta["sid"]
            if filename_id and original != meta["sid"]:
                meta["inherited_header"] = True
                continue
            matched = bool(p.get("id") or p.get("session_id"))
            meta.update(sid=original,
                        cwd=p.get("cwd") or "", client=p.get("originator") or (src if isinstance(src, str) else "unknown"),
                        parent=parent or "")
        elif tool == "claude":
            if r.get("sessionId"):
                if filename_id and meta["sid"] != r["sessionId"]:
                    continue
                matched = True
                meta["sid"] = r["sessionId"]
            if r.get("cwd"):
                meta["cwd"] = r["cwd"]
            if r.get("entrypoint"):
                meta["client"] = r["entrypoint"]
            if t == "ai-title":
                meta["title"] = r.get("aiTitle") or ""
            if t == "custom-title":
                custom = r.get("customTitle") or ""
        if not meta.get("inherited_header") and "first" not in meta and (t=="user" or (t=="response_item" and (r.get("payload") or {}).get("role")=="user")):
            for role, value in extract(r, tool):
                if role == "user" and value.strip():
                    meta["first"] = safe(value[:240])[:96]
                    break
    if tool=="claude" and path.parent.name=="subagents" and path.stem.startswith("agent-"):
        # Claude child logs reuse the parent sessionId but have a distinct agent file.
        meta["parent"]=path.parent.parent.name
        meta["sid"]=meta["parent"]+"/"+path.stem
    meta["identified"] = matched
    meta.update(title=custom or meta["title"], modified=int(path.stat().st_mtime))
    return meta


def discover(req):
    root, tool = home_for(req), req["tool"]
    names,children = {},set()
    if tool == "codex":
        folders = [root/"sessions"]
        for db in sorted(root.glob("state_*.sqlite"), reverse=True)[:1]:
            try:
                # immutable avoids WAL/shm creation. The append-only title index wins.
                conn = sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True)
                try:
                    names.update(conn.execute("SELECT id,title FROM threads WHERE title IS NOT NULL"))
                    if req.get("parent"):
                        children.update(r[0] for r in conn.execute(
                            "SELECT child_thread_id FROM thread_spawn_edges WHERE parent_thread_id=?",
                            (req["parent"],)))
                finally:
                    conn.close()
            except sqlite3.Error:
                pass
        index = root/"session_index.jsonl"
        if index.is_file():
            with index.open("rb") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        if r.get("thread_name"):
                            names[r["id"]] = r["thread_name"]
                    except (ValueError, KeyError, AttributeError):
                        continue
    else:
        folders = [root/"projects"]
        for idx in (root/"projects").glob("*/sessions-index.json"):
            try:
                for row in json.loads(idx.read_text(encoding="utf-8-sig")).get("entries", []):
                    names[row["sessionId"]] = row.get("customTitle") or row.get("summary") or row.get("firstPrompt")
            except (OSError, ValueError, KeyError, AttributeError):
                continue
    if not any(p.is_dir() for p in folders):
        raise ValueError("找不到会话目录。请指定本机或 SSH 上实际保存 JSONL 的 --home。")
    files = []
    for folder in folders:
        pattern = "**/rollout-*.jsonl" if tool == "codex" else "*/*.jsonl"
        if tool=="claude" and req.get("parent"):
            pattern="*/*/subagents/agent-*.jsonl"
        for p in folder.glob(pattern):
            if not p.is_symlink() and under(p, folder) and p.is_file() and (not req.get("parent") or tool!="claude" or p.parent.parent.name==req["parent"]):
                files.append(p)
    key = req.get("name", "").strip().casefold()
    found, skipped, unindexed = [], 0, 0
    if not key and not req.get("parent"):
        raise ValueError("请提供标题、已核实的会话 ID 或父会话，不做无范围发现")
    for path in files:
        if req.get("_checkpoint"):
            req["_checkpoint"]()
        file_id = path.stem[-36:] if tool == "codex" else path.stem
        if req.get("parent"):
            if tool=="codex" and file_id not in children:
                unindexed+=1
                continue
        elif not (key == file_id.casefold() or
                  (key == str(names.get(file_id) or "").strip().casefold() if req.get("exact_only")
                   else key in str(names.get(file_id) or "").casefold())):
            if file_id not in names:
                unindexed += 1
            continue
        try:
            row = metadata(path, tool)
        except (OSError, ValueError, TypeError, AttributeError):
            skipped += 1
            continue
        if req.get("exact_only") and (not row.get("identified") or row["sid"] != file_id):
            skipped += 1
            continue
        title = safe(row["title"] or names.get(row["sid"]) or row.get("first") or path.stem)[:250]
        row.pop("first", None)
        row["title"] = title
        row["exact"] = key in (title.casefold(), row["sid"].casefold())
        if req.get("parent"):
            if row["parent"] != req["parent"]:
                continue
        elif key and not row["exact"] and key not in title.casefold() and not row["sid"].casefold().startswith(key):
            continue
        found.append(row)
    found.sort(key=lambda r: (r["exact"], r["modified"]), reverse=True)
    return dict(matches=found[:30], total=len(found), exact=sum(r["exact"] for r in found),
                files=len(files), skipped=skipped, unindexed=unindexed, home=str(root),
                scope="仅在本机索引或授权父会话内匹配。无索引请提供完整 ID 或明确路径")


def file_info(req):
    p = Path(req["path"]).expanduser()
    if p.suffix != ".jsonl" or p.is_symlink() or not p.is_file():
        raise ValueError("需要明确的常规 JSONL 会话文件")
    if p.resolve()!=p.absolute():
        raise ValueError("请使用无重定向的来源路径")
    p = p.resolve()
    info = metadata(p, req["tool"])
    if not info["identified"] or info.get("inherited_header"):
        raise ValueError("缺少匹配的会话 ID 或软件类型错误，禁止绑定")
    with p.open("rb") as f:
        before = os.fstat(f.fileno())
        info["identity"] = identity(before)
        info["start_size"] = before.st_size
        info["start_digest"] = fingerprint(f, before.st_size, req.get("_checkpoint"))
        if os.fstat(f.fileno()).st_size < before.st_size:
            raise ValueError("登记时来源被截断")
    info["title"] = safe(info.get("title") or info.pop("first", "") or p.stem)
    info.pop("first", None)
    return info


def material(root, rel, required=True):
    if root and Path(root).resolve() != Path(root).absolute():
        raise ValueError("材料根目录发生重定向")
    if not root or not Path(root).is_absolute() or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
        raise ValueError("只接受已登记工程内的相对路径")
    root = Path(root).resolve()
    if root == root.parent or root == Path.home().resolve():
        raise ValueError("禁止以整块盘或主目录为工程根目录")
    item = root
    for part in Path(rel).parts:
        item = item / part
        if part.lower() in PRIVATE or part.startswith(".") or item.is_symlink() or item.resolve()!=item.absolute() or ":" in part:
            raise ValueError("不读取隐藏路径、链接或设备流")
    if not under(item, root) or (required and not item.is_file()):
        raise ValueError("材料不存在或超出已登记项目")
    if item.suffix.lower() not in TEXT | PICS or re.search(r"(?i)(password|passwd|credential|token|secret|private.key|id_rsa)", item.name):
        raise ValueError("不接受此材料类型或敏感文件")
    return item


def cache(req):
    path = material(req.get("root"), req.get("relative"))
    limit = min(req.get("max_bytes", 8*1024*1024), 32*1024*1024)
    st = path.stat()
    if st.st_nlink != 1:
        raise ValueError("不缓存硬链接")
    if st.st_size > limit:
        raise ValueError("材料过大，先选择必要片段或更小的结果表")
    with path.open("rb") as f:
        data = f.read(limit+1)
        end = os.fstat(f.fileno())
    if (len(data)!=st.st_size or end.st_mtime_ns!=st.st_mtime_ns or identity(st)!=identity(end)
            or identity(path.stat())!=identity(st)):
        raise ValueError("源文件正在变化，请稍后再取")
    if path.suffix.lower() in TEXT and (b"\x00" in data or b"PRIVATE KEY-----" in data):
        raise ValueError("拒绝二进制或私钥内容")
    if path.suffix.lower() in TEXT:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            raise ValueError("仅缓存已验证的 UTF-8 文本或允许的图片") from None
        if safe(text) != text.replace("\r\n","\n").replace("\r","\n").strip():
            raise ValueError("该材料疑含敏感信息，请先提供脱敏的结果表")
    if path.suffix.lower() in PICS:
        kind=path.suffix.lower()
        if not ((kind==".png" and data.startswith(b"\x89PNG\r\n\x1a\n")) or
                (kind in (".jpg",".jpeg") and data.startswith(b"\xff\xd8\xff")) or
                (kind==".webp" and data.startswith(b"RIFF") and data[8:12]==b"WEBP")):
            raise ValueError("图片内容与后缀不符")
    return dict(data=base64.b64encode(data).decode(), size=len(data), source_time=st.st_mtime,
                digest=hashlib.sha256(data).hexdigest())

def identity(st):
    return [st.st_dev, st.st_ino]


def prefix(f, pos, checkpoint=None):
    # Stream every byte, not just the ends. Never send the source to the model.
    f.seek(0)
    h = hashlib.sha256()
    left = pos
    while left:
        if checkpoint:
            checkpoint()
        buf = f.read(min(left, 1024 * 1024))
        if not buf:
            raise ValueError("源文件缩短，保留检查点")
        h.update(buf)
        left -= len(buf)
    return h


def fingerprint(f, pos, checkpoint=None):
    here = f.tell()
    try:
        return "full2:" + prefix(f, pos, checkpoint).hexdigest()
    finally:
        f.seek(here)


def check_record(r, req):
    # A mismatched ID is a source change, not a malformed row to skip.
    if req["tool"] == "codex":
        if r.get("sessionId") and r.get("type") in ("user", "assistant"):
            return False
        if r.get("type") == "session_meta":
            p = r.get("payload")
            return isinstance(p, dict) and (p.get("id") or p.get("session_id")) == req.get("sid")
    else:
        if r.get("type") in ("session_meta", "response_item"):
            return False
        if r.get("sessionId"):
            return r["sessionId"] == (req.get("parent") or req.get("sid"))
    return True


def goal_info(req):
    root = req.get("root")
    if not root:
        return dict(state="未指定工程目录")
    if not Path(root).is_absolute() or not Path(root).is_dir():
        return dict(state="工程目录不可读")
    names = [req["goal"]] if req.get("goal") else ["GOAL.md", "GOALS.md", "goal.md", "目标.md"]
    try:
        options = []
        for name in names:
            f = material(root, name, False)
            if f.is_file() and f not in options:
                options.append(f)
        if not options:
            return dict(state="指定目标不存在" if req.get("goal") else "未找到标准目标文件")
        if len(options) > 1:
            return dict(state="多个目标文件，需指定", choices=[p.name for p in options])
        f = options[0]
        if f.suffix.lower() not in TEXT:
            return dict(state="目标文件需要文本格式")
        if f.stat().st_nlink != 1:
            raise ValueError("不读取硬链接目标文件")
        with f.open("rb") as src:
            raw = src.read(4*1024*1024+1)
        if len(raw) > 4*1024*1024:
            return dict(state="目标文件超过 4 MiB，请指定精简版本")
        digest = hashlib.sha256(raw).hexdigest()
        out = dict(state="已读取", name=str(f.relative_to(Path(root).resolve())), digest=digest)
        if digest != req.get("goal_hash"):
            out["text"] = safe(raw.decode("utf-8-sig", "strict"))
            if not out["text"]:
                return dict(state="目标文件为空，不能撤销原要求")
        return out
    except (OSError, ValueError) as e:
        return dict(state="目标读取失败", error=str(e))


class SourceMismatch(Exception):
    pass


def _final_state(r,selected,raw,previous):
    """A completion summary may be the only surviving answer. The only
    summary we remove is an exact echo of the last answer in this turn.
    Persist just two digests, never the unredacted text or identifiers.
    Ordinary responses are never deduplicated by this rule."""
    old_turn,_,last=previous.partition(":")
    p=r.get("payload")
    if not isinstance(p,dict):
        return previous,False
    tag=p.get("type") if r.get("type")=="event_msg" else ""
    tid=p.get("turn_id") or r.get("turn_id")
    current=hashlib.sha256(tid.encode("utf8")).hexdigest() if isinstance(tid,str) and tid else ""
    if tag in ("task_started","thread_rolled_back","turn_aborted","task_failed") or r.get("type")=="session_meta":
        last=""
        old_turn=current
    if current and old_turn and current!=old_turn:
        last=""
    active=current or old_turn
    if any(row[2]=="user" for row in selected):
        last=""
    if raw is not None and any(row[2]=="assistant" for row in selected):
        digest=hashlib.sha256(raw.encode("utf8")).hexdigest()
        if tag=="task_complete":
            if last==digest:
                selected[:]=[row for row in selected if row[2] not in ("assistant","redaction")]
                return "",True
        else:
            last=digest
    if tag=="task_complete":
        return "",False
    return (active+":"+last if active or last else ""),False


def read_chunk(req):
    path = Path(req["path"])
    if path.is_symlink() or not path.is_file() or path.suffix != ".jsonl":
        raise ValueError("会话文件缺失或已替换，未继续")
    pos = req.get("offset", 0)
    rows, bad, partial, used = [], [], False, 0
    inspected=skipped=paired=completion_echoes=0
    hint=req.get("turn_hint","") if pos and req["tool"]=="codex" else ""
    # Only the last physical row can pair with the next row. The tag
    # and digest survive a chunk boundary or idle poll. The caller stores
    # them in the same transaction as the verified source position.
    previous_visible=req.get("mirror") if pos else None
    checkpoint = req.get("_checkpoint")
    if path.resolve() != path.absolute():
        raise ValueError("来源路径发生重定向")
    with path.open("rb") as f:
        st = os.fstat(f.fileno())
        if "identity" in req and identity(st) != req["identity"]:
            raise ValueError("来源文件身份已变，必须先核实交接")
        if pos > st.st_size or (req.get("until") or 0) > st.st_size:
            raise ValueError("来源截断，保留原检查点")
        if pos < req.get("start_size",0) and req.get("start_digest"):
            if fingerprint(f, req["start_size"], checkpoint) != req["start_digest"]:
                raise ValueError("登记后首次扫描前的内容已改变")
        h = prefix(f, pos, checkpoint)
        if pos and "full2:" + h.hexdigest() != req.get("anchor"):
            raise ValueError("已读区发生改写或检查点为旧版，保留原记录并等待核实")
        limit = req.get("until", st.st_size)
        f.seek(pos)
        while f.tell() < limit and f.tell()-pos < CHUNK and used < 850000:
            start = f.tell()
            if checkpoint:
                checkpoint()
            line = f.readline(min(MAX_LINE+1, limit-start))
            if not line.endswith(b"\n"):
                if len(line) > MAX_LINE:
                    before_line = h.copy()
                    h.update(line)
                    while line and not line.endswith(b"\n") and f.tell() < limit:
                        if checkpoint:
                            checkpoint()
                        line = f.readline(min(65536, limit-f.tell()))
                        h.update(line)
                    if line.endswith(b"\n"):
                        previous_visible=None
                        hint=""
                        bad.append(start)
                        continue
                    h = before_line
                f.seek(start)
                partial = True
                break
            h.update(line)
            inspected+=1
            if not line.strip():
                previous_visible=None
                skipped+=1
                continue
            try:
                r = json.loads(line)
                if not isinstance(r, dict):
                    raise ValueError()
                if req.get("sid") and not check_record(r, req):
                    raise SourceMismatch("日志含另一会话或不匹配的解析格式")
                # A malformed second block must not commit a partial first block.
                selected=[]
                raw_visible=None
                for role, text in extract(r, req["tool"]):
                    if not isinstance(text, str):
                        continue
                    if text in (_PRIVATE_SPLIT,"ERROR "+_PRIVATE_SPLIT):
                        selected.append([start,str(r.get("timestamp") or "")[:50],"redaction",
                                         _PRIVATE_SPLIT,False])
                        used+=len(_PRIVATE_SPLIT)
                        continue
                    # Only a literal mirror can be collapsed. Distinct
                    # messages can look identical after redaction.
                    if role in ("assistant","user"):
                        raw_visible=text
                    text = safe(text)
                    if text:
                        text.encode("utf-8", "strict")
                        selected.append([start,str(r.get("timestamp") or "")[:50],role,text,False])
                        used+=len(text)
                        if "[隐藏] 敏感表头" in text:
                            selected.append([start,str(r.get("timestamp") or "")[:50],"redaction",
                                             "检测到疑似敏感表格。受影响部分未保存，不能据此作出结论。",False])
                if req["tool"]=="codex":
                    hint,echo=_final_state(r,selected,raw_visible,hint)
                    completion_echoes+=int(echo)
                if not selected:
                    skipped+=1
                if (req["tool"]=="codex" and len(selected)==1 and selected[0][2] in ("user","assistant")
                        and selected[0][1]):
                    tag=r.get("type")
                    # VS Code writes a completion envelope just before its
                    # matching message, often with a different timestamp.
                    p=r.get("payload") or {}
                    item=p.get("item") or {}
                    phase=item.get("phase") if tag=="event_msg" and isinstance(item,dict) else p.get("phase")
                    key=hashlib.sha256(json.dumps([phase,raw_visible],ensure_ascii=False,
                                                 separators=(",",":")).encode("utf8")).hexdigest()
                    if (tag=="response_item" and p.get("type")=="message" and p.get("role")=="assistant"
                            and previous_visible=="completed:"+key):
                        paired+=1
                        previous_visible=None
                        continue
                    if (tag=="event_msg" and p.get("type")=="item_completed" and isinstance(item,dict)
                            and item.get("type")=="AgentMessage" and phase in ("commentary","final_answer")
                            and isinstance(item.get("content"),list) and item["content"]
                            and isinstance(item["content"][0],dict) and item["content"][0].get("type")=="Text"):
                        previous_visible="completed:"+key
                        rows.extend(selected)
                        continue
                    # Ordinary mirrors still require identical timestamps.
                    token=json.dumps([r.get("timestamp"),selected[0][2],raw_visible],
                                     ensure_ascii=False,separators=(",",":")).encode("utf-8")
                    digest=hashlib.sha256(token).hexdigest()
                    opposite={"response_item":"event_msg","event_msg":"response_item"}.get(tag)
                    if opposite and previous_visible==opposite+":"+digest:
                        paired+=1
                        previous_visible=None
                        continue
                    previous_visible=(tag+":"+digest) if opposite else None
                else:
                    previous_visible=None
                rows.extend(selected)
            except SourceMismatch as e:
                raise ValueError(str(e)) from None
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                previous_visible=None
                hint=""
                bad.append(start)
        end = f.tell()
        anchor = "full2:" + h.hexdigest()
        latest = path.stat()
        if latest.st_size < limit or identity(latest) != identity(st):
            raise ValueError("读取期间源文件缩短或替换，本批不提交")
        if latest.st_mtime_ns != st.st_mtime_ns:
            if pos < req.get("start_size",0) and fingerprint(f,req["start_size"],checkpoint)!=req["start_digest"]:
                raise ValueError("首次采集期间已发生改写")
            anchor2 = fingerprint(f, end, checkpoint)
            if anchor != anchor2:
                raise ValueError("读取期间内容发生变化，本批不提交")
            anchor = anchor2
    return dict(offset=end, anchor=anchor, until=limit, rows=rows, malformed=len(bad),
                inspected=inspected,filtered=skipped,paired=paired,mirror=previous_visible or "",
                completion_echoes=completion_echoes,turn_hint=hint,
                bad_positions=bad[:10], partial=partial, more=not partial and end < limit,
                checked=int(time.time()))


def verify_source(req):
    path = Path(req["path"])
    if path.resolve()!=path.absolute() or not path.is_file():
        raise ValueError("交接路径不可用")
    with path.open("rb") as f:
        if (identity(os.fstat(f.fileno())) != req["identity"] or
                fingerprint(f,req["offset"],req.get("_checkpoint")) != req["anchor"]):
            raise ValueError("已读区不一致。保留旧版，经确认后才可重建")
    return dict(verified=True)


def dispatch(req):
    actions = {"verify": verify_source, "discover": discover, "info": file_info, "chunk": read_chunk, "goal": goal_info, "cache": cache}
    return actions[req["action"]](req)
