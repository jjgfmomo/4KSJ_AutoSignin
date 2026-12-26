"""配置加载：TOML 文件 + 环境变量，零第三方依赖（TOML 需 Python 3.11+ 或 tomli）。"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .exceptions import ConfigError

try:  # Python 3.11+
    import tomllib  # type: ignore
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    try:
        import tomli as tomllib  # type: ignore
    except ModuleNotFoundError:  # pragma: no cover
        tomllib = None  # type: ignore

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

DEFAULT_CONFIG_TEMPLATE = """# 4KSJ AutoSignin 配置文件
# 建议通过环境变量 / GitHub Secrets 提供账号密码或 Cookie，不要把真实凭据提交到 Git。
# 当前默认目标：https://www.4ksj.org（Discuz! X3.5，登录需要图片验证码）。
# 4ksj.org 的登录页带图形验证码，推荐在浏览器登录后复制 Cookie 到 FOURKSJ_COOKIE，
# 以 Cookie 会话模式每日访问；纯账号密码模式遇到验证码会如实失败，不会绕过。
# 先运行 `python3 4ksj.py doctor` 确认目标站点可用。

[site]
base_url = "https://www.4ksj.org"
# 运行模式：login = 每日仅登录/验证会话；checkin = 登录后调用 Discuz 签到插件
mode = "login"
timeout = 15
retries = 2
backoff = 1.5
# proxy = "http://127.0.0.1:7890"
verify_tls = true
# 账号之间的间隔秒数，避免触发限流
account_delay = 1.0
# Cookie 会话：可在浏览器登录后复制 Cookie 请求头填到这里（推荐用 FOURKSJ_COOKIE 环境变量）
# cookie = "${FOURKSJ_COOKIE}"
# 以下仅在 mode = "checkin" 时使用；兼容原 4K世界 Discuz 签到接口
checkin_page_path = "/qiandao/"
checkin_path = "/qiandao.php?sign={formhash}"

[notify]
# 留空表示不启用对应通知
serverchan_key = ""
pushplus_token = ""
webhook_url = ""
# 自建 Bark（deploy/bark-worker 部署到 Cloudflare Workers 后填写，iPhone 原生推送）
# bark_url = "https://4ksj-bark.jjgfmomo.workers.dev"
# bark_key = "${FOURKSJ_BARK_KEY}"
# bark_group = "4KSJ"

