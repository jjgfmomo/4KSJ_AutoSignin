# 4KSJ AutoLogin / AutoSignin v2.4

一个**零第三方依赖**的自动登录 / 每日签到工具集合：

- **4ksj.org**（4K世界，Discuz! X3.5）：每天在**不固定的时间**执行一次登录/会话校验；保留多账号、Discuz 签到插件适配。
- **V2free**（`https://v2free.org`，SSPanel-Uim）：每天在**不固定的时间**通过邮箱密码自动登录（或浏览器 Cookie 会话）并签到。
- 共用能力：Server酱 / PushPlus / Webhook / **自建 ntfy** / **自建 Bark（Cloudflare Workers，iPhone 原生推送、免绑卡）**、Docker、GitHub Actions 随机延迟调度与青龙面板部署。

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

## V2free 每日不定时签到（SSPanel-Uim）

V2free 使用 SSPanel-Uim 面板：登录态 Cookie 为 `uid`、`email`、`key`、`ip`、`expire_in`，签到接口为 `POST https://v2free.org/user/checkin`（返回 JSON，例如 `{"ret":1,"msg":"获得了 xxxMB 流量"}`）。支持两种认证方式：

| 方式 | 环境变量 | 适用场景 | 注意 |
| :--- | :--- | :--- | :--- |
| 邮箱密码（推荐） | `V2FREE_EMAIL` + `V2FREE_PASSWORD` | GitHub Actions 每天从新 IP 运行 | 每次用 runner 的 IP 重新登录获取 Cookie；账号开启两步验证时会被拒绝，请改用 Cookie 模式；可能遇 Cloudflare 人机验证 |
| 浏览器 Cookie | `V2FREE_COOKIE` | 本机 / 固定出口 IP / 青龙面板 | 必须是**完整** Cookie（含 `uid`、`email`、`key`、`ip`、`expire_in`，必要时带 `cf_clearance`）；缺少 `uid/email/key` 会明确提示；Cookie 可能绑定 IP/UA 且会过期 |

> **2026-12-26 实测说明**：只提供 `ip`、`expire_in` 等非登录 Cookie 时，`GET /user` 与 `POST /user/checkin` 都会 302 跳转 `/auth/login`，即未登录。另外，Chrome 未勾选“记住我”时登录 Cookie 约 1 小时过期；在 GitHub Actions 上建议使用邮箱密码模式（每次新登录）。

```bash
# 1) 配置凭据（任选一种；同时设置时 V2FREE_COOKIE 优先）
export V2FREE_EMAIL='你的v2free登录邮箱'
export V2FREE_PASSWORD='你的v2free登录密码'
# 或：export V2FREE_COOKIE='uid=...; email=...; key=...; ip=...; expire_in=...'

# 2) 演练：只校验配置，不联网、不等待
python3 v2free.py --dry-run

# 3) 立即登录并签到
python3 v2free.py

# 4) 随机等待 0~14400 秒后签到，输出 JSON（日志走 stderr）
python3 v2free.py --random-delay 14400 --json

# 5) 可选参数
python3 v2free.py --skip-notify --log-file v2free.log
```

**命令说明**（`python3 v2free.py` 等价于 `python3 -m fourksj.v2free` / `python3 v2free.py run`）：

```text
python3 v2free.py [--dry-run] [--json] [--skip-notify] [--random-delay MAX_SECONDS] [-v] [--log-file PATH]
python3 v2free.py --version
```

- **退出码**：`0` 签到成功 / 今日已签 / dry-run 跳过；`1` 登录失败、签到失败、人机验证拦截或网络错误；`2` 配置错误。
- **请求流程**：Cookie 模式直接 `GET /user` 校验登录态（200 视为有效，302 到 `/auth/login` 报失效/不完整）；密码模式先 `GET /auth/login`，再 `POST /auth/login`（同时提交 `passwd` 与 `password` 兼容不同版本），成功后再 `GET /user` 验证，最后 `POST /user/checkin`（携带 `X-Requested-With: XMLHttpRequest`、`Origin`、`Referer` 与 Chrome UA）。
- **响应分类**：`ret=1` → `success`；`暂时还不能签到` / `今日已签到` → `already`；登录或签到要求验证码 → `CaptchaRequired`；Cloudflare 挑战页 → `CaptchaRequired`；两步验证（`HX-Redirect: /auth/mfa` 或返回“请完成二步认证”）→ 明确报错并提示改用 Cookie 模式。**不绕过任何验证码、两步验证或 Cloudflare 验证。**
- **通知**：复用现有 `Notifier`，支持 Server酱、PushPlus、通用 Webhook、**自建 ntfy** 与**自建 Bark**；优先读取 `V2FREE_*`，未设置时回退到 `FOURKSJ_*`。标题：成功为 `V2FREE 每日签到：<接口 msg>`，已签为 `V2FREE 每日签到：今日已签`，失败为 `V2FREE 每日签到：失败`。日志、JSON 与通知均不输出密码或 Cookie。
- **JSON 输出**：包含 `service: "v2free"`、`version`、`site`、`auth_mode`、`dry_run`、`started_at`、`finished_at`、`status`、`message`、`account`、`notifications[]`。

