"""Discuz 站点 HTTP 客户端：基于标准库 urllib，无第三方依赖。"""

import gzip
import logging
import re
import ssl
import time
import urllib.request
from dataclasses import dataclass
from http.cookiejar import Cookie, CookieJar
from http.cookies import SimpleCookie
from typing import Any, Dict, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlparse
from urllib.request import HTTPSHandler, HTTPCookieProcessor, ProxyHandler, Request, build_opener

from .config import Settings
from .discuz import (
    classify_checkin_response,
    classify_login_response,
    detect_parked_site,
    extract_coins,
    extract_formhash,
    extract_formhash_input,
    extract_loginhash,
    extract_uid,
    is_captcha_response,
)
from .exceptions import CaptchaRequired, CheckinError, FourksjError, LoginError, NetworkError, SiteChangedError
from .models import LoginResult, SiteInspection

logger = logging.getLogger("fourksj.client")

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


@dataclass
class HttpResponse:
    status: int
    url: str
    text: str


def redact_url(url: str) -> str:
    """隐藏 URL 查询串里的签到/登录签名，避免日志泄露。"""
    return re.sub(r"(sign|formhash|token|loginhash)=([^&]+)", lambda m: f"{m.group(1)}=***", url)


class DiscuzClient:
    """一个实例对应一个账号的一次会话（独立 Cookie Jar）。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.cookies = CookieJar()
        handlers: list = [
            HTTPCookieProcessor(self.cookies),
            HTTPSHandler(context=self._ssl_context()),
        ]
        if settings.proxy:
            handlers.append(ProxyHandler({"http": settings.proxy, "https": settings.proxy}))
        else:
            # 不隐式读取系统/环境代理，需要代理时在 [site].proxy 或 FOURKSJ_PROXY 显式配置
            handlers.append(ProxyHandler({}))
        self.opener = build_opener(*handlers)
        self.uid: Optional[str] = None
        self.space_url: Optional[str] = None
        self._last_formhash: Optional[str] = None
        self.using_cookie = bool(settings.cookie.strip())
        if self.using_cookie:
            self._load_cookie_header(settings.cookie)

    def _load_cookie_header(self, cookie_header: str) -> None:
        """把浏览器复制的 Cookie 请求头加载进独立 CookieJar（不在日志中输出）。"""
        jar: SimpleCookie = SimpleCookie()
        jar.load(cookie_header)
        parsed = urlparse(self._base_url())
        host = parsed.hostname or ""
        if not host:
            raise SiteChangedError("base_url 缺少有效主机名，无法加载 Cookie")
        secure = parsed.scheme == "https"
        for name, morsel in jar.items():
            cookie = Cookie(
                version=0,
                name=name,
                value=morsel.value,
                port=None,
                port_specified=False,
                domain=host,
                domain_specified=False,
                domain_initial_dot=False,
                path="/",
                path_specified=True,
                secure=secure,
                expires=None,
                discard=True,
                comment=None,
                comment_url=None,
                rest={},
                rfc2109=False,
            )
            self.cookies.set_cookie(cookie)
        logger.debug("已加载 %s 个 Cookie（Cookie 会话模式）", len(jar))

    def _ssl_context(self) -> ssl.SSLContext:
        context = ssl.create_default_context()
        if not self.settings.verify_tls:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        return context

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
            "Accept-Language": "zh-CN,zh;q=0.9,zh-TW;q=0.8,en;q=0.5",
            "Connection": "keep-alive",
        }

    @staticmethod
    def _decode(raw: bytes, headers: Any) -> str:
        content_type = headers.get("Content-Type", "") if headers else ""
        charset_match = re.search(r"charset=([A-Za-z0-9_-]+)", content_type, re.IGNORECASE)
        charset = charset_match.group(1) if charset_match else ""
        if not charset:
            head = raw[:2048].decode("ascii", errors="ignore")
            meta = re.search(r"""<meta[^>]+charset\s*=\s*["']?([A-Za-z0-9_-]+)""", head, re.IGNORECASE)
            if meta:
                charset = meta.group(1)
        normalized = charset.lower()
        if normalized in ("gbk", "gb2312", "gb18030"):
            return raw.decode("gb18030", errors="replace")
        try:
            return raw.decode(charset or "utf-8")
        except (LookupError, UnicodeDecodeError):
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("gb18030", errors="replace")

    def _request(
        self,
        method: str,
        path: str,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        max_retries: Optional[int] = None,
    ) -> HttpResponse:
        url = self._url(path)
        request_headers = self._base_headers()
        if headers:
            request_headers.update(headers)

        body: Optional[bytes] = None
        if data is not None:
            body = urlencode(data, encoding="utf-8").encode("utf-8")
            request_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")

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
                        raise NetworkError(f"响应体超过限制（{MAX_RESPONSE_BYTES} 字节）：{redact_url(url)}")
                    encoding = str(response.headers.get("Content-Encoding", "")).lower()
                    if encoding == "gzip":
                        try:
                            raw = gzip.decompress(raw)
                        except OSError:
                            pass
                    text = self._decode(raw, response.headers)
                    return HttpResponse(status=getattr(response, "status", 200), url=response.geturl(), text=text)
            except HTTPError as exc:
                last_error = exc
                code = exc.code
                try:
                    exc.close()
                except Exception:  # pragma: no cover - 关闭错误响应失败可忽略
                    pass
                if code in RETRYABLE_STATUS and attempt < total_attempts - 1:
                    logger.warning("请求返回 HTTP %s，准备重试（%s/%s）：%s", code, attempt + 1, total_attempts - 1, redact_url(url))
                    continue
                raise NetworkError(f"HTTP {code}：{method.upper()} {redact_url(url)}") from exc
            except (URLError, TimeoutError, ConnectionError, OSError) as exc:
                last_error = exc
                if attempt < total_attempts - 1:
                    logger.warning("网络请求失败，准备重试（%s/%s）：%s", attempt + 1, total_attempts - 1, getattr(exc, "reason", exc))
                    continue
                reason = getattr(exc, "reason", exc)
                raise NetworkError(f"网络请求失败：{method.upper()} {redact_url(url)}：{reason}") from exc

        raise NetworkError(f"网络请求失败：{method.upper()} {redact_url(url)}：{last_error}")  # pragma: no cover

    def login(self, username: str, password: str) -> LoginResult:
        """登录并返回个人空间入口；配置了 FOURKSJ_COOKIE 时验证浏览器会话。"""
        if self.using_cookie:
            return self._login_with_cookie()
        login_page = self._request("GET", self.settings.login_path)
        if detect_parked_site(login_page.text):
            raise SiteChangedError("目标站点返回域名停放/跳转页，域名可能已更换或站点已关闭")

        formhash = extract_formhash_input(login_page.text)
        loginhash = extract_loginhash(login_page.text)
        if not formhash or not loginhash:
            if is_captcha_response(login_page.text):
                raise CaptchaRequired("登录页要求人机验证，本工具不会绕过；请在浏览器手动登录")
            raise SiteChangedError("登录页未找到 Discuz 的 formhash/loginhash，站点可能已更换程序或登录入口")

        separator = "&" if "?" in self.settings.login_path else "?"
        submit_path = (
            f"{self.settings.login_path}{separator}loginsubmit=yes"
            f"&loginhash={quote(loginhash, safe='')}&inajax=1"
        )
        headers = {
            "Referer": self._url(self.settings.login_path),
            "Origin": self._base_url(),
            "X-Requested-With": "XMLHttpRequest",
        }
        payload = {
            "formhash": formhash,
            "referer": self._base_url() + "/",
            "username": username,
            "password": password,
            "questionid": "0",
            "answer": "",
            "cookietime": "2592000",
        }
        response = self._request("POST", submit_path, data=payload, headers=headers)
        ok, message = classify_login_response(response.text)
        if not ok:
            if is_captcha_response(response.text):
                raise CaptchaRequired(message)
            raise LoginError(message)

        home = self._request("GET", self.settings.home_path, headers={"Referer": self._url(self.settings.login_path)})
        if detect_parked_site(home.text):
            raise SiteChangedError("登录后的首页返回域名停放/跳转页，域名可能已更换或站点已关闭")
        uid = extract_uid(home.text)
        if not uid:
            raise SiteChangedError("登录响应成功，但未能从首页获取用户 ID（discuz_uid），站点结构可能已变化")
        self.uid = uid
        self.space_url = self._url(f"/space-uid-{uid}.html")
        self._last_formhash = extract_formhash(home.text)
        logger.info("登录成功，UID=%s", uid)
        return LoginResult(uid=uid, space_url=self.space_url, message=message)

    def _login_with_cookie(self) -> LoginResult:
        """Cookie 会话模式：访问首页并确认 discuz_uid 有效。"""
        home = self._request("GET", self.settings.home_path)
        if detect_parked_site(home.text):
            raise SiteChangedError("目标站点返回域名停放/跳转页，域名可能已更换或站点已关闭")
        uid = extract_uid(home.text)
        if not uid or uid == "0":
            raise LoginError("Cookie 已失效或未登录（未找到有效 discuz_uid），请重新登录后在浏览器复制 Cookie 更新 FOURKSJ_COOKIE")
        self.uid = uid
        self.space_url = self._url(f"/space-uid-{uid}.html")
        logger.info("Cookie 会话有效，UID=%s", uid)
        return LoginResult(uid=uid, space_url=self.space_url, message="Cookie 登录有效")

    def get_coins(self, space_url: Optional[str] = None) -> Optional[int]:
        """读取个人空间页的 K 币余额；解析不到时返回 None（不视为致命错误）。"""
        target = space_url or self.space_url
        if not target:
            raise LoginError("尚未登录，无法读取 K 币余额")
        response = self._request("GET", target, headers={"Referer": self._url(self.settings.home_path)})
        return extract_coins(response.text)

    def checkin(self) -> Tuple[str, str]:
        """执行签到，返回 (status, message)，status 为 success/already/failed。"""
        if not self.uid:
            raise CheckinError("尚未登录，无法签到")
        page_headers = {"Referer": self.space_url or self._url(self.settings.home_path)}
        page = self._request("GET", self.settings.checkin_page_path, headers=page_headers)
        if detect_parked_site(page.text):
            raise SiteChangedError("签到页返回域名停放/跳转页，站点可能已更换域名")

        formhash = extract_formhash(page.text)
        if not formhash:
            if any(marker in page.text for marker in ("今日已签", "今天已签到", "已经签到", "已签到")):
                return "already", "今日已签到"
            if is_captcha_response(page.text):
                raise CaptchaRequired("签到页要求人机验证，本工具不会绕过")
            raise CheckinError("签到页未找到 formhash，签到插件可能已变更、关闭或需要重新登录")
        self._last_formhash = formhash

        path = self.settings.checkin_path.format(formhash=quote(formhash, safe=""))
        headers = {
            "Referer": self._url(self.settings.checkin_page_path),
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "*/*",
        }
        response = self._request("GET", path, headers=headers)
        if is_captcha_response(response.text):
            raise CaptchaRequired("签到要求人机验证，本工具不会绕过")
        return classify_checkin_response(response.text)

    def logout(self) -> bool:
        """尽力退出登录（失败不抛出异常）；Cookie 会话模式不退出以保留会话。"""
        if self.using_cookie:
            return False
        formhash = self._last_formhash
        if not formhash:
            return False
        try:
            path = self.settings.logout_path.format(formhash=quote(formhash, safe=""))
            self._request("GET", path, headers={"Referer": self._url(self.settings.checkin_page_path)}, max_retries=0)
            return True
        except FourksjError as exc:
            logger.debug("退出登录失败（忽略）：%s", exc)
            return False

    def inspect_site(self) -> SiteInspection:
        """`doctor`：探测首页与登录页，判断是否仍为可用的 Discuz 站点。"""
        result = SiteInspection(base_url=self._base_url())
        try:
            home = self._request("GET", self.settings.home_path, max_retries=0)
        except FourksjError as exc:
            result.message = f"首页无法访问：{exc}"
            return result

        result.reachable = True
        result.http_status = home.status
        result.final_url = home.url
        if detect_parked_site(home.text):
            result.parked = True
            result.message = "站点返回域名停放/跳转页，域名可能已更换、到期或被停放"
            return result

        try:
            login_page = self._request("GET", self.settings.login_path, max_retries=0)
        except FourksjError as exc:
            result.message = f"首页可访问，但登录页请求失败：{exc}"
            return result

        formhash = extract_formhash_input(login_page.text)
        loginhash = extract_loginhash(login_page.text)
        has_captcha = "updateseccode(" in login_page.text or "seccodeverify" in login_page.text
        if formhash and loginhash:
            result.discuz_login = True
            result.login_captcha = has_captcha
            if has_captcha:
                result.message = (
                    "检测到 Discuz 登录表单（formhash/loginhash），但登录页启用图片验证码："
                    "账号密码自动登录会被人机验证拦截，推荐使用 FOURKSJ_COOKIE 会话模式"
                )
            else:
                result.message = "检测到 Discuz 登录表单（formhash/loginhash），可以运行 run 子命令"
        elif detect_parked_site(login_page.text):
            result.parked = True
            result.message = "登录页返回域名停放/跳转页"
        elif is_captcha_response(login_page.text):
            result.message = "登录页要求人机验证（本工具不会绕过）"
        else:
            result.message = (
                "未找到 Discuz 登录表单（formhash/loginhash），站点可能已改用 WordPress 等其它程序，"
                "或域名已更换；本工具默认签到流程不适用于该站点"
            )
        return result