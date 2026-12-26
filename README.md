# 4KSJ AutoSignin v2.0

一个**零第三方依赖**的 Discuz 论坛每日自动签到工具：支持多账号、TOML/环境变量配置、Server酱 / PushPlus / Webhook 通知、Docker、GitHub Actions 与青龙面板。

> **重要现状说明（2026-12）**
>
> - 原项目默认域名 `https://www.4ksj.com` 目前已经是**域名停放页**（parklogic），原有 Discuz 论坛已不可用。
> - 4K世界公告的新域名 `https://4kzn.com` 目前是 **WordPress + OneNav** 站点，未发现每日签到/积分入口，因此本工具默认的 Discuz 签到流程不适用于新站。
> - 本项目已重写为通用的 **Discuz 自动签到框架**（默认仍保留原 4ksj 的登录与 `/qiandao.php?sign=` 签到接口），可通过配置适配仍在使用 Discuz + 签到插件的论坛。
> - 运行前请先用 `python3 4ksj.py doctor` 检查目标站点；本工具**不会绕过验证码或人机验证**。

---

## 相比原版的完善点

| 方面 | v1 原版 | v2.0 |
| :--- | :--- | :--- |
| 依赖 | 需要 `httpx[http2]`，部分环境安装困难 | **纯 Python 标准库**（`urllib`、`tomllib`），零运行时依赖 |
| 账号安全 | 账号密码硬编码在脚本里，容易误提交 | 环境变量 / TOML + `${ENV}` 占位符；日志脱敏、报告不含密码、不打印签到 token |
| 结构 | 单文件 180 行，全局变量互相依赖 | 模块化包 `fourksj/`（解析、客户端、配置、通知、编排、CLI 分层） |
| 多账号 | 不支持 | `[[accounts]]` 或 `FOURKSJ_USERNAME_2...` 多账号顺序执行、失败隔离 |
| 稳定性 | 无超时/重试，异常直接退出；中文用户名易编码出错 | 超时、指数退避重试、5xx/429 重试、显式 UTF-8 表单编码、GBK/GB18030 页面解码 |
| 站点变化 | 无提示 | `doctor` 体检命令：识别域名停放、非 Discuz 站点（如 WordPress）、验证码页；`SiteChangedError` 给出明确失败原因 |
| 反自动化边界 | 未处理验证码 | 检测到 `seccode/验证码/geetest` 直接失败并提示，不尝试绕过 |
| 通知 | Server酱、PushPlus，失败会抛异常 | Server酱、PushPlus、通用 Webhook；单个通知失败不影响签到结果，全部只记录不崩溃 |
| 可观测性 | `print` | 结构化日志（stderr / 可选 `--log-file`）、`--json` 输出、退出码约定、汇总统计 |
| 可演练 | 无 | `--dry-run` 只校验配置不登录不签到；`--skip-notify` 跳过推送 |
| 自动化 | 上游附带的 PyPI 发布 workflow（不适用） | GitHub Actions 定时签到 + CI 测试；Dockerfile；青龙面板部署说明 |
| 测试 | 无 | 54 项标准库 `unittest`：解析器、配置、通知、编排、本地 Mock Discuz 端到端、CLI |

---

## 快速开始

要求：**Python 3.9+**（只用环境变量时 3.9+ 即可；读取 `config.toml` 需要 Python 3.11+ 或安装 `tomli`）。

```bash
git clone git@github.com:jjgfmomo/4KSJ_AutoSignin.git
cd 4KSJ_AutoSignin

# 1) 只通过环境变量提供账号（推荐用于临时运行/容器/CI）
export FOURKSJ_USERNAME="你的账号"
export FOURKSJ_PASSWORD="你的密码"

# 2) 先体检目标站点（确认仍是 Discuz 且有登录表单）
python3 4ksj.py doctor

# 3) 演练（只校验配置，不登录、不签到、不推送）
python3 4ksj.py run --dry-run

# 4) 正式执行
python3 4ksj.py run
```

或使用配置文件：

```bash
python3 4ksj.py init-config          # 生成 config.toml（权限 600）
# 编辑 config.toml；可把 username/password 直接写成 ${FOURKSJ_USERNAME} 等占位符
export FOURKSJ_USERNAME="你的账号"
export FOURKSJ_PASSWORD="你的密码"
python3 4ksj.py run --config config.toml
```

> **注意**：原 `www.4ksj.com` 已停放、新站 `4kzn.com` 无签到入口，因此在未把 `base_url` 指向可用 Discuz 站点前，`run` 会失败并说明原因，这是预期行为。

---

## 命令说明

```text
python3 4ksj.py [run] [--config PATH] [--dry-run] [--json] [--skip-notify] [-v] [--log-file PATH]
python3 4ksj.py doctor [--config PATH] [--url URL] [-v]
python3 4ksj.py init-config [--output config.toml] [--force]
python3 4ksj.py --version
```

