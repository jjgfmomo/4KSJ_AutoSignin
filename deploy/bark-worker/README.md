# 4KSJ Bark Worker（Cloudflare Workers + D1）

一个运行在 Cloudflare Workers 上的极简 **Bark 兼容服务端**，给 iPhone 提供自己的 APNs 推送服务：

- 免费、**不需要绑定 Visa/Mastercard 银行卡**，自带 HTTPS（`https://<worker>.<子域>.workers.dev`）；
- iPhone 安装开源 **Bark** App（App Store 免费），填写自己的 Worker 地址即可收到原生推送；
- 项目里的 `Notifier` 已原生支持 Bark：`POST /push` JSON `{device_key,title,body,group}`；
- 设备 key 保存在 Cloudflare D1（免费额度：5 GB 存储、每天 10 万次写入足够个人使用）。

> 说明：Cloudflare Workers 属于 Serverless，不是传统 VPS，不能跑 Docker/ntfy；但对“每天 1~2 条签到推送”完全够用，也不需要服务器运维。

## 目录

| 文件 | 作用 |
| :--- | :--- |
| `src/index.js` | Worker 源码（MIT，原创极简实现，支持 `/register`、`/push`、`/ping`、`/healthz`、`/info`） |
| `schema.sql` | D1 建表语句（`devices`） |
| `wrangler.toml` | Wrangler 配置：Worker 名称、D1 绑定 `database`、`ALLOW_NEW_DEVICE` 开关 |

APNs 使用的 AuthKey / Team ID 来自 Bark 官方开源项目（`Finb/bark-server`）内置的公开推送密钥，主题固定为 `me.fin.bark`，官方 Bark App 才能接收。

## 首次部署

前置：Node.js 18+，一个 Cloudflare 账号（邮箱注册即可，不需要绑卡）。

```bash
cd deploy/bark-worker

# 1) 登录 Cloudflare（会打开浏览器，点击“授权”）
npx wrangler@4 login
npx wrangler@4 whoami

# 2) 创建 D1 数据库（只需一次），把输出的 database_id 填进 wrangler.toml
npx wrangler@4 d1 create 4ksj-bark-db

# 3) 建表（只需一次）
npx wrangler@4 d1 execute 4ksj-bark-db --remote --file=schema.sql

# 4) 部署
npx wrangler@4 deploy
```

部署成功会输出 `https://4ksj-bark.<你的子域>.workers.dev`。验证：

```bash
curl https://4ksj-bark.<你的子域>.workers.dev/healthz   # ok
curl https://4ksj-bark.<你的子域>.workers.dev/ping      # {"code":200,"message":"pong"}
curl https://4ksj-bark.<你的子域>.workers.dev/info      # {"version":"2.4.0",...,"devices":0}
```

## iPhone 注册设备

1. App Store 安装 **Bark**（`https://apps.apple.com/app/bark-custom-notifications/id1403753865`）。
2. 打开 Bark → 右上角 `+`（或“添加服务器”）→ 服务器地址填 `https://4ksj-bark.<你的子域>.workers.dev`（**不要**带 `/push`）→ 保存。
3. 在 Bark 中进入该服务器，复制生成的 **设备 key**（22 位左右，类似 `OOge0mABbXGH_jfBSzQofA`）。
4. 可访问 `https://4ksj-bark.<你的子域>.workers.dev/info`，`devices` 应变成 `1`。

> 如果 iPhone 打不开 `workers.dev`（国内部分网络会拦截）：先让 iPhone 走代理完成注册，或给 Worker 绑定一个自己能访问的自定义域名（Cloudflare 控制台 → Workers → 4ksj-bark → Settings → Domains & Routes → Add Custom Domain）。注册完成后，推送本身走苹果 APNs，不再需要手机访问 Worker。

注册成功后建议关闭新设备注册，防止陌生人拿你的 Worker 当 APNs 中转：

```bash
# 把 wrangler.toml 里的 ALLOW_NEW_DEVICE 改为 "false" 后重新部署
npx wrangler@4 deploy
```

以后换手机 / 重装 Bark 需要重新注册时，临时改回 `"true"` 部署一次即可，已注册设备的 key 和 D1 数据不受影响。

## 推送到 iPhone

```bash
curl -X POST "https://4ksj-bark.<你的子域>.workers.dev/push" \
  -H "Content-Type: application/json" \
  -d '{"device_key":"你的设备key","title":"测试推送","body":"如果你在 iPhone 上看到这条通知，说明自建 Bark 服务正常","group":"4KSJ"}'
```

也可以在浏览器直接打开（适合快速自测）：

```text
https://4ksj-bark.<你的子域>.workers.dev/<设备key>/<标题>/<正文>
```

成功返回 `{"code":200,"message":"success"}`；失败返回 `{"code":401,"message":"push failed: BadDeviceToken"}` 之类的 APNs 原因。设备卸载/重装后 token 失效时，Worker 会自动清空旧 token，等 Bark App 重新注册。

## 配置到 GitHub Actions

在仓库 **Settings → Secrets and variables → Actions** 中配置（4KSJ 登录和 V2free 签到共用一套，V2free 也支持单独用 `V2FREE_BARK_*` 覆盖）：

| 类型 | 名称 | 值 |
| :--- | :--- | :--- |
| Variables | `FOURKSJ_BARK_URL` | `https://4ksj-bark.<你的子域>.workers.dev` |
| Secrets | `FOURKSJ_BARK_KEY` | Bark App 中复制的设备 key |
| Variables（可选） | `FOURKSJ_BARK_GROUP` | 通知分组名，默认 `4KSJ` |

URL 和设备 key 必须成对配置，否则启动时报 `ConfigError`；设备 key 只放 Secrets，不要写进代码或 README。

## 本地开发与清理

```bash
npx wrangler@4 dev            # 本地预览（需要先用 --local 建表/写入测试数据）
npx wrangler@4 tail           # 查看线上实时日志
npx wrangler@4 d1 execute 4ksj-bark-db --remote --command "SELECT key, device_type, updated_at FROM devices"
```

不想用了可以直接在 Cloudflare 控制台删除 Worker 和 `4ksj-bark-db` 数据库，没有费用。

## 安全说明

- 设备 key 由服务端随机生成（128 位随机数 Base64URL 编码，22 个字符），知道 Worker 地址也无法伪造别人的 key。
- `/register` 在 `ALLOW_NEW_DEVICE="false"` 时拒绝新设备；建议注册完自己的 iPhone 后关闭。
- `/info` 只返回版本和设备数量，不返回 token/key；需要隐藏数量可设置 `ALLOW_QUERY_NUMS="false"`。
- Worker 不保存消息内容，只保存 `key / token / device_type / updated_at`；推送正文直接从 GitHub Actions 发给 Worker 再转给 APNs，不落库。