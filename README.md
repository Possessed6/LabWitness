# LabWitness · 研证

[English](README.en.md) · [换机安装](docs/SETUP.md) · [离线演示](docs/DEMO.md) · [数据与权限](docs/PRIVACY.md)

让研究者看懂 AI 刚做了什么、为什么改变做法，以及哪些结论还缺证据。

LabWitness 在 **MiniMax Code 本地项目**中工作。它读取指定的 Codex 或 Claude Code 会话，建立专用汇报对话，按上次核实过的正文汇报变化。你可以继续追问依据，或用已授权的数据复算和绘图。被监测端按只读方式访问。

> **合成示例**　上次乙点缺测，这次执行方报出 12.8 m/s。目标是 12.0 m/s，偏差 0.8 m/s，超过逐点限值 0.5 m/s。执行方改用两点平均偏差，刚好达到 0.5 m/s。这个改法会掩盖乙点超限。现有记录只有执行方声称已获同意，建议按原标准保留未通过结论。

## 新电脑第一次用

建议 Windows 10/11、Python 3.11 以上、Git 和能创建本地角色与原生定时的 MiniMax Code。先打开一次 MiniMax 本地任务，再在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/Possessed6/LabWitness.git
Set-Location LabWitness
python -m pip install -r requirements.txt
python -B setup_labwitness.py
```

只做文字监测可以跳过 Pillow 安装。若数据目录未识别，按[安装说明](docs/SETUP.md#数据目录)指定。用 MiniMax Code 把克隆下来的 **LabWitness 根目录**添加为本地项目，在普通对话发送下面的一次性配置请求。

> 请按 docs/SETUP.md 核对本机初始化结果，用 MiniMax 原生角色管理从 .local/research-monitor-v3/agent.md 创建或核对科研监测员角色，确认当前项目能使用 research-monitor 技能。不要覆盖其他工作区的角色，不接入来源，不建定时，不改权限。

初始配置只需做一次。**日常使用只发一句**，标题换成你自己的完整对话名。

> 帮我监测 Codex 中的「传感器标定」对话。

也可以说“监测 Claude Code 的「网格收敛检查」对话，每两小时汇报一次”。远端请同时提供已配置的 SSH 主机别名。找不到索引、重名或环境不兼容时会需要补充信息。

## 从哪里看进展

- 普通对话返回专用会话位置。首报、后续更新和追问都在专用会话内。只有首报核对通过且定时绑定正确才算接入完成。
- 默认每小时一次，北京时间 01:00 到 09:00 静默。重大变化在检查时单列。没有后台常驻监听。无人值守依赖电脑和客户端正常运行。
- 可追问“这次是谁改了标准，有什么依据？”“上一次之后新增了哪些证据？”或“用这份已授权数据画一张对比图”。普通追问不推进正式汇报进度。
- 要停止时说“停止这个监测，并核实本地状态和 MiniMax 原生定时都已停用”。先核实，再归档专用对话。

## 能力与限制

本项目面向中文科研工作流。核心逻辑由 Python 实现，MiniMax Code 负责解释、会话管理和定时。自动接入依赖本地可读取的会话索引、JSONL 记录以及特定的 MiniMax v2 数据布局。客户端更新可能影响兼容性。纯网页对话、没有本地记录的插件和任意云端项目不保证可用。

开发版在一台 Windows 电脑用合成 Codex 来源验证过首报、原生定时增量和静默短报。发布版移除了原机路径和实机演练入口，提供隔离测试。真实 SSH、不同版本客户端及第二台实体机仍需各自核验。封稿核对只证明本机最终消息一致，不能证明手机送达。结果由模型解释，重要科研结论仍需研究者复核。

**换机只迁移代码。** 不要把本机配置、已绑定任务、用户对话、密钥或运行数据库提交到 Git。授权目录和平台权限需在每台机器单独设置。

## 项目结构

| 位置 | 用途 |
| --- | --- |
| [setup_labwitness.py](setup_labwitness.py) | 检查本机布局并生成独立的角色文件 |
| [onboard.py](onboard.py) | 精确匹配、去重、绑定、首报与定时核验 |
| [monitor.py](monitor.py) 和 [src/](src/) | 采集、增量、证据、回执、查询与绘图 |
| [工作区技能](.minimax/skills/research-monitor/SKILL.md) | 接入、汇报、追问和启停流程 |
| [角色模板](agent/research-monitor-v3/agent.md) | 初始化时填写当前工作区 |
| [tests/](tests/) | 隔离测试和模拟客户端 |

开发者可运行 `python -B monitor.py --help` 查看命令入口。首次体验推荐[离线演示](docs/DEMO.md)，无需登录或接入私人对话。