V2free 环境变量一览：

| 环境变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `V2FREE_EMAIL` / `V2FREE_PASSWORD` | 空 | 邮箱密码登录（两项必须同时设置） |
| `V2FREE_CODE` | 空 | 可选：两步验证码（一般无需填写） |
| `V2FREE_COOKIE` | 空 | 浏览器完整 Cookie；设置后优先于账号密码 |
| `V2FREE_BASE_URL` | `https://v2free.org` | 站点地址 |
| `V2FREE_TIMEOUT` | `20` | 单次请求超时（秒） |
| `V2FREE_RETRIES` | `2` | 网络错误 / 408 / 425 / 429 / 5xx 重试次数（0~10） |
| `V2FREE_BACKOFF` | `1.5` | 重试退避基数（秒） |
| `V2FREE_PROXY` | 空 | HTTP/HTTPS 代理 |
| `V2FREE_VERIFY_TLS` | `true` | 是否校验证书 |
| `V2FREE_USER_AGENT` | Chrome 159 UA | 需与浏览器 Cookie/登录环境的 UA 一致，避免绑定失效 |
| `V2FREE_SERVERCHAN_KEY` / `V2FREE_PUSHPLUS_TOKEN` / `V2FREE_WEBHOOK_URL` | 回退 `FOURKSJ_*` | 通知通道 |
| `V2FREE_NTFY_URL` / `V2FREE_NTFY_TOPIC` | 回退 `FOURKSJ_NTFY_*` | 自建 ntfy 服务根地址与主题（需同时设置） |
| `V2FREE_NTFY_TOKEN` | 回退 `FOURKSJ_NTFY_TOKEN` | 自建 ntfy 机器人 Token（`tk_...`，仅写入权限） |
| `V2FREE_BARK_URL` / `V2FREE_BARK_KEY` | 回退 `FOURKSJ_BARK_*` | 自建 Bark Worker 地址与设备 key（需同时设置） |
| `V2FREE_BARK_GROUP` | 回退 `FOURKSJ_BARK_GROUP`，默认 `4KSJ` | Bark 通知分组名 |

---

## 自建 Bark 推送（Cloudflare Workers，iPhone 推荐、免绑卡）

如果你用 iPhone 且**没有 Visa/Mastercard 银行卡**，最省事的方案是 **Cloudflare Workers + Bark**：

- **Cloudflare Workers** 免费、注册不需要银行卡，自带 HTTPS，相当于你自己的 Serverless 服务端（不是传统 VPS，不能跑 Docker/ntfy，但每天 1~2 条签到推送绰绰有余）；
- **Bark** 是 iOS 原生 APNs 推送 App（App Store 免费），比 ntfy iOS 版更即时、更省电，不需要经过 ntfy.sh 中转；
- 设备 key 存在你自己的 Cloudflare D1 数据库里，消息正文不落库；项目已内置 `deploy/bark-worker`（原创极简 MIT 实现）和 Bark 通知通道。

**本项目当前已部署的 Worker**：`https://4ksj-bark.jjgfmomo.workers.dev`（D1 数据库 `4ksj-bark-db`）。

**部署步骤**（详细说明见 `deploy/bark-worker/README.md`）：

```bash
# 1) 登录 Cloudflare（浏览器点“授权”；不需要绑卡）
npx wrangler@4 login

# 2) 创建 D1 数据库并建表（换自己的子域/账号时执行）
npx wrangler@4 d1 create 4ksj-bark-db
npx wrangler@4 d1 execute 4ksj-bark-db --remote --file=deploy/bark-worker/schema.sql

# 3) 部署 Worker（wrangler.toml 已绑定 database；当前线上已关闭新设备注册 ALLOW_NEW_DEVICE="false"）
#    首次部署或换手机时，请按 deploy/bark-worker/README.md 临时改为 "true" 完成注册后再改回 "false"
cd deploy/bark-worker && npx wrangler@4 deploy
```

