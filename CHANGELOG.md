# 修改记录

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