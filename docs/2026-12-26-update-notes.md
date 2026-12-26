# 2026-12-26 更新说明：自建 Bark 推送与 4KSJ / V2FREE 每日自动任务

- **文档生成时间**：2026-12-26 16:06（UTC+8）
- **对应版本**：v2.4.0
- **仓库**：`jjgfmomo/4KSJ_AutoSignin`（`main` 分支）
- **本次目标**：在**没有 Visa/Mastercard 银行卡**、使用 **iPhone** 的条件下，搭建一套属于自己的免费推送服务，并把 4KSJ 每日登录、V2FREE 每日签到接入推送。

> **机密信息说明**：本文档只记录配置项名称与验证结果，**不包含** Cookie、Bark 设备 key、GitHub Secret、邮箱、密码等任何敏感值。

---

## 一、最终结果

| 项目 | 状态 |
| :--- | :--- |
| 自建推送服务端 | 已部署：Cloudflare Workers `4ksj-bark` + D1 `4ksj-bark-db` |
| Worker 地址 | `https://4ksj-bark.jjgfmomo.workers.dev` |
| iPhone 端 | Bark App（App Store 正版，APNs 原生推送），设备已注册（`devices=1`） |
| 安全开关 | `ALLOW_NEW_DEVICE="false"`（已关闭新设备注册），`ALLOW_QUERY_NUMS="true"` |
| 4KSJ 每日登录 | GitHub Actions `signin.yml`，Cookie 会话模式，已配置并经手动运行验证成功 |
| V2FREE 每日签到 | GitHub Actions `v2free.yml`，邮箱密码登录，已配置并经手动运行验证成功 |
| 推送链路 | GitHub Actions → 自建 Worker → APNs → iPhone Bark，三条通知均已在手机收到 |
| 测试 | 103 项单元测试全部通过，`scripts/check.py` 通过，CI 成功 |

---

## 二、带时间的更新时间线（2026-12-26，UTC+8）

| 时间 | 类型 | 内容 |
| :--- | :--- | :--- |
| 13:51:14 | 提交 `933a690` | **v2.0.0**：重写为零依赖、模块化的 Discuz 自动签到工具，新增 `doctor`、多账号、通知、Docker、GitHub Actions、54 项测试 |
| 13:53:30 | 提交 `e50933f` | CI 测试矩阵改用可用的 Python 3.11 / 3.12 / 3.14 |
| 14:07:01 | 提交 `f218c0b` | **v2.1.0**：适配 `4ksj.org` 每日随机时间登录，新增 `login` 模式、Cookie 会话模式、`--random-delay`、失败原因提示、登录验证码检测（70 项测试） |
| 14:18:51 | 提交 `775781d` | **v2.2.0**：新增 V2free（SSPanel-Uim）每日不定时签到，支持邮箱密码 / 完整 Cookie、随机延迟工作流、共享 Cookie 工具（93 项测试） |
| 14:48:55 | 提交 `d715459` | CI：V2free 工作流增加凭据配置诊断步骤 |
| 15:07:44 | 提交 `621b378` | **v2.3.0**：新增自建 ntfy 推送通道与 `deploy/ntfy` 一键部署包（作为备选方案，最终未部署，代码保留在仓库） |
| 15:43:55 | 提交 `859d5a4` | **v2.4.0**：新增自建 Bark 推送（Cloudflare Workers + D1）、`deploy/bark-worker` 服务端、工作流注入与 5 项新测试（103 项测试） |
| 15:53:46 | 提交 `adf93b8` | 注册完自己的 iPhone 后，将 `ALLOW_NEW_DEVICE` 改为 `"false"` 并重新部署，关闭新设备注册 |
| 15:56:51 | 线上验证 | 手动触发「V2FREE 每日随机时间签到」成功：日志显示今日已签，`通知推送成功（bark）` |
| 16:02:40 | 线上验证 | 手动触发「4KSJ 每日随机时间登录」第 3 次运行成功：`[Cookie 会话] 登录成功：Cookie 登录有效（每日登录，不签到）`、`通知推送成功（bark）` |
| 16:04 | 手机验证 | iPhone Bark「历史消息」中确认收到三条通知：自建推送测试、V2FREE 今日已签、4K世界每日登录成功 |
| 16:06 | 文档更新 | 新增本文档，并补充 README / CHANGELOG 的部署与验证说明 |

> 14:07–15:07 的版本是本项目当天同一轮迭代的完整过程；最终用于本次需求的是 **v2.4.0（Bark 推送）+ 4KSJ Cookie 登录 + V2FREE 邮箱密码签到**。

---

## 三、所有更新内容

### 3.1 自建 Bark 推送服务端（`deploy/bark-worker/`）

新增原创 MIT 极简 Bark 兼容服务端，部署在 Cloudflare Workers + D1：

