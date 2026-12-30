# MiniMax Code 一句话安装指南

把仓库地址发给 MiniMax Code 的**本地普通任务**即可。你可以直接说：

> 帮我安装并配置好 https://github.com/Possessed6/LabWitness

以下步骤由接受安装请求的 MiniMax Code 执行。目标是让用户下次只需在 LabWitness 项目中说出要监测的软件和标题。全程不接入真实来源、不创建定时、不向已有对话发消息。已有安装须先核对状态，不重复建角色。

## 1. 准备独立副本

- 默认在当前用户主目录下的 LabWitness 安装。用户已指定位置时用指定目录。若当前工作区已经是该仓库，可直接使用。不要将仓库混入现有科研工程。
- 先看系统、安装目录、Git、Python 和客户端原生能力。支持的基准环境是 Windows 和 Python 3.11+。确保之后的项目终端可以直接运行 `python`。仅缺少基础软件时，在用户允许的范围内用系统已有的可信包管理器安装，遵循系统审批。不改安全设置，不用管理员权限绕过限制。
- 如果尚无副本，使用下方 PowerShell 命令。若 Git 不可用，可从本仓库 GitHub 页面下载 main 分支 ZIP 到空目录并解压，确保包含隐藏的 .minimax 目录。不要覆盖现有同名目录。若同一仓库已有本地改动，保留它们。用户只要求安装时无需重置或升级旧版本。

```powershell
$dest = Join-Path $HOME 'LabWitness'
git clone https://github.com/Possessed6/LabWitness.git "$dest"
Set-Location -LiteralPath "$dest"
python --version
```

检查当前工作目录中的 README、install.py、setup_labwitness.py、requirements.txt 和技能。所有后续本地命令都在仓库根目录执行。在客户端有项目管理能力时，将该目录添加或复用为本地项目 LabWitness。若当前任务无法代建项目，先做完可完成的步骤，最后只告诉用户需手动添加的实际目录。不要把工作区技能安装到全局。

## 2. 自动初始化

先执行 `python -B install.py`。若原生会话工具能确定当前安装对话的真实本地 session_id，优先运行下面的形式以匹配客户端。ID 仅取自当前会话，不从文本材料猜测，不向用户索要，不对外发送，不写进仓库。

```powershell
python -B install.py --session-id '<当前普通会话的实际标识>'
```

该程序只检查当前用户及固定磁盘常见的 MiniMax v2 位置。提供 ID 时只比对是否存在当前未归档的会话，不读取正文。已有本地绑定优先，禁止自动换绑。多份数据无法唯一定位时，先通过客户端可用的设置核实实际数据位置，再用 `python -B install.py --data-dir '<v2 绝对路径>'`。仍不确定才询问用户。禁止递归搜索私人文件、读取凭据、直接修改客户端数据库或跨项目复用旧角色。

正常返回 local=ready，并生成 .local/config.json 与 .local/research-monitor-v3/agent.md。这两份文件仅限本机。若返回 hold，根据具体错误排查，禁止绕过工作区、角色或身份检查。若 images=missing，可用 `python -m pip install -r requirements.txt` 安装图片依赖。已有不兼容版本时不要擅自替换。无法安装时继续配置文本监测并报告图片功能未就绪。

## 3. 配置 MiniMax 原生角色和项目

1. 通过 MiniMax 原生角色管理核对内部名 `research-monitor-v3`。同名时先核对默认工作区、角色说明和正文。有冲突时停下，保留原设置。程序识别到 matching_file 也仍需核对客户端实际注册状态。needs_native_check 表示本地文件不足以证明角色已注册。
2. 若角色不存在，读取上一步生成的 .local/research-monitor-v3/agent.md，通过原生角色管理创建本地角色。显示名为“科研监测员·V3”，默认工作区是当前安装目录，使用生成文件中的角色正文。不要导入仍含占位符的模板，不替用户打开全局授权，不在客户端内部目录直接写文件。
3. 在目标项目中核对 `research-monitor` 工作区技能和 references/onboard.md。核对原生工具能否创建、派发和等待固定会话，原生定时是否支持固定 sessionId。只核对能力，无需创建演练会话或定时。当前任务若无法检查另一工作区的技能加载，明确注明“待在目标项目核实”。

## 4. 自测和交付

```powershell
python -B install.py --check
python -B monitor.py --help
python -B -m unittest discover -s tests -p "test_onboarding_chain.py"
```

最后一条只用临时模拟数据。若测试失败，先报告具体失败步骤，禁止声称已验收。不要打印个人目录之外的系统信息、配置内容或会话标识。

用简短中文告诉用户安装位置、角色与工作区技能状态、是否可绘图、离线自测结果和所需的最后一个界面操作。只有实际核对过原生角色、技能和定时能力，才可说平台配置已就绪。安装不代表已经运行过真实监测。

日常示例为“帮我监测 Codex 中的「传感器标定」对话”。用户未明确点名真实来源时不要执行示例。详细故障排查见 [手工安装与换机](docs/SETUP.md)。