**iPhone 端**：

1. App Store 安装 **Bark**；
2. 添加服务器，地址填 `https://4ksj-bark.jjgfmomo.workers.dev`（不要带 `/push`）；
3. 复制 Bark 中生成的 **设备 key**；
4. 打开 `https://4ksj-bark.jjgfmomo.workers.dev/info` 确认 `devices` 为 `1`。

> 如果 iPhone 无法访问 `workers.dev`（国内部分网络会拦截），让手机临时走代理完成注册，或在 Cloudflare 给 Worker 绑定自定义域名。注册完成后推送走苹果 APNs，手机不再直接访问 Worker。

**GitHub 配置**（4KSJ 与 V2free 共用一套；V2free 也可用 `V2FREE_BARK_*` 单独覆盖）：

| 类型 | 名称 | 值 |
| :--- | :--- | :--- |
| Variables | `FOURKSJ_BARK_URL` | `https://4ksj-bark.jjgfmomo.workers.dev` |
| Secrets | `FOURKSJ_BARK_KEY` | Bark App 中的设备 key |
| Variables（可选） | `FOURKSJ_BARK_GROUP` | `4KSJ` |

**手动测试推送**：

```bash
curl -X POST "https://4ksj-bark.jjgfmomo.workers.dev/push" \
  -H "Content-Type: application/json" \
  -d '{"device_key":"你的设备key","title":"测试推送","body":"自建 Bark 服务工作正常","group":"4KSJ"}'
```

注册完自己的设备后，把 `wrangler.toml` 的 `ALLOW_NEW_DEVICE` 改为 `"false"` 并重新 `npx wrangler@4 deploy`，即可关闭新设备注册，防止陌生人使用你的 Worker。设备 key 只放 GitHub Secrets，不写进代码或提交到仓库。

---

## 自建推送服务（ntfy，替代 Server酱，可选）

不想依赖 Server酱，可以在自己的免费服务器上部署开源 **ntfy** 推送服务：手机安装 ntfy App、电脑打开网页后台，全部数据都在你自己的服务器上。项目已内置 `deploy/ntfy` 一键部署包（Docker Compose + Caddy 自动申请 HTTPS 证书），并且通知器原生支持 ntfy。

**服务器怎么来（真实情况）**

| 方案 | 是否真免费 | 门槛 | 适合度 |
| :--- | :--- | :--- | :--- |
| **Oracle Cloud Always Free**（甲骨文云永久免费） | 永久免费：ARM 2 OCPU + 12 GB 内存或 2 台 AMD 微型实例、200 GB 存储、10 TB/月出网 | 注册需 Visa/Mastercard 银行卡验证（只验证不扣费，国内部分卡可能失败）；ARM 可能遇到“out of host capacity”；闲置实例可能被回收，重要数据要备份 | 最像“自己的服务器”，适合常驻 ntfy |
| **Google Cloud Always Free** | 每月 1 台 e2-micro（仅美国 3 个区域）+ 30 GB 标准盘 | 需要结算账号/信用卡；默认外部 IPv4 可能收费、免费出网仅 1 GB 且不含中国大陆方向，容易产生小账单 | 需仔细按免费规格配置 |
| **Serv00 免费主机** | 免费 3 GB 空间 / 512 MB 内存 / SSH / 免费子域名，不绑卡 | 人工审核数小时到 72 小时、名额有限；共享主机无 root、90 天需登录一次，禁止代理/VPN 等用途 | 可跑轻量服务，但稳定性和权限不如 VPS |
| **Cloudflare Workers + Bark** | 免费 Serverless，不绑卡、自带 HTTPS，D1 存储设备 key | 不是传统服务器，不能直接跑 Docker/ntfy | **无卡 iPhone 首选**：`deploy/bark-worker` 直接部署 Bark 服务端，原生 APNs 推送 |

> 提醒：没有“又完全免费、又不用任何验证、又永久稳定”的服务器。**“购买免费服务器”本质是注册云厂商的免费套餐**，涉及银行卡/手机号/实名验证的部分必须由你本人操作；本工具不会帮你绕过风控或伪造资料。