- **文件**：
  - `src/index.js`：Worker 主程序
  - `schema.sql`：D1 建表脚本（`devices(key, token, device_type, updated_at)`）
  - `wrangler.toml`：Worker 名 `4ksj-bark`、D1 绑定、环境变量
  - `README.md`、`.gitignore`
- **接口**：
  - `GET /healthz`、`GET /ping`、`GET /info`
  - `/register`（GET/POST，支持 `devicetoken` / `device_token`、`key` / `device_key`、`ios` / `watchos`）与 `/register/<key>`
  - `/push`（JSON / 表单 / 路径参数，支持 `device_keys` 批量）
  - `/<device_key>/<title>/<body>` 的 Bark 兼容路径
- **APNs 推送**：
  - 使用 WebCrypto 生成 ES256 JWT，HTTP/2 请求 `api.push.apple.com`
  - 使用 Bark 官方公开推送 AuthKey 与主题 `me.fin.bark`（watchOS 为 `me.fin.bark.watch`）
  - 支持 `title / subtitle / body / group / sound / id / level / url / icon / badge / delete` 等字段
  - 收到 410 或 `BadDeviceToken` 时自动清空失效设备 token
- **安全控制**：
  - `ALLOW_NEW_DEVICE` 控制是否允许新设备注册；注册完成后已在 `wrangler.toml` 中关闭为 `"false"`
  - `ALLOW_QUERY_NUMS` 控制 `/info` 是否返回设备数量，当前为 `"true"`
  - 设备 key 只保存在 D1 与 GitHub Secret，不写入仓库

### 3.2 项目代码与通知通道

- `fourksj/config.py`
  - `NotifyConfig` 新增 `bark_url`、`bark_key`、`bark_group`（默认 `"4KSJ"`）
  - `bark_url` 与 `bark_key` 必须成对配置，部分缺失抛出 `ConfigError`
  - `enabled_services()` 增加 `bark`
  - 环境变量：4ksj 使用 `FOURKSJ_BARK_URL` / `FOURKSJ_BARK_KEY` / `FOURKSJ_BARK_GROUP`；也支持 `[notify]` 配置
  - `public_dict()` 不泄露设备 key
- `fourksj/notifier.py`
  - 新增 `_send_bark`：JSON `POST {bark_url}/push`
  - 请求体包含 `device_key`、`title`、`body`、`group`
  - 标题按 UTF-8 截断到 300 字节、正文 2800 字节，超出追加 `…`，避免超过 APNs 4096 字节限制
  - 明确携带 `User-Agent: 4KSJ-AutoSignin/2.4`，规避 Cloudflare 对 Python-urllib 默认 UA 的 `error code: 1010` 拦截
  - 成功判定：HTTP 2xx 且响应 `code` 为 `200` 或未提供；失败只返回失败结果，不抛出异常影响主流程
- `fourksj/v2free.py`
  - Bark 配置优先读取 `V2FREE_BARK_*`，未设置时回退 `FOURKSJ_BARK_*`
- 测试文件
  - `tests/test_notifier.py`、`tests/test_v2free.py`、`tests/test_cli.py` 新增 Bark 相关测试，测试总数 98 → 103
- 版本与文档
  - `pyproject.toml`、`fourksj/__init__.py` 版本号升至 `2.4.0`
  - `README.md`、`CHANGELOG.md`、`.env.example`、`config.example.toml` 增补 Bark 部署、iPhone 注册、GitHub Actions 配置与安全说明

### 3.3 GitHub Actions 工作流

- `.github/workflows/signin.yml`（4KSJ 每日随机时间登录）
  - 注入 `FOURKSJ_BARK_URL`、`FOURKSJ_BARK_KEY`、`FOURKSJ_BARK_GROUP`
  - 每天 `17 0 * * *` UTC（北京约 08:17）触发后，随机等待 0–4 小时再执行（约北京时间 08:17–12:17）
  - 支持手动触发，默认延迟 0 秒
- `.github/workflows/v2free.yml`（V2FREE 每日随机时间签到）
  - 注入 `V2FREE_BARK_*` 与 `FOURKSJ_BARK_*` 回退链路，并额外打印 Bark 是否已配置（不打印具体值）
  - 每天 `47 0 * * *` UTC（北京约 08:47）触发后，随机等待 0–4 小时再执行（约北京时间 08:47–12:47）
- 凭据诊断
  - V2free 工作流增加凭据检查步骤，明确提示缺失的 Secret 名称（不泄露值）

### 3.4 当前 GitHub 配置清单

