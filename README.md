# GLaDOS 每日签到

GitHub Actions 每天北京时间 09:07 自动签到。当天已签就跳过，没签就点一次 **Checkin**，然后核对积分记录。

## 使用

1. Fork 本仓库，在 **Actions** 页面启用工作流。
2. 用 Chrome 登录 [GLaDOS](https://glados.cloud/console/checkin)，打开开发者工具的 **Network** 面板，刷新页面，选中一个发往 `glados.cloud` 的请求。
3. 在仓库的 **Settings → Secrets and variables → Actions** 中添加两个 Repository secrets：

   | 名称 | 填写内容 |
   | --- | --- |
   | `GLADOS_COOKIE` | 请求头中的 `Cookie` 值 |
   | `GLADOS_USER_AGENT` | 同一请求的 `User-Agent` 值 |

## 手动运行

打开 **Actions → GLaDOS 每日签到 → Run workflow**，选择 `main` 并确认。手动和定时任务共用每天一次的签到机会。当天再次手动运行时，只查积分。

## 查看结果

在 **Actions → GLaDOS 每日签到** 查看当天结果。签到失败时，任务会标红，摘要里有[手动签到入口](https://glados.cloud/console/checkin)。遇到网页验证、超时或网站拒绝时，当天不再重试。