**部署步骤（以 Ubuntu 22.04/24.04 云服务器为例，Oracle/其它 VPS 通用）**

1. 在云厂商控制台创建一台 Ubuntu 实例，拿到公网 IP；安全组/防火墙放行入站 TCP **80** 和 **443**（SSH 22 保留）。脚本也会尝试放行系统自带防火墙。
2. 给服务器准备一个域名并解析到该公网 IP：
   - 免费二级域名：DuckDNS（`https://www.duckdns.org`，创建如 `mypush.duckdns.org`，IP 填服务器公网 IP）；
   - 或直接使用 `sslip.io`：如服务器 IP 是 `1.2.3.4`，域名就用 `1.2.3.4.sslip.io`（无需注册，但仅建议测试，长期用建议自己的域名）。
3. 把仓库放到服务器上（`git clone` 或 `scp`），执行：

```bash
cd 4KSJ_AutoSignin/deploy/ntfy
DOMAIN=mypush.duckdns.org bash setup.sh
```

脚本会自动：安装 Docker（如未安装）→ 启动 ntfy + Caddy（自动申请 Let's Encrypt 证书）→ 创建管理员 `admin` 与只写机器人 `4ksj` → 生成 `tk_...` Token → 打印登录密码、Token 和要填到 GitHub 的配置。敏感文件 `deploy/ntfy/.env`、`.github-token` 权限为 600 且已被 `.gitignore` 忽略。

4. 在 GitHub 仓库 **Settings → Secrets and variables → Actions** 配置（二选一或都配）：

   | 类型 | 名称 | 值 |
   | :--- | :--- | :--- |
   | Variables | `V2FREE_NTFY_URL` | `https://你的域名` |
   | Variables | `V2FREE_NTFY_TOPIC` | `4ksj-push` |
   | Secrets | `V2FREE_NTFY_TOKEN` | 脚本输出的 `tk_...` |
   | Variables | `FOURKSJ_NTFY_URL` / `FOURKSJ_NTFY_TOPIC` | 同上的地址和主题（用于 4ksj.org 登录通知与回退） |
   | Secrets | `FOURKSJ_NTFY_TOKEN` | 同上的 Token |

   URL 与主题必须成对配置；不配置 ntfy 时保持为空即可。旧的通知通道（Server酱/PushPlus/Webhook）可同时存在。

5. 手机安装 **ntfy** App（iOS App Store / Android Google Play / F-Droid），添加服务器 `https://你的域名`，用 `admin` 和脚本打印的密码登录，订阅主题 `4ksj-push`；网页后台直接打开 `https://你的域名` 登录即可看到历史消息。
   - iPhone 的 ntfy 官方 App 需要 `NTFY_UPSTREAM_BASE_URL=https://ntfy.sh`（Compose 默认已开启）做即时唤醒：只会把一条“有消息了”的唤醒请求经 ntfy.sh 转发，**消息标题和正文仍然从你的服务器读取**；如果没有开启，iOS 后台通知可能延迟数十分钟到数小时。Android / 桌面 / Web 完全不需要中转。
   - 如果不想让 iOS 唤醒经过 ntfy.sh，可删掉 `docker-compose.yml` 里的 `NTFY_UPSTREAM_BASE_URL` 后 `docker compose up -d`。

6. 手动测试推送：

```bash
curl -X POST "https://你的域名/4ksj-push" \
  -H "Authorization: Bearer tk_你的Token" \
  -H "Title: 测试推送" \
  -d "如果你在手机上收到这条消息，说明自建推送服务工作正常"
```

**安全说明**

- 服务默认 `deny-all`：匿名用户无法读写任何主题。
- `4ksj` 机器人只对主题 `4ksj-push` 有 **write-only** 权限（测试已验证不能读取历史消息），它的 Token 只放在 GitHub Secrets，不能登录后台。
- 不要提交 `deploy/ntfy/.env`、`.github-token` 或把 Token 发到聊天/日志；Token 泄露后在服务器执行 `docker compose exec ntfy ntfy token list 4ksj` 查看并 `ntfy token remove <hash>` 吊销，然后重新 `ntfy token add` 并更新 Secret。
- 更新服务：`cd deploy/ntfy && docker compose pull && docker compose up -d`；备份用户库：`docker compose exec -T ntfy cat /var/lib/ntfy/user.db > user.db.bak`。
- ntfy 容器默认以官方 `latest` 镜像运行；如需固定版本可把 `image:` 改成具体 tag。

