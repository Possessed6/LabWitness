"""Agent-facing bootstrapping for one checkout. Never writes the client profile."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

import setup_labwitness as setup


def candidates():
    # Check fixed known locations only. No recursive search of user files.
    yield Path.home()/".minimax"/"v2"
    if os.environ.get("ProgramData"):
        yield Path(os.environ["ProgramData"])/".minimax"/"v2"
    if os.name == "nt":
        import ctypes
        import string
        for drive in string.ascii_uppercase:
            root = drive + ":\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
                yield Path(root)/"ProgramData"/".minimax"/"v2"


def current(data, session_id):
    setup.validate(data)
    db = data/"sqlite"/"runtime-state.sqlite"
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=2)) as conn:
        conn.execute("PRAGMA query_only=ON")
        n = conn.execute("SELECT count(*) FROM local_runtime_sessions "
                         "WHERE session_id=? AND archived=0", (session_id,)).fetchone()[0]
        return n == 1


def select(root, explicit=None, session_id=None, locations=None):
    if session_id and not re.fullmatch(r"mvs_[a-zA-Z0-9_-]{8,128}",session_id):
        raise ValueError("仅可使用当前普通本地会话的真实标识。未知时请省略 --session-id。")
    if explicit or (root/".local"/"config.json").exists():
        data = setup.select_data(explicit) if explicit else setup.validate(setup.configured(root))
        if session_id and not current(data,session_id):
            raise ValueError("当前会话与所选客户端不符。未切换工作区。")
        return data
    paths = set(candidates() if locations is None else locations)
    if not session_id:
        return setup.select_data(candidates=paths)
    matches = []
    for p in paths:
        if not (p/"sqlite"/"runtime-state.sqlite").is_file():
            continue
        try:
            if current(p,session_id):
                matches.append(p)
        except (OSError,sqlite3.Error,ValueError):
            continue
    if len(matches) != 1:
        raise ValueError("无法唯一定位当前会话，需核对客户端 v2 目录。勿读取其他会话。")
    return matches[0]


def role_state(root, data):
    path = data.parent/"agents"/setup.ROLE/"agent.md"
    if not path.exists():
        return "needs_native_check"
    if path.resolve()!=path or not path.is_file() or path.stat().st_size > 131072:
        return "conflict"
    header, sep, body = path.read_text("utf-8-sig").partition("\n---\n")
    match = re.search(r"(?m)^  defaultWorkspaceDir: *(.+?) *$", header)
    if not sep or not match or "name: "+setup.ROLE not in header.splitlines():
        return "conflict"
    value = match[1]
    if value.startswith("'") and value.endswith("'"):
        value = value[1:-1].replace("''","'")
    elif value.startswith('"'):
        value = json.loads(value)
    if (not isinstance(value,str) or not Path(value).is_absolute() or
            Path(value).resolve()!=root or body.strip()!=(root/"agent"/"agent.md").read_text("utf8").strip()):
        return "conflict"
    return "matching_file"


def images():
    try:
        import PIL
        from PIL import Image, ImageFont, ImageDraw
        return "available" if (12,2) <= tuple(map(int,PIL.__version__.split(".")[:2])) < (13,0) else "check_version"
    except (ImportError,OSError,ValueError):
        return "missing"


def prepare(root, data, check=False):
    for relative in ("monitor.py","onboard.py","agent/agent.md","agent/research-monitor-v3/agent.md",
                     ".minimax/skills/research-monitor/SKILL.md",
                     ".minimax/skills/research-monitor/references/onboard.md"):
        f=root/relative
        if not f.is_file() or f.resolve()!=f:
            raise ValueError("项目副本不完整或含重定向 "+relative)
    role=role_state(root,data)
    if role=="conflict":
        raise ValueError("已有同名角色与本项目不一致。请保留旧配置，勿覆盖或重定向。")
    profile=root/".local"/setup.ROLE/"agent.md"
    if check:
        if setup.configured(root)!=data or not profile.is_file() or profile.resolve()!=profile:
            raise ValueError("缺少本机角色文件，请先完成初始化。")
        expected=(root/"agent"/setup.ROLE/"agent.md").read_text("utf8").replace(
            "{{WORKSPACE}}",str(root).replace("'","''"))
        if profile.read_text("utf8")!=expected:
            raise ValueError("生成的角色文件与当前模板不一致。")
    else:
        setup.render(root,data)
    return dict(local="ready", role=role, profile=profile.relative_to(root).as_posix(),
                images=images(), requires="请用原生工具核对项目、角色、技能和定时能力。不要建测试定时。")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--session-id", help="当前 MiniMax 普通本地会话标识，仅用于匹配本机数据目录")
    ap.add_argument("--data-dir", help="可选，当前 MiniMax 的 v2 数据目录")
    ap.add_argument("--check", action="store_true", help="仅检查，禁止写入本地配置")
    args=ap.parse_args()
    if sys.version_info < (3,11):
        raise ValueError("需要 Python 3.11+")
    if args.check and not (setup.ROOT/".local"/"config.json").exists():
        raise ValueError("此副本尚未初始化")
    data=select(setup.ROOT,args.data_dir,args.session_id)
    return prepare(setup.ROOT,data,args.check)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(),ensure_ascii=False))
    except (ValueError,sqlite3.Error,OSError) as exc:
        print(json.dumps(dict(local="hold",reason=str(exc)),ensure_ascii=False))
        sys.exit(1)