- 不写子命令时默认是 `run`；也支持 `python3 -m fourksj run ...`。
- `--json` 时 stdout 只输出 JSON，日志走 stderr，便于青龙/脚本解析。
- `--dry-run` 只校验配置并返回计划执行的账号，不发任何网络请求。
- `doctor` 会输出：是否可访问、HTTP 状态、最终地址、是否域名停放、是否找到 Discuz 登录表单。

**退出码**

| 退出码 | 含义 |
| :--- | :--- |
| `0` | 所有账号签到成功或今日已签（或 dry-run 完成） |
| `1` | 至少一个账号签到失败 |
| `2` | 配置错误（缺少账号、字段非法、配置文件不存在等） |
| `3` | `doctor` 判断站点不可用/已停放/非 Discuz |

`--json` 输出示例：

```json
{
  "version": "2.0.0",
  "site": "https://www.4ksj.com",
  "dry_run": false,
  "started_at": "2026-12-26T13:45:00+08:00",
  "finished_at": "2026-12-26T13:45:04+08:00",
  "totals": {"success": 1, "already": 0, "failed": 0, "skipped": 0, "delta": 12},
  "accounts": [
    {
      "account": "主账号",
      "username_masked": "ri***r",
      "status": "success",
      "message": "签到成功，本次获得 12 个K币",
      "coins_before": 100,
      "coins_after": 112,
      "delta": 12
    }
  ],
  "notifications": [{"service": "serverchan", "ok": true, "detail": "ok"}]
}
```

---

## 配置项

配置文件 `config.toml`（可用 `--config` 或 `FOURKSJ_CONFIG` 指定）支持环境变量引用 `${VAR}`，引用不存在时会直接报错，避免空密码运行。

### `[site]`

| 字段 | 默认值 | 环境变量 | 说明 |
| :--- | :--- | :--- | :--- |
| `base_url` | `https://www.4ksj.com` | `FOURKSJ_BASE_URL` | 目标论坛地址；按需改为仍可用的 Discuz 站点 |
| `timeout` | `15` | `FOURKSJ_TIMEOUT` | 单次 HTTP 请求超时（秒） |
| `retries` | `2` | `FOURKSJ_RETRIES` | 失败后的额外重试次数（总尝试 = retries + 1）；仅对网络错误、408/425/429/5xx 重试 |
| `backoff` | `1.5` | `FOURKSJ_BACKOFF` | 退避基数（秒），第 n 次重试等待 `backoff * 2^(n-1)` |
| `proxy` | 空 | `FOURKSJ_PROXY` | 显式 HTTP/HTTPS 代理，如 `http://127.0.0.1:7890`；留空为直连（不读取系统代理） |
| `verify_tls` | `true` | `FOURKSJ_VERIFY_TLS` | 是否校验证书；仅在明确了解风险时才设为 `false` |
| `account_delay` | `1.0` | `FOURKSJ_ACCOUNT_DELAY` | 多账号之间的等待秒数 |
| `login_path` | `/member.php?mod=logging&action=login` | — | 登录页路径 |
| `checkin_page_path` | `/qiandao/` | `FOURKSJ_CHECKIN_PAGE_PATH` | 签到页（用于提取 formhash） |
| `checkin_path` | `/qiandao.php?sign={formhash}` | `FOURKSJ_CHECKIN_PATH` | 签到接口模板，必须包含 `{formhash}` |
| `logout_path` | `/member.php?mod=logging&action=logout&formhash={formhash}` | — | 退出登录路径 |
| `user_agent` | Chrome 122 UA | — | 自定义 User-Agent |

### `[notify]`

| 字段 | 环境变量 | 说明 |
| :--- | :--- | :--- |
| `serverchan_key` | `FOURKSJ_SERVERCHAN_KEY` | Server酱 SendKey；以 `SCT` 开头走 `sctapi.ftqq.com`，否则走旧版 `sc.ftqq.com` |
| `pushplus_token` | `FOURKSJ_PUSHPLUS_TOKEN` | PushPlus token，POST `https://www.pushplus.plus/send` |
| `webhook_url` | `FOURKSJ_WEBHOOK_URL` | 通用 Webhook，POST JSON：`{"title": "...", "content": "..."}` |

三个通知渠道可任意组合；全部留空则不发通知。

### `[[accounts]]` 与多账号

```toml
[[accounts]]
name = "主账号"
username = "${FOURKSJ_USERNAME}"
password = "${FOURKSJ_PASSWORD}"
enabled = true

[[accounts]]
name = "备用账号"
username = "${FOURKSJ_USERNAME_2}"
password = "${FOURKSJ_PASSWORD_2}"
enabled = true
```

也可以完全不写配置文件，仅用环境变量：

