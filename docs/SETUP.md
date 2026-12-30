# 新电脑安装与迁移

推荐直接在 MiniMax Code 普通本地任务发送“帮我安装并配置好 https://github.com/Possessed6/LabWitness”。[安装指南](../INSTALL.md) 由客户端执行。以下为手工备用步骤。

## 1. 准备环境

以 Windows 本地项目为基准。请使用能运行 Python 的普通账户，确保这个账户也能使用 MiniMax Code。安装 Git、Python 3.11+、MiniMax Code，打开一个普通本地任务。需要监测的 Codex、Claude Code 或 IDE 插件应有可读取的本地记录。MiniMax Code 需能使用项目技能、原生角色、会话管理、定时和本地命令。

在希望保存仓库的位置打开 PowerShell。选用可写的独立文件夹，避免放在被监测工程、自动同步的共享盘或客户端数据目录里。

```powershell
git clone https://github.com/Possessed6/LabWitness.git
Set-Location LabWitness
python --version
python -m pip install -r requirements.txt
python -B setup_labwitness.py
```

使用虚拟环境时，MiniMax 调用的 `python` 也要能找到相同依赖。完整测试和图片处理需要 Pillow，内置中文手机图还需要 Windows 微软雅黑常规和粗体字库。无法安装时可以先使用文字监测。

## 数据目录

初始化工具只尝试当前用户和系统 ProgramData 下的 `.minimax/v2`。自定义安装、多份历史数据或未初始化的客户端可能无法自动识别。请先确认**当前 MiniMax Code 实际使用的本地数据文件夹**，其中必须同时有以下内容。

```text
v2/
  sqlite/runtime-state.sqlite
  sessions/
```

在 PowerShell 中执行下面的命令，输入该 v2 文件夹的完整路径。不要填数据库文件本身、程序安装目录或被监测项目。无需向任何人发送这个路径。

```powershell
$dataDir = Read-Host "MiniMax Code v2 folder"
python -B setup_labwitness.py --data-dir "$dataDir"
python -B setup_labwitness.py --check
```

工具只读核对本地表结构，生成当前仓库的 `.local/config.json` 和 `.local/research-monitor-v3/agent.md`。它不会写 MiniMax 的数据库，也不会转移历史资料。检查通过不代表角色已注册或所选目录就是当前客户端正在使用的那份。多份目录无法判断时先核实客户端设置。

## 2. 在当前电脑注册角色

在 MiniMax Code 中将仓库根目录添加为本地项目。项目目录应能直接看到 `monitor.py`、`AGENTS.md` 和 `.minimax/skills/research-monitor/SKILL.md`。在普通项目对话中发送一次以下文字。

> 请检查当前 LabWitness 工作区。运行 python -B setup_labwitness.py --check，确认当前项目可以使用 research-monitor 技能。读取 .local/research-monitor-v3/agent.md，用 MiniMax 原生角色管理创建或核对同名本地角色。内部名称须为 research-monitor-v3，默认工作目录须为当前仓库的绝对路径。若已有同名角色绑定别处，暂停并说明。不要覆盖角色、写客户端数据库、改权限、接入来源或建立定时。最后列出核对结果。

没有原生角色管理能力时，可以在客户端支持的角色创建界面按生成的文件配置。内部名称、工作区和正文必须一致。模板中的 `{{WORKSPACE}}` 只在初始化时替换，导入应使用 **.local 下的生成文件**。角色由客户端原生管理，项目代码不负责写入客户端内部文件。已有旧版监测的电脑请勿直接覆盖原角色。

## 3. 一句话接入

另开普通本地对话，发一句即可。

| 场景 | 示例 |
| --- | --- |
| 本地 | 帮我监测 Codex 中的「传感器标定」对话。 |
| 自定义频率 | 监测 Claude Code 的「传感器标定」对话，每两小时一次。 |
| SSH | 监测 SSH 主机别名 lab-host 上 Codex 的「传感器标定」对话。 |

普通对话负责安排专用会话和原生定时。程序核实首报与封稿、定时目标、角色、时区和提示内容后返回已接入。默认北京时间 01:00 至 09:00 静默，实际执行取决于设备和客户端。第一次使用建议先选一段无敏感信息的测试对话。核对首报，再等一次自然触发，确认仍在同一专用会话。

SSH 需要本机 OpenSSH 客户端，已核对的主机密钥，可免交互登录的授权别名，以及远端可用的 Python 3。请使用仅具必要读取权限的账户。采集器通过 SSH 标准输入发送只读 Python 代码，不在远端安装服务。未配置 SSH 时只使用本机。不要向对话发送密码或密钥。

## 4. 常见问题

| 现象 | 排查 |
| --- | --- |
| 匹配为零或重名 | 确认软件、机器、完整标题及会话 ID。Codex 默认使用用户目录下的 .codex 或 CODEX_HOME，Claude 使用 .claude 或 CLAUDE_CONFIG_DIR。插件可能有自己的保存位置。 |
| 无法使用技能或角色 | 确认打开的是仓库根目录，检查隐藏的 .minimax 文件夹是否完整，核对角色内部名称和默认工作区。 |
| 首报一直待核 | 让普通接入对话检查本次状态。不要替监测员确认、改写记录或重复建定时。 |
| 能看首报但没有后续 | 核对原生定时已启用、目标是同一专用会话、电脑未休眠、账户可用、当前不在静默时段。 |
| 数据布局不兼容 | 暂停接入，在隔离环境适配新客户端。不要直接修改运行数据库或绕过回执检查。 |

## 5. 停止、更新与换机

说“停止这项监测，并核实本地采集和 MiniMax 定时都已停用”。本地 stop 与平台调度是两项操作。确认无待执行的定时，再归档对话。删除文件夹不会替你删除平台定时。

同一目录更新可在停用后执行 `git pull --ff-only`，再运行初始化和检查。换电脑、移动目录或更换客户端数据目录时，使用新克隆重新配置。旧电脑上绑定的来源路径、专用会话和回执不能直接移到另一台电脑。若只希望一台电脑持续汇报，先停掉旧电脑的监测。
