# 4KSJ AutoLogin / AutoSignin v2.1

一个**零第三方依赖**的 Discuz 每日自动登录 / 签到工具，当前默认目标为 **https://www.4ksj.org/**（4K世界，Discuz! X3.5）：每天在**不固定的时间**执行一次登录/会话校验；同时保留多账号、Discuz 签到插件适配、通知、Docker、GitHub Actions 与青龙面板支持。

> **2026-12-26 实测站点说明**
>
> - `https://www.4ksj.org/` 可正常访问，是 **Discuz! X3.5** 论坛（`Discuz 登录入口：可用`）。
> - 未发现每日签到插件：`/qiandao/` 返回 404，常见 `plugin.php?id=...sign` 均提示“插件不存在或已关闭”。因此默认模式改为 `login`（每天登录/验证会话一次，不签到）。
> - **登录页需要图形验证码**：直接 POST 账号密码会返回“抱歉，验证码填写错误”。本工具**不会识别或绕过验证码**。
> - 为此新增 **Cookie 会话模式**：你在浏览器里手动登录 4ksj.org 一次（勾选“自动登录”），把浏览器请求头里的 `Cookie` 整串保存为 `FOURKSJ_COOKIE`；脚本每天用这个已登录会话访问首页校验登录态并保活。Cookie 失效时会明确报错提醒你重新复制。
> - 原 `www.4ksj.com` 已是域名停放页；`4kzn.com` 是 WordPress/OneNav 站点，无签到入口。
> - 运行前请先执行 `python3 4ksj.py doctor`；默认每天随机时间由 GitHub Actions 工作流在固定触发后再**随机等待 0–4 小时**实现（约北京时间 08:17–12:17），也可在本机用 `--random-delay` 自定义。

---

## 快速开始（4ksj.org 推荐：Cookie 会话模式）

要求：**Python 3.9+**（只使用环境变量时 3.9+ 即可；读取 `config.toml` 需要 Python 3.11+ 或安装 `tomli`）。

```bash
git clone git@github.com:jjgfmomo/4KSJ_AutoSignin.git
cd 4KSJ_AutoSignin

# 1) 在 Chrome 手动登录 https://www.4ksj.org/ 并勾选“自动登录”
#    F12 → Network → 刷新 → 点 www.4ksj.org 的请求 → Request Headers → 复制 Cookie 整串
export FOURKSJ_COOKIE='粘贴浏览器 Cookie 请求头的整串内容'

# 2) 体检站点（可单独运行，Cookie 仅用于通过本地配置校验）
python3 4ksj.py doctor

# 3) 演练：只校验配置，不发网络请求、不等待
python3 4ksj.py run --dry-run

# 4) 立即验证登录会话
python3 4ksj.py run

# 5) 随机延迟 0~14400 秒后执行（每天不定时间）
python3 4ksj.py run --random-delay 14400
```

> 不要把 Cookie 发到聊天窗口、写进仓库或 README；它等同于你的登录态。Cookie 有过期时间，收到“Cookie 已失效”通知/报错后，在浏览器重新登录并更新 Secret 即可。

**如何从 Chrome 复制 Cookie（详细）**

1. Chrome 打开 `https://www.4ksj.org/`，登录账号并勾选“自动登录”。
2. 按 `F12` 打开开发者工具 → `Network（网络）` → 按 `Ctrl+R / Cmd+R` 刷新。
3. 点左侧任意一条 `www.4ksj.org` 的请求（文档类型）。
4. 右侧 `Headers（标头）` → `Request Headers（请求标头）` → 找到 `Cookie:`，复制冒号后面的完整字符串（通常包含 `fRU4_2132_saltkey=...; fRU4_2132_auth=...` 等）。
5. 把它设为环境变量 `FOURKSJ_COOKIE` 或 GitHub Secret `FOURKSJ_COOKIE`。

如果使用账号密码模式（适合没有验证码的其它 Discuz 站点）：

```bash
export FOURKSJ_USERNAME='你的账号'
export FOURKSJ_PASSWORD='你的密码'
python3 4ksj.py run --mode login    # 仅登录；4ksj.org 会被验证码拦截并如实报错
python3 4ksj.py run --mode checkin  # 登录并调用签到插件（需要目标站有对应插件）
```

