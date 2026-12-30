"""Configure one LabWitness checkout. Only .local/ is written."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

ROOT = Path(__file__).resolve().parent
ROLE = "research-monitor-v3"
SCHEMA = {
    "local_runtime_sessions": "session_id history_relative_dir workspace_dir project_workspace_dir archived agent_name status",
    "local_runtime_v2_cron_definitions": "cron_id scheduler_id name agent_name prompt target_session_id session_target_mode deleted_at_ms",
    "local_runtime_v2_scheduler_jobs": "scheduler_id state next_run_at_ms run_count schedule_json",
}


def validate(data):
    if not data.is_absolute() or data.resolve() != data.absolute():
        raise ValueError("数据目录必须为本机绝对路径，不能是重定向目录。")
    db = data / "sqlite" / "runtime-state.sqlite"
    sessions = data / "sessions"
    if (not db.is_file() or not sessions.is_dir() or db.resolve() != db or
            sessions.resolve() != sessions or db.stat().st_nlink != 1):
        raise ValueError("未找到所需 v2 数据库或会话目录，请先在 MiniMax Code 打开一个本地任务。")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        conn.execute("PRAGMA query_only=ON")
        for table, columns in SCHEMA.items():
            actual = {row[1] for row in conn.execute("PRAGMA table_info(" + table + ")")}
            if not set(columns.split()).issubset(actual):
                raise ValueError("本机 MiniMax 数据格式不兼容，缺少所需字段 " + table)
    return data


def select_data(explicit=None, candidates=None):
    if explicit is not None:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            raise ValueError("--data-dir 请给出 v2 文件夹的绝对路径。")
        return validate(path)
    if candidates is None:
        candidates = [Path.home()/".minimax"/"v2"]
        if os.environ.get("ProgramData"):
            candidates.append(Path(os.environ["ProgramData"])/".minimax"/"v2")
    found = {p for p in candidates if (p/"sqlite"/"runtime-state.sqlite").is_file()}
    if len(found) != 1:
        raise ValueError("发现零个或多个候选目录，请用 --data-dir 指定当前客户端的 v2 文件夹。")
    return validate(found.pop())


def configured(root=ROOT):
    cfg = root/".local"/"config.json"
    if not cfg.is_file() or cfg.resolve() != cfg or cfg.stat().st_nlink != 1:
        raise ValueError("未配置本机，请先运行 python -B setup_labwitness.py")
    values = json.loads(cfg.read_text("utf8"))
    if not isinstance(values,dict) or values.get("workspace") != str(root):
        raise ValueError("工作区变更，请在新副本重新初始化并核对角色。")
    if not isinstance(values.get("data_dir"),str) or not Path(values["data_dir"]).is_absolute():
        raise ValueError("缺少 v2 目录配置。")
    return Path(values["data_dir"])


def write_private(path, text):
    if path.resolve() != path or (path.exists() and path.stat().st_nlink != 1):
        raise ValueError("本地配置路径异常")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text("utf8") == text:
        return
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False,
                                     encoding="utf8", newline="\n") as f:
        f.write(text)
    os.replace(f.name, path)


def render(root, data):
    local = root/".local"
    cfg = local/"config.json"
    if cfg.exists() and configured(root) != data:
        raise ValueError("本副本已绑定其他客户端。请先停用旧定时，并用全新副本初始化。")
    template = (root/"agent"/ROLE/"agent.md").read_text("utf8")
    if template.count("{{WORKSPACE}}") != 1 or not str(root).isprintable():
        raise ValueError("角色模板或工作区名称不符合要求")
    role = template.replace("{{WORKSPACE}}", str(root).replace("'", "''"))
    write_private(local/ROLE/"agent.md", role)
    write_private(cfg, json.dumps(dict(workspace=str(root), data_dir=str(data)),
                                  indent=2, ensure_ascii=False)+"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--data-dir", help="MiniMax Code 的 v2 数据目录绝对路径")
    group.add_argument("--check", action="store_true", help="只检查已保存的本机配置")
    args = parser.parse_args()
    if sys.version_info < (3,11):
        raise ValueError("请使用 Python 3.11 或更新版本")
    data = validate(configured()) if args.check else select_data(args.data_dir)
    if not args.check:
        render(ROOT, data)
    print("工作区与 MiniMax 本地 v2 数据结构检查通过。")
    print("角色定义位于 .local/research-monitor-v3/agent.md，请在客户端核对或创建角色。")
    print("本次未创建角色、接入对话或启用定时。")
    if not importlib.util.find_spec("PIL"):
        print("未安装 Pillow。图片核验与绘图需安装 requirements.txt。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, sqlite3.Error, OSError) as exc:
        sys.exit("初始化检查失败。"+str(exc))
