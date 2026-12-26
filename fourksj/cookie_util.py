"""把浏览器复制的 Cookie 请求头加载进标准库 CookieJar（供 Discuz / V2free 共用）。"""

from http.cookiejar import Cookie, CookieJar
from http.cookies import SimpleCookie
from urllib.parse import urlparse

from .exceptions import SiteChangedError


def normalize_cookie_header(cookie_header: str) -> str:
    """去掉可选的 'Cookie:' 前缀并压缩空白，不改变值。"""
    value = (cookie_header or "").strip()
    if value.lower().startswith("cookie:"):
        value = value.split(":", 1)[1].strip()
    return " ".join(value.split())


def load_cookie_header(cookie_header: str, jar: CookieJar, base_url: str) -> int:
    """解析 Cookie 请求头并写入 jar，返回写入的 Cookie 数量。"""
    normalized = normalize_cookie_header(cookie_header)
    if not normalized:
        return 0
    parsed_cookies: SimpleCookie = SimpleCookie()
    parsed_cookies.load(normalized)
    host = urlparse(base_url).hostname or ""
    if not host:
        raise SiteChangedError("base_url 缺少有效主机名，无法加载 Cookie")
    secure = urlparse(base_url).scheme == "https"
    count = 0
    for name, morsel in parsed_cookies.items():
        jar.set_cookie(
            Cookie(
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
        )
        count += 1
    return count