> 在 `www.4ksj.org` 上，账号密码自动登录会因图形验证码失败（退出码 1，提示改用 `FOURKSJ_COOKIE`）；这是有意的边界，不会尝试绕过验证码。Cookie 会话模式在 Cookie 有效时退出码为 0。

---

## 命令说明

```text
python3 4ksj.py [run] [--config PATH] [--mode login|checkin] [--random-delay MAX_SECONDS]
                [--dry-run] [--json] [--skip-notify] [-v] [--log-file PATH]
python3 4ksj.py doctor [--config PATH] [--url URL] [-v]
python3 4ksj.py init-config [--output config.toml] [--force]
python3 4ksj.py --version
```

- 默认子命令 `run`；默认模式 `login`（仅登录/会话校验），`--mode checkin` 才调用 Discuz 签到插件。
- `--random-delay MAX_SECONDS`：执行前随机等待 `0~MAX_SECONDS` 秒（`--dry-run` 时不等待），用于“每天不定时间”运行。
- `--json`：stdout 只输出 JSON，日志走 stderr，便于自动化解析。
- `--dry-run`：只校验配置，不登录、不签到、不推送。
- `doctor`：输出能否访问、HTTP 状态、最终地址、是否停放、是否 Discuz 登录入口、**是否要求登录图片验证码**。

**退出码**

| 退出码 | 含义 |
| :--- | :--- |
| `0` | 所有账号登录成功 / 签到成功或已签（或 dry-run 完成） |
| `1` | 至少一个账号失败（如 Cookie 失效、验证码拦截、网络错误） |
| `2` | 配置错误（缺少凭据、字段非法、配置文件不存在等） |
| `3` | `doctor` 判断站点不可用 / 已停放 / 非 Discuz |

`--json` 登录模式输出示例：

```json
{
  "version": "2.1.0",
  "site": "https://www.4ksj.org",
  "mode": "login",
  "dry_run": false,
  "started_at": "2026-12-26T14:00:00+08:00",
  "finished_at": "2026-12-26T14:00:02+08:00",
  "totals": {"logged_in": 1, "success": 0, "already": 0, "failed": 0, "skipped": 0, "delta": 0},
  "accounts": [
    {
      "account": "Cookie 会话",
      "username_masked": "***",
      "status": "logged_in",
      "message": "Cookie 登录有效（每日登录，不签到）",
      "coins_before": null,
      "coins_after": null,
      "delta": null
    }
  ],
  "notifications": []
}
```

---

## 配置项

配置文件 `config.toml`（`--config` 或 `FOURKSJ_CONFIG`）支持 `${VAR}` 占位符，引用不存在会直接报错。`init-config` 生成的模板已预置 `base_url = "https://www.4ksj.org"` 与 `mode = "login"`。

### `[site]`

| 字段 | 默认值 | 环境变量 | 说明 |
| :--- | :--- | :--- | :--- |
| `base_url` | `https://www.4ksj.org` | `FOURKSJ_BASE_URL` | 目标论坛地址 |
| `mode` | `login` | `FOURKSJ_MODE` | `login` = 每日仅登录/校验会话；`checkin` = 登录后签到 |
| `cookie` | 空 | `FOURKSJ_COOKIE` | Cookie 会话请求头；设置后优先于账号密码，只需一个会话。可带 `Cookie:` 前缀 |
| `timeout` | `15` | `FOURKSJ_TIMEOUT` | 单次 HTTP 请求超时（秒） |
| `retries` | `2` | `FOURKSJ_RETRIES` | 网络错误/408/425/429/5xx 重试次数 |
| `backoff` | `1.5` | `FOURKSJ_BACKOFF` | 退避基数（秒） |
| `proxy` | 空 | `FOURKSJ_PROXY` | 显式 HTTP/HTTPS 代理；留空直连 |
| `verify_tls` | `true` | `FOURKSJ_VERIFY_TLS` | 是否校验证书 |
| `account_delay` | `1.0` | `FOURKSJ_ACCOUNT_DELAY` | 多账号间隔秒数 |
| `login_path` | `/member.php?mod=logging&action=login` | — | 登录页路径 |
| `checkin_page_path` | `/qiandao/` | `FOURKSJ_CHECKIN_PAGE_PATH` | 签到页（仅 `checkin` 模式） |
| `checkin_path` | `/qiandao.php?sign={formhash}` | `FOURKSJ_CHECKIN_PATH` | 签到接口模板（仅 `checkin` 模式） |
| `logout_path` | `/member.php?mod=logging&action=logout&formhash={formhash}` | — | 退出路径（Cookie 模式不会退出，以保留会话） |
| `user_agent` | Chrome 122 UA | — | 自定义 User-Agent |

