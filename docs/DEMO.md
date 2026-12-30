# 无需接入真实项目的离线验收

在仓库根目录使用 PowerShell。安装依赖后，下列测试使用临时目录和模拟客户端。常规用户不需要运行完整测试。

```powershell
python -m pip install -r requirements.txt
python -B -m unittest discover -s tests -p "test_onboarding_chain.py" -v
```

第一项走通合成接入、角色握手、首报封稿和计划检查。第二项让模拟客户端改写最终正文，验证系统能拦截、留存两版、重试并保持原基准。这里不会创建实际的原生会话和定时。

## 查看一份合成结果

```powershell
$result = python -B tests/cli_acceptance_v3.py | ConvertFrom-Json
$result.accepted_reports
$result.chart
$result.audit
```

这组测试在隔离目录模拟来源、回执、断连恢复、绘图和停用。查看 `unchanged_sources`、`simulated_store_unchanged_by_cli` 和 `audit`。模拟来源的四个测点绝对差为 0.01、0.03、0.10、0.01，平均值 0.0375。若逐点上限为 0.05，第三点不达标，不能据平均值判定整体验收通过。

## 完整测试

```powershell
python -B -m unittest discover -s tests
```

Windows 中文图表测试依赖微软雅黑常规和粗体。离线通过可验证程序行为，真实客户端的登录、角色、采集权限和定时能力需另行核对。
