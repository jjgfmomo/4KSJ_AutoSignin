# 修改记录

## v2.1.0（2026-12-26）

适配 `https://www.4ksj.org/` 每日不定时间登录：

- 实测 4ksj.org 为可用 Discuz! X3.5 论坛，未发现签到插件（`/qiandao/` 404，常见签到 plugin 提示“插件不存在或已关闭”）。
- 实测登录页启用 Discuz 图片验证码（`seccode`/`updateseccode`），直接 POST 账号密码返回“抱歉，验证码填写错误”；工具保持不绕过验证码的边界。
- 默认目标改为 `https://www.4ksj.org`，新增 `mode = "login"`（默认，仅登录/校验会话）与 `mode = "checkin"`（兼容原签到流程）。
- 新增 Cookie 会话模式：`FOURKSJ_COOKIE` / `[site].cookie`，浏览器手动登录后复制 Cookie，客户端加载进独立 CookieJar，访问首页校验 `discuz_uid`；Cookie 失效明确报错；Cookie 模式不调用退出登录以保留会话；日志/JSON 不输出 Cookie。
- 登录 POST 增加 `cookietime=2592000`，登录后保存页面 formhash 以便 `login` 模式正常退出（非 Cookie 模式）。
- CLI 新增 `--mode login|checkin` 与 `--random-delay MAX_SECONDS`（执行前随机等待 0~MAX 秒，dry-run 不等待），支持每天不定时间运行。
- GitHub Actions `signin.yml` 改为“4KSJ 每日随机时间登录”：每天 00:17 UTC（北京 08:17）触发后随机等待 0–4 小时（`--random-delay 14400`），job 超时 360 分钟；支持 `FOURKSJ_COOKIE` Secret、`FOURKSJ_MODE`/`FOURKSJ_BASE_URL` Variables 与手动触发（dry-run / 自定义延迟）。
- `doctor` 新增“登录图片验证码”检测与提示；配置/README/示例模板更新说明；修复 GitHub Actions 未配置 secret 以空字符串注入时的凭据校验。
- 新增登录模式、Cookie 会话、随机延迟、验证码检测等测试，测试总数 54 → 70，全部通过；真实 4ksj.org 验证：doctor 可用并识别验证码，密码登录被验证码拦截，无效 Cookie 报失效。
- 版本号升至 2.1.0。

## v2.0.0（2026-12-26）

全面重写为模块化、零依赖的 Discuz 自动签到工具：

- 新增 `fourksj/` 包：`discuz.py`（解析/分类纯函数）、`client.py`（标准库 urllib 客户端、Cookie、超时、指数退避重试、GZip/GBK 兼容）、`config.py`（TOML + 环境变量 + 多账号 + 脱敏）、`notifier.py`（Server酱/PushPlus/Webhook）、`runner.py`（多账号编排、失败隔离、汇总通知）、`cli.py`（run/doctor/init-config）。
- `4ksj.py` 改为兼容入口；移除硬编码账号密码/通知 Key 与失效的 `httpx` 实现。
- 新增 `doctor` 站点体检：识别域名停放页、非 Discuz 站点、验证码页；新增 `--dry-run`、`--json`、`--skip-notify`、`-v`、`--log-file`、`init-config`。
- 新增配置模板 `config.example.toml`、`.env.example`、`Dockerfile`、`.dockerignore`。
- 新增 GitHub Actions：`ci.yml`（Python 3.11/3.12/3.14 测试）与 `signin.yml`（定时签到 + 手动触发 + 可选 dry-run）；移除上游不适用于本 fork 的 PyPI 发布工作流。
- 新增 54 项标准库 `unittest`（含本地 Mock Discuz 端到端集成、CLI、通知、配置、解析器与编排测试）。
- 站点现状适配：`www.4ksj.com` 已变为域名停放页；4K世界新域名 `4kzn.com` 为 WordPress/OneNav 站点，无每日签到入口。项目改为通过 `base_url` 与签到路径配置适配其它 Discuz 站点，并在 `doctor` 与 README 中明确提示。
- 安全：清理 fork 历史中曾提交的真实账号密码（改为无历史的新提交，原提交不再包含在当前分支）；日志/报告脱敏，禁止绕过验证码。