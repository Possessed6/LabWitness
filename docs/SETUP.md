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

## 6. V3.5 首报与恢复

- 首次接手 Codex 或 Claude Code 的长对话时，系统保留全量索引。所有用户指令、标记对话、代理转述和目标都要核对。待补读的历史工具输出达到 65,000 个字符，或可合并和按需查阅的记录达到 128 条时，旧工具输出改为按需核对。同一来源相同失败退出码合并计数。重试不扩大历史范围，后续增量仍按原规则核实。
- 在原普通对话说“继续接入上次的监测”。原握手完成、临时失联、未封稿中断时可复用专用会话。已封稿时只进入原有核验流程。派发指令有防重复登记，返回丢失时应核查原生记录。
- 支持初次自动接入、单一对话、未授权工程目录且没有人工档案修改的历史缺口重读。程序先在临时库重放，检查原始内容、授权和档案引用。核实后事务更新索引，证据编号可能变化。仍无法解析、来源改写或身份不明时保留原记录。
- 更新不需要迁移任务库或重建定时。包含隔离回归与模拟客户端测试。新版本未单独验证手机送达或真实定时唤醒。

排查时可以用 `python -B monitor.py status 任务号` 查看 parse_history 和 issue。若是上次派发结果不明，先核对原会话有没有产生新轮次，切勿手工重发、修改数据库或清除回执。旧解析器留下的缺口仅在新版能完整识别同一段历史时可恢复。升级本身不会启动采集或定时。

## 7. V3.5.1 原地更新与续接

在原普通接入会话发出请求即可。

> 请把当前 LabWitness 原地升级到 https://github.com/Possessed6/LabWitness 的 v3.5.1，保留原配置、监测对话和任务。按新版接入规范继续刚才中断的首报，核验成功后建立并核对原计划定时。

负责升级的 MiniMax Code 请按以下步骤操作。

1. 确认当前已有安装和工作区，先核实没有正在执行的本地汇报或将要触发的任务。保留 .local、projects、management、用户模板、角色、会话和原生定时。升级过程中不读被监测的工程文件，不上传任何本地数据。
2. Git 安装先确认 origin 对应 Possessed6/LabWitness，工作树无未提交的程序修改，记录当前提交。在原目录执行 `git fetch origin tag v3.5.1`，再执行 `git merge --ff-only v3.5.1`。遇到版本分叉、私有修改或更高版本时不覆盖、不降级。
3. 若是 v3.5.0 的 ZIP 安装，从官方仓库将两个版本的源码包解压至单独临时目录，核对原版和本机将要替换的文件，备份匹配的旧文件。仅更新 src/delivery.py、工作区 research-monitor 的 SKILL.md、references/report.md、references/onboard.md，添加 tests/test_v351.py。若原代码有自定义变更、目录结构不同或版本不明，保留现场，不混用发行包。不要用新目录替代原项目。
4. 在原工作区执行 `python -B install.py --check` 和 `python -B -m unittest discover -s tests -p test_v351.py`。自测失败或原生身份无法确认时，保留所有任务和待核材料，暂停续接并报告原因。
5. 仅在用户同时委托继续接入时，重新读取 `.minimax/skills/research-monitor/references/onboard.md` 和 references/report.md。执行 resume-first，复用原专用会话。只有 check 核对首份正式简报并返回 create_cron 后才创建一条指定定时，用 verify 检查结果。已有定时不能叠加。来源持续更新无需单独等待，遇到重要变化或来源不完整时按程序给出的具体原因处理。
