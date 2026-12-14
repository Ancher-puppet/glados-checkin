# GLaDOS 签到提醒

[打开官网签到页](https://glados.cloud/console/checkin) · Mac 上也可双击 `GLaDOS.webloc`。先看今日状态，未签到时自己点一次 **Checkin**，以当天积分流水为准。快捷方式不含登录信息。

[2026-12-14 的运行记录](https://github.com/Ancher-puppet/glados-checkin/actions/runs/49212476274) 显示，网页验证已通过，但签到接口返回 `code=6, reason=bot`，明确不允许机器签到。本版只读积分，不加载签到页、不提交、不操作验证框。

## 替换旧版

1. 发布前先到 **Actions → GLaDOS Daily Check-in → … → Disable workflow** 暂停旧版。不要重新运行旧记录，它们仍使用旧代码。
2. 将新版合入默认分支，确认 `.github/workflows/checkin.yml` 已变为「GLaDOS 签到提醒（仅查积分）」。只需要本地快捷方式就保持停用，无需设置凭据。
3. 如需云端提醒，保留来自同一次登录的 `GLADOS_COOKIE` 和 `GLADOS_USER_AGENT` 两项 Repository Secrets，重新启用新版，并确认 GitHub 已开启 Actions 失败通知。不要把凭据放进文件、普通变量或日志。

北京时间每天 09:07 计划运行，可能延迟。只允许当天创建的首个计划任务查询一次，重跑、重复调度和无法核实任务记录时不访问官网。不再为保活自动向仓库写提交。

- 查到当日签到记录：正常结束。
- 未查到、登录过期、限流、超时或返回异常：标红提醒，摘要里有官网链接。**红色表示需要查看，不表示一定没签上**。不补签、不跟随重定向，第二天才再查。
- 云端和本地不共享查询记录。直接运行 `python3 checkin.py` 需要同名环境变量，并在 `~/.glados-checkin/` 下按北京时间创建空日期文件。不要多处部署。

离线测试：Python 3.11+，在仓库根目录执行 `python3 -m unittest discover -s tests -v`。无第三方依赖，不连接官网。
