"""Discuz 页面解析与响应分类（纯函数，方便单元测试）。"""

import html as html_lib
import re
from typing import Optional, Tuple

_CAPTCHA_MARKERS = (
    "seccode",
    "验证码",
    "验证问答",
    "security_verify",
    "geetest",
    "人机验证",
    "请完成验证",
    "captcha",
)

_PARKED_MARKERS = (
    "parklogic",
    "router.parklogic",
    "this domain is for sale",
    "domain is for sale",
    "域名停放",
    "域名出售",
    "域名已过期",
    "buy this domain",
)


def is_captcha_response(text: str) -> bool:
    """判断页面/响应是否要求人机验证。"""
    low = (text or "").lower()
    return any(marker.lower() in low for marker in _CAPTCHA_MARKERS)


def detect_parked_site(text: str) -> bool:
    """判断是否返回域名停放/出售页（域名可能已更换或过期）。"""
    low = (text or "").lower()
    if any(marker in low for marker in _PARKED_MARKERS):
        return True
    # 停放页典型特征：只有跳转脚本，并引用 parklogic 路由器
    if "window.location.replace" in low and "parklogic" in low:
        return True
    return False


def extract_formhash_input(page: str) -> Optional[str]:
    """从登录页隐藏域提取 formhash（兼容属性顺序与单双引号）。"""
    patterns = (
        r"""<input\b[^>]*\bname\s*=\s*["']formhash["'][^>]*\bvalue\s*=\s*["']([^"']+)["']""",
        r"""<input\b[^>]*\bvalue\s*=\s*["']([^"']+)["'][^>]*\bname\s*=\s*["']formhash["']""",
    )
    for pattern in patterns:
        match = re.search(pattern, page or "", re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def extract_loginhash(page: str) -> Optional[str]:
    """从登录页提取 loginhash。"""
    match = re.search(r"loginhash=([A-Za-z0-9_-]+)", page or "")
    return match.group(1) if match else None


def extract_formhash(page: str) -> Optional[str]:
    """从已登录页面提取 formhash（优先隐藏域，其次退出登录链接）。"""
    hidden = extract_formhash_input(page)
    if hidden:
        return hidden
    match = re.search(r"action=logout(?:&amp;|&)formhash=([A-Za-z0-9_-]+)", page or "")
    if match:
        return match.group(1)
    return None


def extract_uid(page: str) -> Optional[str]:
    """从首页提取当前登录用户 ID。"""
    text = page or ""
    for pattern in (
        r"""discuz_uid\s*=\s*['"](\d+)['"]""",
        r"""space-uid-(\d+)\.html""",
        r"""uid=(\d+)""",
    ):
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def extract_coins(page: str) -> Optional[int]:
    """从个人空间页提取 K 币余额；支持千分位逗号与多种排版。"""
    text = page or ""
    patterns = (
        r"<em>\s*K币\s*</em>\s*([0-9][0-9,]*)\s*个",
        r"K币\s*</em>\s*([0-9][0-9,]*)",
        r"K币\s*[:：]\s*([0-9][0-9,]*)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                return int(match.group(1).replace(",", ""))
            except ValueError:
                continue
    return None


def strip_html(text: str) -> str:
    """去掉脚本/样式/标签、反转义实体并压缩空白。"""
    value = text or ""
    value = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", value, flags=re.IGNORECASE | re.DOTALL)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html_lib.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def classify_login_response(text: str) -> Tuple[bool, str]:
    """判断登录 POST 响应是否成功，返回 (是否成功, 说明)。"""
    raw = text or ""
    low = raw.lower()
    if "succeedmessage" in low or any(marker in raw for marker in ("欢迎您回来", "欢迎回来", "登录成功")):
        return True, "登录成功"

    if is_captcha_response(raw):
        return False, "站点要求人机验证（验证码/安全验证），本工具不会绕过；请在浏览器手动登录或停用该站点的验证"

    match = re.search(r"""errorhandle_\(\s*['"](.*?)['"]\s*,""", raw, re.DOTALL)
    if not match:
        match = re.search(
            r"""<div[^>]*class=["'][^"']*(?:alert_error|error)[^"']*["'][^>]*>(.*?)</div>""",
            raw,
            re.IGNORECASE | re.DOTALL,
        )
    if match:
        message = strip_html(match.group(1))
        if message:
            return False, message

    for hint in ("密码错误", "用户名或密码错误", "用户不存在", "账号已被冻结"):
        if hint in raw:
            return False, f"登录失败：{hint}"
    return False, "登录失败（未识别的响应，站点接口可能已变化）"


def classify_checkin_response(text: str) -> Tuple[str, str]:
    """判断签到接口响应，返回 (状态, 说明)，状态为 success/already/failed。"""
    raw = (text or "").strip()
    if is_captcha_response(raw):
        return "failed", "签到需要人机验证（本工具不会绕过）"
    if any(marker in raw for marker in ("今日已签", "今天已签到", "已经签到", "已签到")):
        return "already", "今日已签到"

    compact = re.sub(r"\s+", "", raw)
    if compact.lower() == "<root><![CDATA[]]></root>".lower() or "签到成功" in raw:
        return "success", "签到成功"
    if "成功" in raw and "K币" in raw:
        return "success", "签到成功"
    if any(marker in raw for marker in ("请先登录", "需要登录", "尚未登录")):
        return "failed", "签到失败：会话已失效，请重新登录"

    cleaned = strip_html(raw)
    if not cleaned:
        return "failed", "签到失败：响应为空，签到接口或参数可能已变更"
    return "failed", f"签到失败：未识别的响应：{cleaned[:80]}"