---

## 命令说明

```text
python3 4ksj.py [run] [--config PATH] [--mode login|checkin] [--random-delay MAX_SECONDS]
                [--dry-run] [--json] [--skip-notify] [-v] [--log-file PATH]
python3 4ksj.py doctor [--config PATH] [--url URL] [-v]
python3 4ksj.py init-config [--output config.toml] [--force]
python3 4ksj.py --version

python3 v2free.py [--dry-run] [--json] [--skip-notify] [--random-delay MAX_SECONDS] [-v] [--log-file PATH]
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
  "version": "2.2.0",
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
| `ntfy_url` | `FOURKSJ_NTFY_URL` | 自建 ntfy 服务根地址（如 `https://push.example.com`），与 `ntfy_topic` 必须同时配置 |
| `ntfy_topic` | `FOURKSJ_NTFY_TOPIC` | ntfy 主题名（如 `4ksj-push`） |
| `ntfy_token` | `FOURKSJ_NTFY_TOKEN` | 可选：ntfy 发布 Token（`tk_...`，机器人只写权限） |
| `bark_url` | `FOURKSJ_BARK_URL` | 自建 Bark Worker 地址（如 `https://4ksj-bark.jjgfmomo.workers.dev`），与 `bark_key` 必须同时配置 |
| `bark_key` | `FOURKSJ_BARK_KEY` | Bark App 生成的设备 key（建议只放 Secrets） |
| `bark_group` | `FOURKSJ_BARK_GROUP` | Bark 通知分组名，默认 `4KSJ` |

通知里不会包含密码或 Cookie；登录模式单账号成功标题为“4K世界每日登录：登录成功”，失败为“4K世界每日登录：失败”。部署自建 Bark 的方法见“自建 Bark 推送”章节，自建 ntfy 的方法见下文“自建推送服务”章节。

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

CI 工作流 `.github/workflows/ci.yml` 在 push/PR 时用 Python 3.11 / 3.12 / 3.14 运行编译检查与 **98 项测试**（含 4ksj.org 与 v2free 两套 Mock 端到端测试、ntfy 通知请求与配置测试）。

---

## V2free GitHub Actions 每天不定时间签到

仓库 `.github/workflows/v2free.yml` 已配置：

- 每天 `00:47 UTC`（北京时间 `08:47`）触发，随后通过 `--random-delay 14400` 随机等待 **0–4 小时**再执行，因此每天实际签到时间不固定（约北京时间 **08:47–12:47**；GitHub 调度本身可能延迟几分钟）。job 超时 360 分钟。
- 支持 Actions 页面 **Run workflow** 手动触发：`dry_run=true` 只校验配置；`delay_max_seconds` 默认 `0` 立即执行。

**配置步骤**

1. 打开仓库 **Settings → Secrets and variables → Actions → Secrets**：
   - 推荐新建 `V2FREE_EMAIL` 与 `V2FREE_PASSWORD`（Actions runner 每次从新 IP 登录获取新 Cookie）。
   - 或新建 `V2FREE_COOKIE`（浏览器完整 Cookie；可能绑定本机 IP 且过期较快，不适合 GitHub 机房 IP 时不要用）。
   - 可选：`V2FREE_CODE`、`V2FREE_SERVERCHAN_KEY`、`V2FREE_PUSHPLUS_TOKEN`、`V2FREE_WEBHOOK_URL`（未设置时回退共用 `FOURKSJ_*` Secrets）。
2. **Variables** 可选：`V2FREE_BASE_URL`（默认 `https://v2free.org`）。
3. 打开 **Actions → V2FREE 每日随机时间签到 → Run workflow**：先 `dry_run=true` 验证配置，再 `delay_max_seconds=0` 立即运行一次验证真实签到。
4. 若提示 Cloudflare 人机验证拦截：这是 v2free 对 GitHub 机房 IP 的风控，本工具不会绕过；可在本机或青龙面板使用浏览器登录后的完整 Cookie（固定出口 IP）运行 `python3 v2free.py`。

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
6. V2free 签到同样可放青龙：设置 `V2FREE_EMAIL`/`V2FREE_PASSWORD`（或 `V2FREE_COOKIE`），定时任务示例：

```bash
cd /ql/data/scripts/4KSJ_AutoSignin && python3 v2free.py --random-delay 21600 --json --log-file /ql/data/logs/v2free.log
```