[[accounts]]
name = "主账号"
username = "${FOURKSJ_USERNAME}"
password = "${FOURKSJ_PASSWORD}"
enabled = true
"""

@dataclass
class Account:
    username: str
    password: str
    name: str = ""
    enabled: bool = True

    def label(self) -> str:
        return self.name or mask_username(self.username)

    def public_dict(self) -> Dict[str, object]:
        return {
            "name": self.label(),
            "username": mask_username(self.username),
            "enabled": self.enabled,
        }


@dataclass
class NotifyConfig:
    serverchan_key: str = ""
    pushplus_token: str = ""
    webhook_url: str = ""
    # 自建 ntfy 服务（地址 + 主题必须同时配置；token 可选，用于鉴权发布）
    ntfy_url: str = ""
    ntfy_topic: str = ""
    ntfy_token: str = ""
    # 自建 Bark 服务（Cloudflare Worker 版，iPhone 原生 APNs 推送；地址 + 设备 key 必须同时配置）
    bark_url: str = ""
    bark_key: str = ""
    bark_group: str = "4KSJ"

    def enabled_services(self) -> List[str]:
        services = []
        if self.serverchan_key:
            services.append("serverchan")
        if self.pushplus_token:
            services.append("pushplus")
        if self.webhook_url:
            services.append("webhook")
        if self.ntfy_url and self.ntfy_topic:
            services.append("ntfy")
        if self.bark_url and self.bark_key:
            services.append("bark")
        return services

    def validate(self) -> None:
        if bool(self.ntfy_url) != bool(self.ntfy_topic):
            raise ConfigError("ntfy 通知需要同时配置 NTFY_URL 与 NTFY_TOPIC（Token 可选）")
        if self.ntfy_url and not self.ntfy_url.startswith(("http://", "https://")):
            raise ConfigError("NTFY_URL 必须以 http:// 或 https:// 开头")
        if bool(self.bark_url) != bool(self.bark_key):
            raise ConfigError("Bark 通知需要同时配置 BARK_URL 与 BARK_KEY（设备 key 在 Bark App 中获取）")
        if self.bark_url and not self.bark_url.startswith(("http://", "https://")):
            raise ConfigError("BARK_URL 必须以 http:// 或 https:// 开头")


@dataclass
class Settings:
    base_url: str = "https://www.4ksj.org"
    mode: str = "login"  # login = 仅登录/验证会话；checkin = 登录并签到
    cookie: str = ""  # 浏览器登录后的 Cookie 请求头（Cookie 会话模式）
    timeout: float = 15.0
    retries: int = 2
    backoff: float = 1.5
    proxy: str = ""
    verify_tls: bool = True
    account_delay: float = 1.0
    login_path: str = "/member.php?mod=logging&action=login"
    home_path: str = "/"
    checkin_page_path: str = "/qiandao/"
    checkin_path: str = "/qiandao.php?sign={formhash}"
    logout_path: str = "/member.php?mod=logging&action=logout&formhash={formhash}"
    user_agent: str = DEFAULT_USER_AGENT
    accounts: List[Account] = field(default_factory=list)
    notify: NotifyConfig = field(default_factory=NotifyConfig)

    def public_dict(self) -> Dict[str, object]:
        """用于日志/JSON 的安全视图，不包含任何密码或通知密钥。"""
        return {
            "base_url": self.base_url,
            "mode": self.mode,
            "auth_mode": "cookie" if self.cookie else "password",
            "cookie_enabled": bool(self.cookie),
            "timeout": self.timeout,
            "retries": self.retries,
            "backoff": self.backoff,
            "verify_tls": self.verify_tls,
            "proxy_enabled": bool(self.proxy),
            "checkin_page_path": self.checkin_page_path,
            "checkin_path": self.checkin_path,
            "accounts": [account.public_dict() for account in self.accounts],
            "notify_services": self.notify.enabled_services(),
        }


def mask_username(username: str) -> str:
    """日志和报告中对账号做脱敏，避免泄露完整登录名。"""
    value = (username or "").strip()
    if not value:
        return "***"
    if "@" in value:
        local, domain = value.split("@", 1)
        if len(local) > 2:
            return f"{local[:2]}***@{domain}"
        return f"{local[:1]}***@{domain}"
    if len(value) <= 2:
        return f"{value[:1]}***"
    return f"{value[:2]}***{value[-1:]}"


def _expand_env(value: Any, env: Dict[str, str], path: str) -> Any:
    if isinstance(value, str):
        def replace(match: "re.Match[str]") -> str:
            key = match.group(1)
            if not env.get(key):
                raise ConfigError(f"配置 {path} 引用了未设置的环境变量：{key}")
            return env[key]

        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", replace, value)
    if isinstance(value, dict):
        return {key: _expand_env(item, env, f"{path}.{key}") for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item, env, f"{path}[{index}]") for index, item in enumerate(value)]
    return value


def _as_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    raise ConfigError(f"{name} 必须是布尔值（true/false）")


def _as_float(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是数字") from exc
    if result < 0:
        raise ConfigError(f"{name} 不能为负数")
    return result


def _as_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{name} 必须是整数")
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是整数") from exc
    if result < 0:
        raise ConfigError(f"{name} 不能为负数")
    return result


def _check_unknown(section: Dict[str, Any], allowed: set, name: str) -> None:
    unknown = sorted(set(section) - allowed)
    if unknown:
        raise ConfigError(f"配置 [{name}] 含未知字段：{', '.join(unknown)}")


def load_settings(config_path: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> Settings:
    """加载配置并合并环境变量。

    优先级：环境变量 > TOML 文件 > 默认值。
    """
    environment: Dict[str, str] = dict(os.environ if env is None else env)

    selected_path: Optional[Path] = None
    if config_path:
        selected_path = Path(config_path).expanduser()
        if not selected_path.is_file():
            raise ConfigError(f"配置文件不存在：{selected_path}")
    elif environment.get("FOURKSJ_CONFIG"):
        selected_path = Path(environment["FOURKSJ_CONFIG"]).expanduser()
        if not selected_path.is_file():
            raise ConfigError(f"配置文件不存在：{selected_path}")
    elif Path("config.toml").is_file():
        selected_path = Path("config.toml")

    raw: Dict[str, Any] = {}
    if selected_path is not None:
        if tomllib is None:
            raise ConfigError("读取 TOML 配置需要 Python 3.11+（或安装 tomli）；也可以只使用环境变量运行")
        try:
            with selected_path.open("rb") as handle:
                raw = tomllib.load(handle)
        except ConfigError:
            raise
        except Exception as exc:
            raise ConfigError(f"解析配置文件失败：{selected_path}：{exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError("配置文件顶层必须是 TOML 表")
        raw = _expand_env(raw, environment, "$config")

    settings = Settings()

    # ---- [site] ----
    site = raw.get("site", {})
    if not isinstance(site, dict):
        raise ConfigError("配置 [site] 必须是表")
    allowed_site = {
        "base_url", "mode", "cookie", "timeout", "retries", "backoff", "proxy", "verify_tls",
        "account_delay", "login_path", "home_path", "checkin_page_path",
        "checkin_path", "logout_path", "user_agent",
    }
    _check_unknown(site, allowed_site, "site")
    if "base_url" in site:
        settings.base_url = str(site["base_url"])
    if "mode" in site:
        settings.mode = str(site["mode"] or "").strip().lower()
    if "cookie" in site:
        settings.cookie = str(site["cookie"] or "").strip()
    if "timeout" in site:
        settings.timeout = _as_float(site["timeout"], "site.timeout")
    if "retries" in site:
        settings.retries = _as_int(site["retries"], "site.retries")
    if "backoff" in site:
        settings.backoff = _as_float(site["backoff"], "site.backoff")
    if "proxy" in site:
        settings.proxy = str(site["proxy"] or "")
    if "verify_tls" in site:
        settings.verify_tls = _as_bool(site["verify_tls"], "site.verify_tls")
    if "account_delay" in site:
        settings.account_delay = _as_float(site["account_delay"], "site.account_delay")
    for field_name in ("login_path", "home_path", "checkin_page_path", "checkin_path", "logout_path", "user_agent"):
        if field_name in site and str(site[field_name]).strip():
            setattr(settings, field_name, str(site[field_name]))

    # 环境变量覆盖 [site]
    if environment.get("FOURKSJ_BASE_URL"):
        settings.base_url = environment["FOURKSJ_BASE_URL"]
    if environment.get("FOURKSJ_MODE"):
        settings.mode = environment["FOURKSJ_MODE"].strip().lower()
    if environment.get("FOURKSJ_COOKIE"):
        settings.cookie = environment["FOURKSJ_COOKIE"].strip()
    if environment.get("FOURKSJ_TIMEOUT"):
        settings.timeout = _as_float(environment["FOURKSJ_TIMEOUT"], "FOURKSJ_TIMEOUT")
    if environment.get("FOURKSJ_RETRIES"):
        settings.retries = _as_int(environment["FOURKSJ_RETRIES"], "FOURKSJ_RETRIES")
    if environment.get("FOURKSJ_BACKOFF"):
        settings.backoff = _as_float(environment["FOURKSJ_BACKOFF"], "FOURKSJ_BACKOFF")
    if environment.get("FOURKSJ_PROXY"):
        settings.proxy = environment["FOURKSJ_PROXY"]
    if environment.get("FOURKSJ_VERIFY_TLS"):
        settings.verify_tls = _as_bool(environment["FOURKSJ_VERIFY_TLS"], "FOURKSJ_VERIFY_TLS")
    if environment.get("FOURKSJ_ACCOUNT_DELAY"):
        settings.account_delay = _as_float(environment["FOURKSJ_ACCOUNT_DELAY"], "FOURKSJ_ACCOUNT_DELAY")
    if environment.get("FOURKSJ_CHECKIN_PATH"):
        settings.checkin_path = environment["FOURKSJ_CHECKIN_PATH"]
    if environment.get("FOURKSJ_CHECKIN_PAGE_PATH"):
        settings.checkin_page_path = environment["FOURKSJ_CHECKIN_PAGE_PATH"]

    settings.base_url = settings.base_url.strip().rstrip("/")
    if not settings.base_url.startswith(("http://", "https://")):
        raise ConfigError("site.base_url 必须以 http:// 或 https:// 开头")
    if settings.mode not in ("login", "checkin"):
        raise ConfigError("site.mode 只能是 login 或 checkin")
    if settings.timeout <= 0:
        raise ConfigError("site.timeout 必须大于 0")
    if settings.retries > 10:
        raise ConfigError("site.retries 不建议超过 10")
    if settings.mode == "checkin" and "{formhash}" not in settings.checkin_path:
        raise ConfigError("site.checkin_path 必须包含 {formhash} 占位符")
    if "{formhash}" not in settings.logout_path:
        raise ConfigError("site.logout_path 必须包含 {formhash} 占位符")
    # 容忍浏览器复制时带上 "Cookie:" 前缀与换行
    if settings.cookie.lower().startswith("cookie:"):
        settings.cookie = settings.cookie.split(":", 1)[1].strip()
    settings.cookie = " ".join(settings.cookie.split())

    # ---- [notify] ----
    notify_raw = raw.get("notify", {})
    if not isinstance(notify_raw, dict):
        raise ConfigError("配置 [notify] 必须是表")
    _check_unknown(
        notify_raw,
        {
            "serverchan_key", "pushplus_token", "webhook_url",
            "ntfy_url", "ntfy_topic", "ntfy_token",
            "bark_url", "bark_key", "bark_group",
        },
        "notify",
    )
    settings.notify = NotifyConfig(
        serverchan_key=str(notify_raw.get("serverchan_key", "") or ""),
        pushplus_token=str(notify_raw.get("pushplus_token", "") or ""),
        webhook_url=str(notify_raw.get("webhook_url", "") or ""),
        ntfy_url=str(notify_raw.get("ntfy_url", "") or ""),
        ntfy_topic=str(notify_raw.get("ntfy_topic", "") or ""),
        ntfy_token=str(notify_raw.get("ntfy_token", "") or ""),
        bark_url=str(notify_raw.get("bark_url", "") or ""),
        bark_key=str(notify_raw.get("bark_key", "") or ""),
        bark_group=str(notify_raw.get("bark_group", "") or "4KSJ"),
    )
    for env_name, attr in (
        ("FOURKSJ_SERVERCHAN_KEY", "serverchan_key"),
        ("FOURKSJ_PUSHPLUS_TOKEN", "pushplus_token"),
        ("FOURKSJ_WEBHOOK_URL", "webhook_url"),
        ("FOURKSJ_NTFY_URL", "ntfy_url"),
        ("FOURKSJ_NTFY_TOPIC", "ntfy_topic"),
        ("FOURKSJ_NTFY_TOKEN", "ntfy_token"),
        ("FOURKSJ_BARK_URL", "bark_url"),
        ("FOURKSJ_BARK_KEY", "bark_key"),
        ("FOURKSJ_BARK_GROUP", "bark_group"),
    ):
        if environment.get(env_name):
            setattr(settings.notify, attr, environment[env_name].strip())
    settings.notify.validate()

    # ---- [[accounts]] ----
    accounts_raw = raw.get("accounts", [])
    if not isinstance(accounts_raw, list):
        raise ConfigError("配置 [[accounts]] 必须是数组")

    # Cookie 会话模式：只使用一个浏览器会话，不需要也不读取账号密码
    if settings.cookie:
        settings.accounts = [Account(username="", password="", name="Cookie 会话", enabled=True)]
        return settings

    accounts: List[Account] = []
    for index, item in enumerate(accounts_raw):
        if not isinstance(item, dict):
            raise ConfigError(f"accounts[{index}] 必须是表")
        _check_unknown(item, {"name", "username", "password", "enabled"}, f"accounts[{index}]")
        accounts.append(
            Account(
                username=str(item.get("username", "") or "").strip(),
                password=str(item.get("password", "") or ""),
                name=str(item.get("name", "") or "").strip(),
                enabled=_as_bool(item.get("enabled", True), f"accounts[{index}].enabled"),
            )
        )

    env_username = (environment.get("FOURKSJ_USERNAME") or "").strip()
    env_password = environment.get("FOURKSJ_PASSWORD") or ""
    if env_username or env_password:
        if not env_username or not env_password:
            raise ConfigError("环境变量 FOURKSJ_USERNAME 与 FOURKSJ_PASSWORD 必须同时设置")
        if accounts:
            target = next((account for account in accounts if account.enabled), accounts[0])
            target.username = env_username
            target.password = env_password
        else:
            accounts.append(
                Account(
                    username=env_username,
                    password=env_password,
                    name=environment.get("FOURKSJ_ACCOUNT_NAME") or "环境变量账号",
                    enabled=True,
                )
            )

    # 支持通过环境变量追加多账号：FOURKSJ_USERNAME_2 / FOURKSJ_PASSWORD_2 ...（2~9）
    for number in range(2, 10):
        extra_user = (environment.get(f"FOURKSJ_USERNAME_{number}") or "").strip()
        extra_pass = environment.get(f"FOURKSJ_PASSWORD_{number}") or ""
        if extra_user or extra_pass:
            if not extra_user or not extra_pass:
                raise ConfigError(f"环境变量 FOURKSJ_USERNAME_{number} 与 FOURKSJ_PASSWORD_{number} 必须同时设置")
            if not any(account.username == extra_user for account in accounts):
                accounts.append(
                    Account(
                        username=extra_user,
                        password=extra_pass,
                        name=environment.get(f"FOURKSJ_ACCOUNT_NAME_{number}") or f"账号{number}",
                        enabled=True,
                    )
                )

    if not accounts:
        raise ConfigError(
            "未配置登录凭据：请设置 FOURKSJ_COOKIE（4ksj.org 推荐，绕过图片验证码限制的会话方式），"
            "或在 config.toml 填写 [[accounts]] / 设置 FOURKSJ_USERNAME 与 FOURKSJ_PASSWORD"
        )
    enabled_accounts = [account for account in accounts if account.enabled]
    if not enabled_accounts:
        raise ConfigError("所有账号都设置了 enabled = false，没有可执行账号")
    for index, account in enumerate(accounts):
        if not account.enabled:
            continue
        if not account.username or not account.password:
            raise ConfigError(f"accounts[{index}] 缺少 username 或 password（name={account.name or '未命名'}）")

    settings.accounts = accounts
    return settings


def write_example_config(output: str = "config.toml", force: bool = False) -> Path:
    """写出配置模板（权限 600），文件已存在时默认拒绝覆盖。"""
    path = Path(output).expanduser()
    if path.exists() and not force:
        raise ConfigError(f"文件已存在：{path}（如需覆盖请加 --force）")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DEFAULT_CONFIG_TEMPLATE, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover - Windows 等平台可能不支持
        pass
    return path