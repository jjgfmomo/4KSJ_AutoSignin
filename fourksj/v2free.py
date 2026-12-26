"""V2free（SSPanel-Uim 机场）每日自动签到：支持浏览器 Cookie 会话或邮箱密码登录。"""

import argparse
import gzip
import json
import logging
import os
import random
import re
import ssl
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from http.cookiejar import CookieJar
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from . import __version__
from .config import NotifyConfig, mask_username
from .cookie_util import load_cookie_header, normalize_cookie_header
from .exceptions import CaptchaRequired, CheckinError, ConfigError, FourksjError, LoginError, NetworkError
from .models import NotificationResult
from .notifier import Notifier

logger = logging.getLogger("fourksj.v2free")

DEFAULT_BASE_URL = "https://v2free.org"
# 与浏览器请求头保持一致，避免 Cookie 绑定 User-Agent 时失效
V2FREE_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
REDIRECT_STATUS = {301, 302, 303, 307, 308}
CHALLENGE_MARKERS = (
    "just a moment",
    "attention required",
    "cf-browser-verification",
    "cf_chl_",
    "challenge-platform",
    "__cf_chl",
    "checking your browser",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _as_bool(value: str, name: str) -> bool:
    lowered = (value or "").strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} 必须是布尔值（true/false）")