---

## Docker

```bash
docker build -t 4ksj-autologin:2.2 .
docker run --rm \
  -e FOURKSJ_COOKIE='fRU4_2132_saltkey=...; fRU4_2132_auth=...' \
  -e FOURKSJ_SERVERCHAN_KEY='SCT...' \
  4ksj-autologin:2.2 run --json
```

挂载配置与随机延迟示例：

```bash
docker run --rm -v "$PWD/config.toml:/app/config.toml:ro" \
  -e FOURKSJ_COOKIE 4ksj-autologin:2.2 run --random-delay 14400
```

镜像内 `TZ=Asia/Shanghai`，入口 `python3 4ksj.py`，默认 `run`；V2free 可用 `docker run ... 4ksj-autologin:2.2 python3 v2free.py --skip-notify`。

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

**V2free 签到流程（SSPanel-Uim）**

1. 密码模式：`GET /auth/login` 确认登录页可访问 → `POST /auth/login` 提交 `agree/email/passwd/password/code/remember_me` → 检查 JSON `ret`、两步验证 `HX-Redirect: /auth/mfa`、验证码提示或 Cloudflare 挑战。
2. Cookie 模式：把 `V2FREE_COOKIE` 加载进独立 CookieJar（共享 `fourksj.cookie_util`，兼容带 `Cookie:` 前缀的整串）。
3. `GET /user`：200 → 登录态有效；302 到 `/auth/login` → 报 Cookie 失效/不完整（并列出缺少的 `uid/email/key`）。
4. `POST /user/checkin`（空 body，带 `X-Requested-With`、`Origin`、`Referer`）→ 解析 JSON：成功 / 已签 / 失败，验证码或 Cloudflare 挑战单独报错。

---

## 测试

```bash
python3 -m unittest discover -s tests -t . -v   # 103 项测试
python3 scripts/check.py                        # 语法编译检查
```

测试覆盖：解析器（登录 token / formhash / UID / K币 / 验证码 / 停放页）、配置（TOML/环境变量/占位符/多账号/Cookie 模式/脱敏）、通知、编排（登录模式/签到模式/失败隔离/不退出 Cookie 会话/推送汇总）、本地 Mock Discuz 端到端（密码登录、签到、Cookie 会话、验证码拦截、doctor 验证码检测）与 CLI（JSON、随机延迟、模式覆盖、退出码）；V2free 另有 23 项测试（邮箱密码登录+签到、重复签到、Cookie 有效/不完整/失效、两步验证、登录/签到验证码、Cloudflare 挑战、会话失效重定向、runner 通知脱敏、dry-run、CLI 参数与退出码）。

## 历史版本

- v2.0.0：零依赖重写、Discuz 自动签到、多账号、通知、GitHub Actions、54 项测试。
- v2.1.0：默认目标迁移到 `www.4ksj.org`、`login` 仅登录模式、`FOURKSJ_COOKIE` 会话模式、`--random-delay` 每天不定时间、GitHub Actions 随机延迟、登录验证码 doctor 检测、70 项测试。详见 `CHANGELOG.md`。
- v2.2.0：新增 V2free（SSPanel-Uim）每日不定时签到（邮箱密码 / 完整 Cookie）、`v2free.yml` 随机延迟工作流、共享 Cookie 工具、23 项新测试（共 93 项）。详见 `CHANGELOG.md`。
- v2.3.0：新增自建 ntfy 推送通道（`FOURKSJ_NTFY_*` / `V2FREE_NTFY_*`）、`deploy/ntfy` 一键部署包（Docker Compose + Caddy 自动 HTTPS + 用户/Token 初始化脚本）、工作流支持 ntfy、98 项测试。详见 `CHANGELOG.md`。
- v2.4.0：新增自建 Bark 推送通道（`FOURKSJ_BARK_*` / `V2FREE_BARK_*`）、`deploy/bark-worker`（Cloudflare Workers + D1 的极简 Bark 兼容服务端，iPhone 原生 APNs、免绑卡）、Bark 长正文按 UTF-8 截断保护、工作流注入 Bark 配置、103 项测试。详见 `CHANGELOG.md`。
- 2026-12-26 部署与验证记录（含带时间线的完整更新说明）：详见 [`docs/2026-12-26-update-notes.md`](docs/2026-12-26-update-notes.md)。
