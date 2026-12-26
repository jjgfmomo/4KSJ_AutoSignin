# 修改记录

## v2.3.0（2026-12-26）

新增自建推送服务（ntfy）支持，可替代 Server酱：

- `NotifyConfig` 新增 `ntfy_url`、`ntfy_topic`、`ntfy_token`；`Notifier` 新增 `_send_ntfy`：JSON `POST` 到 ntfy 服务根地址（`{"topic","title","message","priority":3}`），Token 通过 `Authorization: Bearer tk_...` 发送；地址与主题必须成对配置，部分缺失报 `ConfigError`；失败只记录不抛出。
- 环境变量：4ksj 使用 `FOURKSJ_NTFY_URL` / `FOURKSJ_NTFY_TOPIC` / `FOURKSJ_NTFY_TOKEN`（也支持 `[notify]` 的 `ntfy_url` / `ntfy_topic` / `ntfy_token`）；V2free 优先 `V2FREE_NTFY_*`，未设置回退 `FOURKSJ_NTFY_*`；`public_dict()` 不输出 Token。
- 工作流 `signin.yml` 与 `v2free.yml` 增加 ntfy Variables/Secrets 注入；`v2free.yml` 支持 `V2FREE_*` 回退 `FOURKSJ_*`。
- 新增 `deploy/ntfy/` 一键部署包：`docker-compose.yml`（`binwiederhier/ntfy:latest` + `caddy:2-alpine` 自动 HTTPS；默认 `auth-default-access: deny-all`、消息缓存 72h、Caddy 反向代理、ntfy 仅监听 127.0.0.1:2586 供健康检查；可选的 `NTFY_UPSTREAM_BASE_URL=https://ntfy.sh` 用于 iOS 官方 App 即时唤醒，正文仍从自建服务器读取）、`Caddyfile`、`setup.sh`、`.env.example`、`.gitignore`。
- `setup.sh` 自动安装 Docker（如缺失）、放行 ufw/iptables 80/443、启动服务、等待健康检查、创建管理员 `admin` 与只写机器人 `4ksj`、给 `4ksj` 仅授予主题 `4ksj-push` 的 `write-only` 权限并生成 `tk_...` Token，打印 App 登录密码与 GitHub 配置；`.env` 与 `.github-token` 权限 600 且被忽略。
- 本地真实容器验证：`binwiederhier/ntfy:latest`（ntfy 2.39.0）启动、创建用户、ACL、Token；`Notifier` 使用 Token 成功发布到 `4ksj-push`，管理员可查询到标题与正文，机器人读取返回 HTTP 403；发现并修正 ntfy 2.39.0 发布接口应 POST 到服务根地址（`/v1/publish` 会被当作主题名报 topic name is not allowed），并修正 Token 提取方式（输出行为 `token tk_... expires ...`）。
- 测试：新增 5 项 ntfy 单元测试（载荷/Token、无 Token/斜杠、失败不抛出、残缺配置报错、V2free 配置回退与校验），测试总数 93 → 98，全部通过；版本升至 2.3.0；README/.env.example 增加自建推送服务章节与免费服务器对比说明（Oracle Cloud Always Free / Google Cloud / Serv00 / Cloudflare Workers，并说明银行卡验证与风险）。

## v2.2.0（2026-12-26）

新增 V2free（`https://v2free.org`，SSPanel-Uim）每日不定时签到：

- 新增 `fourksj/v2free.py` 与顶层入口 `v2free.py`（`python3 v2free.py [--dry-run] [--json] [--skip-notify] [--random-delay MAX_SECONDS] [-v] [--log-file PATH]`），同时支持 `python3 -m fourksj.v2free` 与 `run` 子命令写法。
- 两种认证方式：`V2FREE_EMAIL` + `V2FREE_PASSWORD`（推荐 GitHub Actions，每次用 runner 新 IP 登录获取 Cookie；`POST /auth/login` 同时提交 `passwd` 与 `password` 兼容 SSPanel 新旧版本）或 `V2FREE_COOKIE`（浏览器完整 Cookie，优先于账号密码；需包含 `uid`、`email`、`key`、`ip`、`expire_in`）。登录前后用 `GET /user` 校验登录态，避免把 302 `/auth/login` 误判成功。
- 新增 `POST /user/checkin` 签到：携带 `X-Requested-With: XMLHttpRequest`、`Origin`、`Referer` 与 Chrome 159 UA；解析 JSON 为 `success`（`ret=1`，标题带接口 msg 如“获得了 xxxMB 流量”）、`already`（暂时还不能签到 / 今日已签到）、`failed`；验证码、Cloudflare 挑战页单独识别并报 `CaptchaRequired`，两步验证（`HX-Redirect: /auth/mfa` / “请完成二步认证”）明确报错并提示改用 Cookie 模式；不绕过任何验证码或 Cloudflare 验证。
- 通知复用 `Notifier`：优先读取 `V2FREE_SERVERCHAN_KEY` / `V2FREE_PUSHPLUS_TOKEN` / `V2FREE_WEBHOOK_URL`，未设置回退 `FOURKSJ_*`；日志、JSON、通知均不输出密码或 Cookie。
- 新增共享工具 `fourksj/cookie_util.py`（Cookie 请求头规范化与加载进 CookieJar，兼容 `Cookie:` 前缀），`fourksj/client.py` 改为复用；保持 4ksj 原有行为不变。
- 新增 `.github/workflows/v2free.yml`：每天 `00:47 UTC`（北京 `08:47`）触发后 `--random-delay 14400` 随机等待 0–4 小时（约北京 08:47–12:47），job 超时 360 分钟；支持 `workflow_dispatch` 的 `dry_run` 与 `delay_max_seconds`，Secrets 支持 `V2FREE_COOKIE` / `V2FREE_EMAIL` / `V2FREE_PASSWORD` / `V2FREE_CODE` 与通知变量。
- 新增 `tests/test_v2free.py` 23 项测试：本地 Mock SSPanel 端到端覆盖密码登录+签到、重复签到、Cookie 有效/不完整/失效、明文密码错误、两步验证、登录与签到验证码、Cloudflare 挑战、会话失效 302、通知脱敏、dry-run 不发请求、随机延迟（dry-run 不等待）、CLI JSON/文本/退出码 0/1/2 与 Cookie 模式。测试总数 70 → 93，全部通过；`python3 scripts/check.py` 通过。
- 真实接口调研结论（2026-12-26）：v2free.org 登录页可访问（SSPanel-Uim material 主题），未登录请求 `/user` 与 `/user/checkin` 均 302 跳转 `/auth/login`；用户提供的浏览器请求 Cookie 缺少 `uid/email/key`，无法作为登录态使用，因此真实签到需用户配置邮箱密码或完整 Cookie 后验收。
- `pyproject.toml` 增加 `v2free` 命令入口，版本升至 `2.2.0`；README / `.env.example` 增补 V2free 使用、Actions、青龙与 Docker 说明。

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