```bash
export FOURKSJ_USERNAME=u1 FOURKSJ_PASSWORD=p1
export FOURKSJ_USERNAME_2=u2 FOURKSJ_PASSWORD_2=p2   # 追加第二账号（_2 到 _9）
export FOURKSJ_ACCOUNT_NAME_2="备用账号"
```

合并规则：环境变量覆盖配置文件中同名项；`FOURKSJ_USERNAME` / `FOURKSJ_PASSWORD` 会覆盖配置文件中第一个启用账号；`_2`...`_9` 会按用户名去重追加。

---

## GitHub Actions 定时签到

仓库已包含 `.github/workflows/signin.yml`：每天 01:23 UTC（北京时间 09:23）运行，也支持在 Actions 页面手动触发（可选 dry-run）。

1. 打开仓库 **Settings → Secrets and variables → Actions**
2. 在 **Secrets** 新建：
   - `FOURKSJ_USERNAME`、`FOURKSJ_PASSWORD`（必填）
   - 可选：`FOURKSJ_SERVERCHAN_KEY`、`FOURKSJ_PUSHPLUS_TOKEN`、`FOURKSJ_WEBHOOK_URL`
   - 可选第二账号：`FOURKSJ_USERNAME_2`、`FOURKSJ_PASSWORD_2`
3. 在 **Variables** 可选新建 `FOURKSJ_BASE_URL`（目标站点地址）
4. 打开 **Actions → 4KSJ 每日自动签到 → Run workflow** 先 dry-run 或手动跑一次
5. **Fork 仓库默认会禁用定时工作流**：请在 Actions 页面点 **Enable workflow**；Fork 仓库连续 60 天无提交活动时 GitHub 可能自动停用 schedule，需要偶尔手动触发或保持仓库活跃

> 由于 `www.4ksj.com` 已停放且新站 `4kzn.com` 无签到入口，**在找到可用的 Discuz 站点并把 `FOURKSJ_BASE_URL` 指向它之前，Action 会按预期报失败**。

CI 工作流 `.github/workflows/ci.yml` 会在 push/PR 时用 Python 3.11 / 3.12 / 3.14 运行编译检查与 54 项测试。

---

## 青龙面板部署

1. 在青龙面板「脚本管理」中新建脚本目录或克隆本仓库到 `/ql/data/scripts/4KSJ_AutoSignin`（也可直接把 `4ksj.py` 与 `fourksj/` 整个目录复制进去）。
2. 安装依赖：**无需安装任何 pip 包**（零第三方依赖）；如果青龙内置 Python 低于 3.11 且需要使用 `config.toml`，可把 `tomli` 加入依赖（`pip install tomli`），或只用环境变量。
3. 新建定时任务，命令示例：

```bash
cd /ql/data/scripts/4KSJ_AutoSignin && python3 4ksj.py run --json --log-file /ql/data/logs/4ksj.log
```

4. 在青龙「环境变量」中设置 `FOURKSJ_USERNAME`、`FOURKSJ_PASSWORD`（多账号用 `_2`、`_3`...），通知变量可选。
5. 先在青龙终端手动运行 `python3 4ksj.py doctor` 与 `python3 4ksj.py run --dry-run` 验证；原 `4ksj.py` 中硬编码的账号密码写法已废弃。

---

## Docker

```bash
docker build -t 4ksj-autosignin:2.0 .
docker run --rm \
  -e FOURKSJ_USERNAME="你的账号" \
  -e FOURKSJ_PASSWORD="你的密码" \
  -e FOURKSJ_SERVERCHAN_KEY="SCT..." \
  4ksj-autosignin:2.0 run --json
```

如需挂载配置文件：

```bash
docker run --rm -v "$PWD/config.toml:/app/config.toml:ro" \
  -e FOURKSJ_USERNAME -e FOURKSJ_PASSWORD 4ksj-autosignin:2.0 doctor
```

镜像内已设置 `TZ=Asia/Shanghai`，入口为 `python3 4ksj.py`，默认 `run`。

---

## 适配其它 Discuz 站点

本工具默认的登录/签到流程如下（与原 4K世界 2023-12 的流程一致）：

1. `GET [login_path]` → 提取 `formhash`（隐藏域）和 `loginhash`
2. `POST [login_path]&loginsubmit=yes&loginhash=...&inajax=1`（UTF-8 表单）→ 校验 `succeedmessage` 等成功标记
3. `GET /` → 提取 `discuz_uid` → 个人空间 `/space-uid-{uid}.html`
4. `GET [checkin_page_path]` → 从隐藏域或退出链接提取 `formhash`
5. `GET [checkin_path]`（`{formhash}` 占位）→ 响应包含 `<root><![CDATA[]]></root>` 或“签到成功”视为成功，“今日已签/已经签到”视为已签

