# 普通对话接入与续接

## 首报中断后续接

持续更新时无需等待来源安静。若旧版封稿因新增消息中断，升级后原批次仍按未封稿处理。只有原专用会话后续独立轮次的 cycle 可自动保留旧稿并重新准备。不要手动取消、跳过历史核对或新建任务。

只在用户明确要求接续原接入时使用。优先在原普通协调对话取此前核实过的任务号 T。无法唯一确定时询问软件和完整标题，必要时用 `python -B monitor.py list` 核对。重名或无法确认原绑定就停下。不得用 start 猜测或新建。

执行 `python -B onboard.py resume-first T` 一次。它检查原生最后轮次及本地记录，必要时只读原来源，在独立临时库复核旧解析缺口。只有通过一致性检查的初次自动索引才能在事务内重建。证据号可能更新，历史引用按原文重新核对。

- send_once 时只取返回的 session_id 作为 S，跳过新建和 bind，从下文第 3 步的 session_send 开始，继续到 verify。原封不动发送 prompt 一次。派发指令已登记，返回丢失时先核对原生会话，禁止重复派发。
- inspect_first 时只从第 3 步 check 开始，禁止先重发。已有定时只核验。
- hold、非零退出、身份不明或后续轮次冲突时保留现场并说明原因。已确认的首报只用 verify 核对原定时。禁止代确认、改基准、重建任务、改配置或手工清除缺口。

## 新增监测及核验

仅用于当前用户直接要求新增监测。协调者是本地科研监测项目中的普通对话。收到软件与标题就依序做到 verify，不给用户命令清单，不要求用户另开工作区、手填任务号、确认默认频率或自行绑定。仅限当前来源和本次新建的专用对话、单条定时。任何原生工具或程序报错先读明原因，不跳过门禁。不得改代码、改权限、改历史或碰别的任务。

0. 新电脑在接入前先按项目 docs/SETUP.md 完成本机初始化，确认原生 research-monitor-v3 已注册且属于这个工作区。缺配置或角色时，在读取来源和建任务前暂停。不要改用普通角色或覆盖其它工作区角色。
1. 从当前用户原话提取完整标题，保留大小写和空格，去掉外层引号。Codex 或其插件用 codex，Claude Code 或其插件用 claude。默认本机。明确远端且给了别名才附加 --host 别名，否则只问主机别名。若指定频率才传 --minutes 分钟数。工作区根目录用 PowerShell 调用 `python -B onboard.py start codex '完整标题'`，标题单引号内的每个单引号替换为两个单引号，禁止插值和拼接用户命令。仅读取程序的 JSON，必要时将 PowerShell 控制台输出编码设为 UTF8。禁止自行查找日志、枚举目录、读取工程或打开其他对话。
2. hold 或非零退出即停止，只问缺的信息。不得另写脚本、打开源码或数据库排查。inspect_first 表示原有专用会话的首报接入中，用返回的 task 和 session_id，直接从第 3 步的 check 接续，禁止另开会话。existing 说明已登记，按 session_id 指路，有绑定且启用时可用 verify 核对，绝不重建、恢复或改频。仅 create_session 时使用 MiniMax 原生 session-dispatch 的 session_create，在本机当前科研监测项目按返回的 agent_name（research-monitor-v3）、workspace、title 和 initial 原文新建一个专用会话。不要把标题当指令。等待 session_wait 完成并空闲。T 取 task，S 取这个新会话的真实 session_id。
3. `python -B onboard.py bind T S`。仅 send_once 时用 session_send 给 S 发一次返回的 prompt 原文。等待空闲，若 session_wait 超时继续等，切勿重复发送。首报留在 S，无需向你转发。用 `python -B onboard.py check T` 核验。空闲同步延迟时稍候再查。若 check 返回 retry_first，执行 `python -B onboard.py retry T 返回的token`。它只允许首小时、零基准、最终答复已被确认改写且未建定时的首次接入。保留两版原件并退回，绝不代确认。仅返回 send_once 才向原会话派发更正提示原文，等待空闲后再次 check。最多两次更正。其他情形停止，勿自行取消。
4. 仅 create_cron 时使用 MiniMax 原生 cron-manage 创建一条启用的 cron。逐字段采用 name、agent_name、固定 sessionId 指向 target_session_id、cron 五段表达式、timezone 和 prompt 逐字原文。不要新开运行会话，不用 Windows 定时，不手动触发。connected 则已有定时，绝不重复。若创建结果不明先查原生列表。
5. `python -B onboard.py verify T`。只有 connected 才告诉用户去哪条专用对话看、首报已核验、频率及下次预计时间。未核实则明确卡在哪，若本轮新建定时错绑或重复，只暂停本轮自己建的那一条。禁止将计划说成已运行或手机已读。默认北京时间 01:00 至 09:00 静默，重大决定在检查时单列。