### `[notify]`

| 字段 | 环境变量 | 说明 |
| :--- | :--- | :--- |
| `serverchan_key` | `FOURKSJ_SERVERCHAN_KEY` | Server酱 SendKey |
| `pushplus_token` | `FOURKSJ_PUSHPLUS_TOKEN` | PushPlus token |
| `webhook_url` | `FOURKSJ_WEBHOOK_URL` | 通用 Webhook，POST `{"title": "...", "content": "..."}` |

通知里不会包含密码或 Cookie；登录模式单账号成功标题为“4K世界每日登录：登录成功”，失败为“4K世界每日登录：失败”。

### `[[accounts]]` 与多账号（仅非 Cookie 模式）

```toml
[[accounts]]
name = "主账号"
username = "${FOURKSJ_USERNAME}"
password = "${FOURKSJ_PASSWORD}"
enabled = true
```

也可以只用环境变量：`FOURKSJ_USERNAME` / `FOURKSJ_PASSWORD`，追加多账号用 `FOURKSJ_USERNAME_2`…`_9`。**设置 `FOURKSJ_COOKIE` 后进入 Cookie 会话模式，账号密码与 `[[accounts]]` 会被忽略**，只运行一个“Cookie 会话”。

---

## GitHub Actions 每天不定时间登录

仓库 `.github/workflows/signin.yml` 已配置：

- 每天 `00:17 UTC`（北京时间 `08:17`）触发，随后通过 `--random-delay 14400` 随机等待 **0–4 小时**再执行，因此每天实际登录时间不固定（约北京时间 **08:17–12:17**；GitHub 调度本身可能延迟几分钟）。job 超时设为 360 分钟以容纳等待。
- 也支持在 Actions 页面 **Run workflow** 手动触发；`dry_run=true` 只校验配置，`delay_max_seconds` 默认 `0` 立即执行。

**配置步骤**

1. 在 Chrome 登录 `https://www.4ksj.org/`（勾选自动登录），按上文复制 Cookie。
2. 打开仓库 **Settings → Secrets and variables → Actions → Secrets**，新建 Secret：
   - `FOURKSJ_COOKIE`（**推荐，4ksj.org 用这个**）：粘贴完整 Cookie 字符串。
   - 或（无验证码的其它 Discuz 站点）`FOURKSJ_USERNAME`、`FOURKSJ_PASSWORD`。
   - 可选：`FOURKSJ_SERVERCHAN_KEY`、`FOURKSJ_PUSHPLUS_TOKEN`、`FOURKSJ_WEBHOOK_URL`。
3. **Variables** 可选：`FOURKSJ_BASE_URL`（默认已是 `https://www.4ksj.org`）、`FOURKSJ_MODE`（默认 `login`）。
4. 打开 **Actions → 4KSJ 每日随机时间登录 → Run workflow**，先勾选 `dry_run=true` 验证配置，再手动运行一次验证 Cookie 有效。
5. Fork 仓库默认可能禁用工作流：在 Actions 页面点击 **Enable workflow**；Fork 仓库连续 60 天无提交活动时 GitHub 可能自动停用 schedule，需要偶尔手动触发或保持仓库活跃。

> Cookie 会过期（通常约 30 天，取决于 Discuz 自动登录设置）；若 Actions 失败提示“Cookie 已失效”，重新在浏览器登录并更新 Secret `FOURKSJ_COOKIE` 即可。

CI 工作流 `.github/workflows/ci.yml` 在 push/PR 时用 Python 3.11 / 3.12 / 3.14 运行编译检查与 **70 项测试**。