目标站点插件路径不同时，在 `[site]` 调整 `checkin_page_path`、`checkin_path` 与 `logout_path` 即可；若登录页/签到页结构变化较大，可用 `doctor` 与 `-v` 日志定位。**本项目不支持绕过验证码、滑块、人机验证或付费墙。**

---

## 测试

```bash
python3 -m unittest discover -s tests -t . -v   # 54 项测试
python3 scripts/check.py                        # 语法编译检查
```

测试覆盖：

- `tests/test_parsers.py`：登录 token / formhash / UID / K币提取、成功/失败/验证码/已签/停放页分类
- `tests/test_config.py`：环境变量、TOML、占位符、多账号、环境变量覆盖、安全脱敏、模板权限
- `tests/test_notifier.py`：Server酱新/旧接口、PushPlus、Webhook、失败不抛出
- `tests/test_runner.py`：多账号编排、增量计算、dry-run、失败隔离、logout 调用、推送汇总
- `tests/test_client_integration.py`：启动本地 Mock Discuz HTTP 服务，用真实 `urllib` Cookie/重试/编码跑通全流程
- `tests/test_cli.py`：CLI 退出码、JSON 输出、doctor、init-config、`--version`

---

## 目录结构

```text
4KSJ_AutoSignin/
├── 4ksj.py                      # 兼容入口（等价于 python -m fourksj）
├── fourksj/
│   ├── __init__.py              # 版本号
│   ├── __main__.py              # python -m fourksj
│   ├── cli.py                   # 参数解析、日志、退出码
│   ├── client.py                # urllib HTTP 客户端、重试、Cookie、登录/签到/体检
│   ├── config.py                # TOML + 环境变量配置、脱敏
│   ├── discuz.py                # 纯函数解析与响应分类
│   ├── exceptions.py            # 异常类型
│   ├── models.py                # 报告/结果数据结构
│   ├── notifier.py              # Server酱 / PushPlus / Webhook
│   └── runner.py                # 多账号签到编排与通知
├── tests/                       # 54 项 unittest（含本地 Mock Discuz 服务）
├── scripts/check.py             # 编译检查
├── .github/workflows/
│   ├── ci.yml                   # 推送/PR 自动测试
│   └── signin.yml               # 每日定时签到（Secrets/手动触发）
├── config.example.toml          # 配置模板
├── .env.example                 # 环境变量示例
├── Dockerfile
├── pyproject.toml
├── LICENSE
├── CHANGELOG.md
└── README.md
```

---

## 安全说明

- **不要把账号密码、通知 Key 提交到 Git**。优先使用环境变量或平台 Secrets；`config.toml`、`.env` 已加入 `.gitignore`。
- 日志与 JSON 报告中的用户名做了脱敏（如 `al***@example.com`、`ri***r`），不包含密码；URL 日志中的 `sign`、`formhash`、`token` 会被替换为 `***`。
- 本项目为全新的 v2.0 实现；如果你曾在使用旧版脚本时把真实账号密码写进文件并提交过，请**立即修改该账号密码**并在仓库历史中清除旧提交。
- 请遵守目标站点的用户协议与合理使用频率，默认账号间延迟 1 秒，避免高频请求。

---

## 常见问题

| 现象 | 原因与处理 |
| :--- | :--- |
| `站点返回域名停放/跳转页` | 目标域名已到期/更换（如 `www.4ksj.com`）。用 `doctor` 确认，把 `base_url` 改成仍可用的 Discuz 站点 |
| `未找到 Discuz 的 formhash/loginhash` | 站点已换程序（如 `4kzn.com` 是 WordPress/OneNav）或登录路径变化；本工具不适用 |
| `站点要求人机验证` | 登录/签到触发验证码；本工具不会绕过，请在浏览器手动完成或停用该站点自动签到 |
| `HTTP 404` | `checkin_page_path`/`checkin_path` 与目标站点插件不一致，按站点实际路径修改 `[site]` |
| 证书校验失败 | 目标站点证书链异常或本机 CA 不完整；确认站点可信后再评估 `verify_tls = false`（不推荐默认关闭） |
| 通知失败 | 签到结果不受影响，查看汇总里的通知明细；检查 Key/Token 与网络 |
| GitHub Actions 没有定时跑 | Fork 默认禁用工作流，需在 Actions 页面 Enable；Fork 长期无活动 schedule 可能被停用，手动 Run workflow 可恢复 |
| 中文用户名登录失败 | v2.0 已按 UTF-8 `application/x-www-form-urlencoded` 提交；若站点使用 GBK 可反馈适配 |

---

## 致谢与许可

- 思路来源与原版：[hotinewang/4KSJ_AutoSignin](https://github.com/hotinewang/4KSJ_AutoSignin)（原版针对 4K世界旧 Discuz 站点，已失效）。
- v2.0 为完全重写实现，采用 [MIT License](LICENSE)。