def _as_positive_float(value: str, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是数字") from exc
    if number <= 0:
        raise ConfigError(f"{name} 必须大于 0")
    return number


def _as_non_negative_float(value: str, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是数字") from exc
    if number < 0:
        raise ConfigError(f"{name} 不能为负数")
    return number


def _as_retries(value: str, name: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是整数") from exc
    if number < 0 or number > 10:
        raise ConfigError(f"{name} 必须在 0~10 之间")
    return number


@dataclass
class V2FreeSettings:
    base_url: str = DEFAULT_BASE_URL
    cookie: str = ""
    email: str = ""
    password: str = ""
    code: str = ""  # 可选：两步验证码（绝大多数账号没有设置，留空）
    timeout: float = 20.0
    retries: int = 2
    backoff: float = 1.5
    proxy: str = ""
    verify_tls: bool = True
    user_agent: str = V2FREE_DEFAULT_USER_AGENT
    notify: NotifyConfig = field(default_factory=NotifyConfig)

    def auth_mode(self) -> str:
        return "cookie" if self.cookie else "password"

    def account_label(self) -> str:
        return "Cookie 会话" if self.cookie else mask_username(self.email)

    def cookie_names(self) -> List[str]:
        names: List[str] = []
        for part in self.cookie.split(";"):
            if "=" in part:
                name = part.split("=", 1)[0].strip()
                if name:
                    names.append(name)
        return names

    def public_dict(self) -> Dict[str, object]:
        """安全视图：不包含 Cookie、密码或通知密钥。"""
        return {
            "service": "v2free",
            "base_url": self.base_url,
            "auth_mode": self.auth_mode(),
            "account": self.account_label(),
            "cookie_enabled": bool(self.cookie),
            "email_masked": mask_username(self.email) if not self.cookie else "***",
            "notify_services": self.notify.enabled_services(),
            "timeout": self.timeout,
            "retries": self.retries,
        }


@dataclass
class V2FreeOutcome:
    account: str
    auth_mode: str
    status: str  # success / already / failed / skipped
    message: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def status_label(self) -> str:
        return {
            "success": "签到成功",
            "already": "今日已签",
            "failed": "失败",
            "skipped": "已跳过",
        }.get(self.status, self.status)

    def describe(self) -> str:
        return f"[{self.account}] {self.status_label()}：{self.message}"


@dataclass
class V2FreeHttpResponse:
    status: int
    url: str
    text: str
    headers: Dict[str, str]


class _NoRedirect(HTTPRedirectHandler):
    """不自动跟随重定向，便于检测 302 /auth/login 判断登录态。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


class V2FreeClient:
    """一个实例对应一次 v2free 会话（独立 CookieJar）。"""

    def __init__(self, settings: V2FreeSettings) -> None:
        self.settings = settings
        self.cookies = CookieJar()
        self.using_cookie = bool(settings.cookie)
        context = ssl.create_default_context()
        if not settings.verify_tls:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        handlers: list = [HTTPCookieProcessor(self.cookies), HTTPSHandler(context=context), _NoRedirect()]
        if settings.proxy:
            handlers.append(ProxyHandler({"http": settings.proxy, "https": settings.proxy}))
        else:
            handlers.append(ProxyHandler({}))
        self.opener = build_opener(*handlers)
        if self.using_cookie:
            count = load_cookie_header(settings.cookie, self.cookies, self._base_url())
            logger.debug("已加载 %s 个 Cookie（V2free Cookie 会话模式）", count)

    def _base_url(self) -> str:
        return self.settings.base_url.rstrip("/")

    def _url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(self._base_url() + "/", path.lstrip("/"))

    def _base_headers(self) -> Dict[str, str]:
        return {
            "User-Agent": self.settings.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh-HK;q=0.9,zh-TW;q=0.8,zh;q=0.7",
            "Connection": "close",
        }

    @staticmethod
    def _decode(raw: bytes, headers: Dict[str, str]) -> str:
        encoding = (headers.get("content-encoding") or "").lower()
        if encoding == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        content_type = headers.get("content-type", "")
        match = re.search(r"charset=([A-Za-z0-9_-]+)", content_type, re.IGNORECASE)
        charset = match.group(1) if match else "utf-8"
        try:
            return raw.decode(charset)
        except (LookupError, UnicodeDecodeError):
            return raw.decode("utf-8", errors="replace")

    def _request(
        self,
        method: str,
        path: str,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        max_retries: Optional[int] = None,
    ) -> V2FreeHttpResponse:
        url = self._url(path)
        request_headers = self._base_headers()
        if headers:
            request_headers.update(headers)
        body: Optional[bytes] = None
        if data is not None:
            body = urlencode(data, encoding="utf-8").encode("utf-8")
            request_headers.setdefault("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")

        retries = self.settings.retries if max_retries is None else max_retries
        total_attempts = max(0, retries) + 1
        last_error: Optional[Exception] = None
        for attempt in range(total_attempts):
            if attempt:
                wait = max(0.0, self.settings.backoff) * (2 ** (attempt - 1))
                if wait:
                    time.sleep(wait)
            try:
                request = Request(url, data=body, headers=request_headers, method=method.upper())
                with self.opener.open(request, timeout=self.settings.timeout) as response:
                    raw = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise NetworkError(f"响应体超过限制（{MAX_RESPONSE_BYTES} 字节）：{url}")
                    resp_headers = {key.lower(): value for key, value in response.headers.items()}
                    return V2FreeHttpResponse(
                        status=getattr(response, "status", 200),
                        url=response.geturl(),
                        text=self._decode(raw, resp_headers),
                        headers=resp_headers,
                    )
            except HTTPError as exc:
                last_error = exc
                try:
                    raw = exc.read(MAX_RESPONSE_BYTES + 1)
                except Exception:  # pragma: no cover - 读取错误响应失败时降级
                    raw = b""
                resp_headers = {key.lower(): value for key, value in (exc.headers or {}).items()}
                try:
                    exc.close()
                except Exception:  # pragma: no cover
                    pass
                if exc.code in RETRYABLE_STATUS and attempt < total_attempts - 1:
                    logger.warning("v2free 返回 HTTP %s，准备重试（%s/%s）：%s", exc.code, attempt + 1, total_attempts - 1, url)
                    continue
                return V2FreeHttpResponse(
                    status=exc.code,
                    url=getattr(exc, "url", url) or url,
                    text=self._decode(raw, resp_headers),
                    headers=resp_headers,
                )
            except (URLError, TimeoutError, ConnectionError, OSError) as exc:
                last_error = exc
                if attempt < total_attempts - 1:
                    logger.warning("v2free 网络请求失败，准备重试（%s/%s）：%s", attempt + 1, total_attempts - 1, getattr(exc, "reason", exc))
                    continue
                reason = getattr(exc, "reason", exc)
                raise NetworkError(f"网络请求失败：{method.upper()} {url}：{reason}") from exc
        raise NetworkError(f"网络请求失败：{method.upper()} {url}：{last_error}")  # pragma: no cover

    @staticmethod
    def _redirect_location(response: V2FreeHttpResponse) -> str:
        return response.headers.get("location", "").strip()

    @staticmethod
    def _is_challenge(response: V2FreeHttpResponse) -> bool:
        low = (response.text or "").lower()
        if "cf-browser-verification" in low or "__cf_chl" in low:
            return True
        if response.status in (403, 429, 503) and any(marker in low for marker in CHALLENGE_MARKERS):
            return True
        if response.status == 403 and "cloudflare" in low:
            return True
        return False

    def _guard(self, response: V2FreeHttpResponse) -> None:
        if self._is_challenge(response):
            raise CaptchaRequired(
                f"Cloudflare 人机验证拦截（HTTP {response.status}）；"
                "请检查网络出口是否被 Cloudflare 拦截，或重新在浏览器通过验证后更新 Cookie"
            )

    def _ensure_logged_in(self) -> V2FreeHttpResponse:
        response = self._request(
            "GET",
            "/user",
            headers={
                "Referer": self._url("/"),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        self._guard(response)
        if response.status in REDIRECT_STATUS:
            location = self._redirect_location(response)
            if "/auth/login" in location:
                if self.using_cookie:
                    missing = [name for name in ("uid", "email", "key") if name not in self.settings.cookie_names()]
                    extra = f"，缺少关键 Cookie：{', '.join(missing)}" if missing else ""
                    raise LoginError(
                        "V2FREE_COOKIE 已失效或不完整（访问 /user 被重定向到 /auth/login）"
                        f"{extra}；请重新登录并复制完整 Cookie（含 uid、email、key、ip、expire_in），"
                        "或改用 V2FREE_EMAIL + V2FREE_PASSWORD"
                    )
                raise LoginError("登录后访问 /user 仍被重定向到 /auth/login，登录态未生效")
            raise LoginError(f"访问 /user 被重定向到 {location or '未知地址'}")
        if response.status != 200:
            raise LoginError(f"访问 /user 失败：HTTP {response.status}")
        return response

    def login(self, email: str = "", password: str = "") -> str:
        """Cookie 模式校验会话；密码模式登录并获取 Cookie。返回登录说明。"""
        if self.using_cookie:
            self._ensure_logged_in()
            logger.info("V2free Cookie 会话有效")
            return "Cookie 登录有效"

        login_page = self._request("GET", "/auth/login")
        self._guard(login_page)
        if login_page.status != 200:
            raise LoginError(f"登录页无法访问：HTTP {login_page.status}")

        payload = {
            "agree": "1",
            "email": email or self.settings.email,
            "passwd": password or self.settings.password,
            # 新版 SSPanel 参数名为 password，同时提交兼容不同版本
            "password": password or self.settings.password,
            "code": self.settings.code or "",
            "remember_me": "on",
        }
        response = self._request(
            "POST",
            "/auth/login",
            data=payload,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Origin": self._base_url(),
                "Referer": self._url("/auth/login"),
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            },
        )
        self._guard(response)
        hx_redirect = response.headers.get("hx-redirect", "")
        if "/auth/mfa" in hx_redirect:
            raise LoginError("账号启用了两步验证（MFA），自动登录需要验证码；请改用浏览器完整 Cookie 模式（V2FREE_COOKIE）")

        data: Optional[Dict[str, Any]] = None
        if response.text.strip():
            try:
                parsed = json.loads(response.text)
                if isinstance(parsed, dict):
                    data = parsed
            except json.JSONDecodeError:
                data = None

        if data is not None:
            ret = data.get("ret", data.get("code"))
            msg = str(data.get("msg") or data.get("message") or "").strip()
            if str(ret) == "1":
                if any(marker in msg for marker in ("两步", "二步", "二步认证", "二步验证", "MFA", "2FA")):
                    raise LoginError("账号启用了两步验证（MFA），自动登录需要验证码；请改用浏览器完整 Cookie 模式（V2FREE_COOKIE）")
            else:
                low = msg.lower()
                if any(marker in msg for marker in ("验证结果", "验证码", "人机验证")) or "captcha" in low:
                    raise CaptchaRequired(f"登录要求人机验证：{msg or '请稍后重试'}")
                raise LoginError(f"登录失败：{msg or '未知错误'}")
        elif response.status in REDIRECT_STATUS and "/auth/login" in self._redirect_location(response):
            raise LoginError("登录接口重定向回登录页，账号或密码可能不正确")
        elif response.status != 200 and response.status not in (301, 302, 303, 307, 308):
            raise LoginError(f"登录接口返回 HTTP {response.status}")

        self._ensure_logged_in()
        logger.info("V2free 账号登录成功")
        return "登录成功"

    def checkin(self) -> Tuple[str, str]:
        """POST /user/checkin，返回 (status, message)，status 为 success/already/failed。"""
        response = self._request(
            "POST",
            "/user/checkin",
            data={},
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Origin": self._base_url(),
                "Referer": self._url("/user"),
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            },
        )
        self._guard(response)
        if response.status in REDIRECT_STATUS:
            location = self._redirect_location(response)
            if "/auth/login" in location:
                raise LoginError("登录态已失效（签到请求被重定向到 /auth/login）")
            raise CheckinError(f"签到请求被重定向到 {location or '未知地址'}")
        if response.status != 200:
            raise NetworkError(f"签到接口返回 HTTP {response.status}")

        raw = (response.text or "").strip()
        if not raw:
            return "failed", "签到接口响应为空"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            if "签到成功" in raw:
                return "success", "签到成功"
            raise CheckinError(f"签到响应不是 JSON：{raw[:100]}")
        if not isinstance(payload, dict):
            raise CheckinError("签到响应格式不是 JSON 对象")

        ret = payload.get("ret", payload.get("code"))
        msg = str(payload.get("msg") or payload.get("message") or "").strip()
        low = msg.lower()
        if str(ret) == "1" or str(ret) == "200" or payload.get("success") is True:
            return "success", msg or "签到成功"
        if any(marker in msg for marker in ("暂时还不能签到", "今日已签", "已经签到", "已签到", "重复签到")) or "already" in low:
            return "already", msg or "今日已签到"
        if any(marker in msg for marker in ("验证结果", "验证码", "人机验证")) or "captcha" in low:
            raise CaptchaRequired(f"签到需要人机验证：{msg or '系统要求验证'}")
        return "failed", msg or f"签到失败（ret={ret}）"


def load_settings(env: Optional[Dict[str, str]] = None) -> V2FreeSettings:
    """从环境变量加载 V2free 配置：V2FREE_COOKIE 或 V2FREE_EMAIL + V2FREE_PASSWORD。"""
    environment: Dict[str, str] = dict(os.environ if env is None else env)

    def value(name: str) -> str:
        return (environment.get(name) or "").strip()

    cookie = normalize_cookie_header(environment.get("V2FREE_COOKIE", ""))
    email = value("V2FREE_EMAIL")
    password = environment.get("V2FREE_PASSWORD") or ""
    if not cookie and not (email and password):
        if email or password:
            raise ConfigError("环境变量 V2FREE_EMAIL 与 V2FREE_PASSWORD 必须同时设置（或设置 V2FREE_COOKIE）")
        raise ConfigError(
            "未配置 V2free 登录凭据：推荐设置 V2FREE_EMAIL 与 V2FREE_PASSWORD（每次运行自动登录，适合 GitHub Actions）；"
            "或设置完整的 V2FREE_COOKIE（包含 uid、email、key、ip、expire_in）"
        )

    base_url = (value("V2FREE_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise ConfigError("V2FREE_BASE_URL 必须以 http:// 或 https:// 开头")

    timeout = _as_positive_float(value("V2FREE_TIMEOUT") or "20", "V2FREE_TIMEOUT")
    retries = _as_retries(value("V2FREE_RETRIES") or "2", "V2FREE_RETRIES")
    backoff = _as_non_negative_float(value("V2FREE_BACKOFF") or "1.5", "V2FREE_BACKOFF")
    verify_tls = True if not value("V2FREE_VERIFY_TLS") else _as_bool(value("V2FREE_VERIFY_TLS"), "V2FREE_VERIFY_TLS")
    user_agent = value("V2FREE_USER_AGENT") or V2FREE_DEFAULT_USER_AGENT

    notify = NotifyConfig(
        serverchan_key=value("V2FREE_SERVERCHAN_KEY") or value("FOURKSJ_SERVERCHAN_KEY"),
        pushplus_token=value("V2FREE_PUSHPLUS_TOKEN") or value("FOURKSJ_PUSHPLUS_TOKEN"),
        webhook_url=value("V2FREE_WEBHOOK_URL") or value("FOURKSJ_WEBHOOK_URL"),
        ntfy_url=value("V2FREE_NTFY_URL") or value("FOURKSJ_NTFY_URL"),
        ntfy_topic=value("V2FREE_NTFY_TOPIC") or value("FOURKSJ_NTFY_TOPIC"),
        ntfy_token=value("V2FREE_NTFY_TOKEN") or value("FOURKSJ_NTFY_TOKEN"),
        bark_url=value("V2FREE_BARK_URL") or value("FOURKSJ_BARK_URL"),
        bark_key=value("V2FREE_BARK_KEY") or value("FOURKSJ_BARK_KEY"),
        bark_group=value("V2FREE_BARK_GROUP") or value("FOURKSJ_BARK_GROUP") or "4KSJ",
    )
    notify.validate()
    return V2FreeSettings(
        base_url=base_url,
        cookie=cookie,
        email=email,
        password=password,
        code=value("V2FREE_CODE"),
        timeout=timeout,
        retries=retries,
        backoff=backoff,
        proxy=value("V2FREE_PROXY"),
        verify_tls=verify_tls,
        user_agent=user_agent,
        notify=notify,
    )


class V2FreeRunner:
    def __init__(
        self,
        settings: V2FreeSettings,
        client_factory: Optional[Callable[[V2FreeSettings], V2FreeClient]] = None,
        notifier_factory: Optional[Callable[[NotifyConfig], Notifier]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.client_factory = client_factory or V2FreeClient
        self.notifier_factory = notifier_factory or (lambda config: Notifier(config))
        self.sleep_fn = sleep_fn

    def run(self, dry_run: bool = False, skip_notify: bool = False) -> Dict[str, object]:
        started = _now_iso()
        account = self.settings.account_label()
        auth_mode = self.settings.auth_mode()
        notifications: List[NotificationResult] = []

        if dry_run:
            outcome = V2FreeOutcome(account, auth_mode, "skipped", "dry-run：仅校验配置，未登录、未签到、未推送")
            logger.info("v2free dry-run 完成：配置校验通过（auth_mode=%s）", auth_mode)
        else:
            outcome = self._run_once(account, auth_mode)
            logger.info("%s", outcome.describe())
            if not skip_notify:
                title, content = self.build_message(outcome)
                notifier = self.notifier_factory(self.settings.notify)
                for item in notifier.send(title, content):
                    notifications.append(item)
                    if not item.ok:
                        logger.warning("通知推送失败（%s）：%s", item.service, item.detail)
                    else:
                        logger.info("通知推送成功（%s）", item.service)
        finished = _now_iso()
        return {
            "service": "v2free",
            "version": __version__,
            "site": self.settings.base_url,
            "auth_mode": auth_mode,
            "dry_run": dry_run,
            "started_at": started,
            "finished_at": finished,
            "status": outcome.status,
            "message": outcome.message,
            "account": outcome.to_dict(),
            "notifications": [item.to_dict() for item in notifications],
        }

    def _run_once(self, account: str, auth_mode: str) -> V2FreeOutcome:
        try:
            client = self.client_factory(self.settings)
            client.login(self.settings.email, self.settings.password)
            status, message = client.checkin()
            if status == "already":
                message = message or "今日已签到"
            return V2FreeOutcome(account, auth_mode, status, message)
        except CaptchaRequired as exc:
            return V2FreeOutcome(account, auth_mode, "failed", f"需要人机验证：{exc}")
        except LoginError as exc:
            return V2FreeOutcome(account, auth_mode, "failed", f"登录失败：{exc}")
        except CheckinError as exc:
            return V2FreeOutcome(account, auth_mode, "failed", f"签到失败：{exc}")
        except NetworkError as exc:
            return V2FreeOutcome(account, auth_mode, "failed", f"网络请求失败：{exc}")
        except FourksjError as exc:
            return V2FreeOutcome(account, auth_mode, "failed", str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("v2free 运行时出现未预期异常")
            return V2FreeOutcome(account, auth_mode, "failed", f"未预期异常：{type(exc).__name__}: {exc}")

    @staticmethod
    def build_message(outcome: V2FreeOutcome) -> Tuple[str, str]:
        if outcome.status == "success":
            title = f"V2FREE 每日签到：{outcome.message}" if outcome.message else "V2FREE 每日签到：签到成功"
        elif outcome.status == "already":
            title = "V2FREE 每日签到：今日已签"
        else:
            title = "V2FREE 每日签到：失败"
        method = "浏览器 Cookie 会话" if outcome.auth_mode == "cookie" else "邮箱密码登录"
        lines = [outcome.describe(), f"登录方式：{method}", f"时间：{_now_iso()}"]
        return title, "\n".join(lines)


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("必须是整数秒") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("不能为负数")
    return number


def _configure_logging(verbose: bool, log_file: Optional[str] = None) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: List[logging.Handler] = [logging.StreamHandler(stream=sys.stderr)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="v2free",
        description="V2FREE（SSPanel-Uim）每日自动签到：支持 V2FREE_COOKIE 会话或 V2FREE_EMAIL+V2FREE_PASSWORD 登录",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--dry-run", action="store_true", help="只校验配置，不登录、不签到、不推送")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    parser.add_argument("--skip-notify", action="store_true", help="本次不发送任何通知")
    parser.add_argument(
        "--random-delay",
        type=_non_negative_int,
        default=0,
        metavar="MAX_SECONDS",
        help="执行前随机等待 0~MAX_SECONDS 秒，用于每天不定时间签到",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--log-file", help="同时把日志写入文件")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "run":
        arguments = arguments[1:]
    parser = build_parser()
    args = parser.parse_args(arguments)

    _configure_logging(args.verbose, args.log_file)
    try:
        settings = load_settings()
    except ConfigError as exc:
        logger.error("配置错误：%s", exc)
        return 2

    if not args.dry_run and args.random_delay > 0:
        delay = random.randint(0, args.random_delay)
        logger.info("随机延迟 %s 秒后开始执行（上限 %s 秒）", delay, args.random_delay)
        time.sleep(delay)

    runner = V2FreeRunner(settings)
    report = runner.run(dry_run=args.dry_run, skip_notify=args.skip_notify)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        account = report["account"]
        print(f"[{account['account']}] {V2FreeOutcome(**account).status_label()}：{account['message']}")
        for item in report.get("notifications", []):
            state = "成功" if item.get("ok") else "失败"
            print(f"通知 {item.get('service')}：{state}（{item.get('detail')}）")
    return 1 if report.get("status") == "failed" else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())