| 类型 | 名称 | 说明 / 值 |
| :--- | :--- | :--- |
| Variable | `FOURKSJ_BARK_URL` | `https://4ksj-bark.jjgfmomo.workers.dev` |
| Secret | `FOURKSJ_BARK_KEY` | iPhone Bark App 中生成的设备 key（不写入仓库） |
| Secret | `FOURKSJ_COOKIE` | 浏览器登录 4ksj.org 后的 Cookie（已过滤为 15 个 `fRU4_2132_*` 项，不含 `cf_clearance`；不写入仓库） |
| Secret | `V2FREE_EMAIL` | V2free 登录邮箱（已配置） |
| Secret | `V2FREE_PASSWORD` | V2free 登录密码（已配置） |
| Variable（可选） | `FOURKSJ_BARK_GROUP` | 未单独设置时默认 `4KSJ` |

### 3.5 未采用的备选方案

- **Oracle Cloud Always Free / Google Cloud Always Free**：注册需要 Visa/Mastercard 银行卡或结算账号，不符合“无卡”条件，未采用。
- **Serv00 免费主机**：不绑卡，但需人工审核、无 root、不能跑 Docker，稳定性与权限不如 VPS，未采用。
- **ntfy 自建服务**：已实现 `deploy/ntfy` 一键部署包和通知通道（v2.3.0），但需要传统 VPS / Docker；本次改用 Cloudflare Workers + Bark，ntfy 代码作为备选保留。
- **Cloudflare Workers 定位说明**：属于 Serverless 平台，不是传统 VPS，不能直接跑 Docker；但对每天 1–2 条签到推送足够，且免费、免绑卡、自带 HTTPS。

---

## 四、验证记录

1. **单元测试**：`python3 -m unittest discover -s tests -t .`，共 103 项全部通过。
2. **静态检查**：`python3 scripts/check.py` 通过。
3. **CI**：`adf93b8` 提交后的 CI 工作流全部成功。
4. **V2FREE 实测**：2026-12-26 15:56:51，手动触发工作流成功，日志包含：
   - `[50***@qq.com] 今日已签：您似乎已经签到过了...`
   - `通知推送成功（bark）`
5. **4KSJ 实测**：2026-12-26 16:02:40，手动触发第 3 次运行成功，日志包含：
   - `2026-12-26 08:02:40 INFO fourksj.runner: [Cookie 会话] 登录成功：Cookie 登录有效（每日登录，不签到）`
   - `2026-12-26 08:02:41 INFO fourksj.runner: 通知推送成功（bark）`
6. **iPhone 实测**：2026-12-26 16:04 用户在 Bark App「历史消息」确认收到：
   - `4KSJ 自建推送测试`
   - `V2FREE 每日签到：今日已签`
   - `4K世界每日登录：登录成功`

---

## 五、后续维护说明

### 5.1 4KSJ Cookie 失效时

4ksj.org 登录页有图形验证码，工具不会绕过验证码；Cookie 过期后会报登录失败。处理方式：

1. 用 Chrome 登录 `https://www.4ksj.org/`，勾选“自动登录”；
2. 打开 `F12 → Network`，刷新页面，点击任意 `www.4ksj.org` 请求；
3. 在 `Request Headers` 中复制 `Cookie` 整串（保留 `fRU4_2132_*` 项即可，不需要 `cf_clearance`）；
4. 到 GitHub 仓库 `Settings → Secrets and variables → Actions`，更新 Secret `FOURKSJ_COOKIE`；
5. 手动运行一次「4KSJ 每日随机时间登录」确认成功。

> 不要把 Cookie 发到聊天窗口、写入仓库或提交到 Git。

### 5.2 换手机或重装 Bark

1. 把 `deploy/bark-worker/wrangler.toml` 中的 `ALLOW_NEW_DEVICE` 临时改为 `"true"`；
2. 执行 `cd deploy/bark-worker && npx wrangler@4 deploy`；
3. 在 iPhone Bark 添加服务器 `https://4ksj-bark.jjgfmomo.workers.dev` 并完成注册；
4. 将新的设备 key 更新到 GitHub Secret `FOURKSJ_BARK_KEY`；
5. 把 `ALLOW_NEW_DEVICE` 改回 `"false"` 并再次部署；
6. 手动运行一次工作流，确认收到 Bark 通知。

### 5.3 日常查看位置

- **手机**：Bark App →「历史消息」
- **GitHub**：仓库 `Actions` 页面 →「4KSJ 每日随机时间登录」/「V2FREE 每日随机时间签到」
- **Worker 状态**：`https://4ksj-bark.jjgfmomo.workers.dev/healthz`、`/info`
- **推送测试**：可用 `curl -X POST ".../push"` 配合 `device_key` 测试，但不要将真实设备 key 写入脚本或提交到仓库

---

## 六、相关文档

- 项目总说明：[README.md](../README.md)
- 详细版本变更：[CHANGELOG.md](../CHANGELOG.md)
- 自建 Bark Worker 部署说明：[deploy/bark-worker/README.md](../deploy/bark-worker/README.md)
- 自建 ntfy 备选方案：[deploy/ntfy/](../deploy/ntfy/)