---

## 青龙面板部署

1. 克隆/复制本仓库到 `/ql/data/scripts/4KSJ_AutoSignin`（需包含 `4ksj.py` 与 `fourksj/`）。
2. 无需安装任何 pip 包；如果青龙 Python < 3.11 且需读取 TOML，可装 `tomli` 或只用环境变量。
3. 在青龙「环境变量」设置 `FOURKSJ_COOKIE`（4ksj.org 推荐）或 `FOURKSJ_USERNAME`/`FOURKSJ_PASSWORD`。
4. 新建定时任务，例如每天跑一次并随机延迟 0–6 小时：

```bash
cd /ql/data/scripts/4KSJ_AutoSignin && python3 4ksj.py run --random-delay 21600 --json --log-file /ql/data/logs/4ksj.log
```

5. 先在青龙终端执行 `python3 4ksj.py doctor` 与 `python3 4ksj.py run --dry-run` 验证。

---

## Docker

```bash
docker build -t 4ksj-autologin:2.1 .
docker run --rm \
  -e FOURKSJ_COOKIE='fRU4_2132_saltkey=...; fRU4_2132_auth=...' \
  -e FOURKSJ_SERVERCHAN_KEY='SCT...' \
  4ksj-autologin:2.1 run --json
```

挂载配置与随机延迟示例：

```bash
docker run --rm -v "$PWD/config.toml:/app/config.toml:ro" \
  -e FOURKSJ_COOKIE 4ksj-autologin:2.1 run --random-delay 14400
```

镜像内 `TZ=Asia/Shanghai`，入口 `python3 4ksj.py`，默认 `run`。

---

## 工作流程与适配其它 Discuz 站点

**Cookie 会话模式（4ksj.org 默认推荐）**

1. 把 `FOURKSJ_COOKIE` 加载进独立 CookieJar（日志和 JSON 都不输出 Cookie）。
2. `GET /` → 检查非停放页，并从页面提取有效 `discuz_uid`。
3. 提取成功 = 会话有效，报告 `status: "logged_in"`；提取不到 = 明确报 Cookie 已失效。
4. 不调用退出登录，避免销毁会话。

**账号密码模式 / 签到模式**

1. `GET [login_path]` → 提取 `formhash`（隐藏域）和 `loginhash`；若登录页带 `seccode` 验证码，提交后如被拦截则报 `CaptchaRequired`，不绕过。
2. `POST [login_path]&loginsubmit=yes&loginhash=...&inajax=1`（含 `cookietime=2592000`）→ 校验成功标记。
3. `GET /` → 提取 `discuz_uid`；`login` 模式到此结束。
4. `checkin` 模式：`GET [checkin_page_path]` 提取 `formhash` → `GET [checkin_path]` → 解析成功/已签/失败。

适配其它 Discuz 站点时，在 `[site]` 调整 `base_url`、`mode`、`checkin_page_path`、`checkin_path` 即可；若登录页/签到页结构变化，先用 `doctor` 和 `-v` 日志定位。**本项目不支持绕过验证码、滑块、人机验证或付费墙。**

---

## 测试

```bash
python3 -m unittest discover -s tests -t . -v   # 70 项测试
python3 scripts/check.py                        # 语法编译检查
```

测试覆盖：解析器（登录 token / formhash / UID / K币 / 验证码 / 停放页）、配置（TOML/环境变量/占位符/多账号/Cookie 模式/脱敏）、通知、编排（登录模式/签到模式/失败隔离/不退出 Cookie 会话/推送汇总）、本地 Mock Discuz 端到端（密码登录、签到、Cookie 会话、验证码拦截、doctor 验证码检测）与 CLI（JSON、随机延迟、模式覆盖、退出码）。

## 历史版本

- v2.0.0：零依赖重写、Discuz 自动签到、多账号、通知、GitHub Actions、54 项测试。
- v2.1.0：默认目标迁移到 `www.4ksj.org`、`login` 仅登录模式、`FOURKSJ_COOKIE` 会话模式、`--random-delay` 每天不定时间、GitHub Actions 随机延迟、登录验证码 doctor 检测、70 项测试。详见 `CHANGELOG.md`。
