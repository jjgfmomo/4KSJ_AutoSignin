"""消息推送：Server酱、PushPlus、通用 Webhook、自建 ntfy、自建 Bark。所有失败只记录不抛出。"""

import json
import logging
import ssl
from typing import Callable, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import NotifyConfig
from .models import NotificationResult

logger = logging.getLogger("fourksj.notifier")

# 注入点：测试时可替换为假的 HTTP 发送函数
RequestFn = Callable[[str, Optional[bytes], Dict[str, str], float], Tuple[int, bytes]]


def _truncate_utf8(text: str, max_bytes: int) -> str:
    """按 UTF-8 字节数截断文本（APNs 载荷上限 4096 字节），避免中文被截断成半个字符。"""
    if max_bytes <= 0:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    suffix = "…"
    limit = max_bytes - len(suffix.encode("utf-8"))
    if limit <= 0:
        return suffix.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
    cut = encoded[:limit].decode("utf-8", errors="ignore")
    return cut + suffix


def _default_request(url: str, data: Optional[bytes], headers: Dict[str, str], timeout: float) -> Tuple[int, bytes]:
    context = ssl.create_default_context()
    request = Request(url, data=data, headers=headers, method="POST")
    try:
        with urlopen(request, timeout=timeout, context=context) as response:
            return getattr(response, "status", 200), response.read()
    except HTTPError as exc:
        try:
            body = exc.read()
        except Exception:  # pragma: no cover - 读取错误响应体失败时降级
            body = b""
        finally:
            try:
                exc.close()
            except Exception:  # pragma: no cover
                pass
        return exc.code, body


class Notifier:
    def __init__(self, config: NotifyConfig, timeout: float = 10.0, request_fn: Optional[RequestFn] = None) -> None:
        self.config = config
        self.timeout = timeout
        self.request_fn: RequestFn = request_fn or _default_request

    def send(self, title: str, content: str) -> List[NotificationResult]:
        results: List[NotificationResult] = []
        if self.config.serverchan_key:
            results.append(self._send_serverchan(title, content))
        if self.config.pushplus_token:
            results.append(self._send_pushplus(title, content))
        if self.config.webhook_url:
            results.append(self._send_webhook(title, content))
        if self.config.ntfy_url and self.config.ntfy_topic:
            results.append(self._send_ntfy(title, content))
        if self.config.bark_url and self.config.bark_key:
            results.append(self._send_bark(title, content))
        return results

    def _safe_request(self, url: str, data: Optional[bytes], headers: Dict[str, str]) -> Tuple[int, bytes]:
        return self.request_fn(url, data, headers, self.timeout)

    def _send_serverchan(self, title: str, content: str) -> NotificationResult:
        key = self.config.serverchan_key.strip()
        host = "https://sctapi.ftqq.com" if "SCT" in key.upper() else "https://sc.ftqq.com"
        url = f"{host}/{key}.send"
        body = urlencode({"title": title, "desp": content.replace("\n", "\n\n")}).encode("utf-8")
        headers = {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}
        try:
            status, raw = self._safe_request(url, body, headers)
            data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
            ok = status // 100 == 2 and (data.get("code") == 0 or data.get("errno") == 0)
            detail = str(data.get("message") or data.get("msg") or f"HTTP {status}")
            if not ok and detail == "HTTP 200":
                detail = "返回内容不是成功状态"
            return NotificationResult("serverchan", ok, detail)
        except Exception as exc:  # noqa: BLE001 - 通知失败不影响主流程
            return NotificationResult("serverchan", False, f"推送异常：{exc}")

    def _send_pushplus(self, title: str, content: str) -> NotificationResult:
        url = "https://www.pushplus.plus/send"
        payload = json.dumps(
            {
                "token": self.config.pushplus_token.strip(),
                "title": title,
                "content": content,
                "template": "txt",
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        try:
            status, raw = self._safe_request(url, payload, headers)
            data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
            ok = status // 100 == 2 and data.get("code") in (0, 200)
            detail = str(data.get("msg") or data.get("message") or f"HTTP {status}")
            return NotificationResult("pushplus", ok, detail)
        except Exception as exc:  # noqa: BLE001
            return NotificationResult("pushplus", False, f"推送异常：{exc}")

    def _send_webhook(self, title: str, content: str) -> NotificationResult:
        payload = json.dumps({"title": title, "content": content}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        try:
            status, _ = self._safe_request(self.config.webhook_url, payload, headers)
            ok = 200 <= status < 300
            return NotificationResult("webhook", ok, f"HTTP {status}")
        except Exception as exc:  # noqa: BLE001
            return NotificationResult("webhook", False, f"推送异常：{exc}")

    def _send_bark(self, title: str, content: str) -> NotificationResult:
        """向自建 Bark Worker 推送（JSON POST /push，由 Worker 转 APNs 发到 iPhone）。"""
        url = self.config.bark_url.strip().rstrip("/") + "/push"
        payload_dict = {
            "device_key": self.config.bark_key.strip(),
            "title": _truncate_utf8(title, 300),
            # 给标题和 JSON 转义留余量，避免超过 APNs 4096 字节限制
            "body": _truncate_utf8(content, 2800),
        }
        group = self.config.bark_group.strip()
        if group:
            payload_dict["group"] = group
        payload = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            # Cloudflare 默认会拦截 Python-urllib 的 UA（error code: 1010），必须带正常 UA
            "User-Agent": "4KSJ-AutoSignin/2.4",
        }
        try:
            status, raw = self._safe_request(url, payload, headers)
            try:
                data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            ok = status // 100 == 2 and data.get("code") in (200, None)
            detail = str(data.get("message") or f"HTTP {status}")
            return NotificationResult("bark", ok, detail)
        except Exception as exc:  # noqa: BLE001
            return NotificationResult("bark", False, f"推送异常：{exc}")

    def _send_ntfy(self, title: str, content: str) -> NotificationResult:
        """向自建 ntfy 服务发布消息（JSON POST 到服务根地址，token 以 Bearer 头传递）。"""
        url = self.config.ntfy_url.strip()
        if not url.endswith("/"):
            url += "/"
        payload = json.dumps(
            {
                "topic": self.config.ntfy_topic.strip(),
                "title": title,
                "message": content,
                "priority": 3,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        token = self.config.ntfy_token.strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            status, raw = self._safe_request(url, payload, headers)
            try:
                data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
            except json.JSONDecodeError:
                data = {}
            ok = status // 100 == 2
            if not isinstance(data, dict):
                data = {}
            if ok:
                detail = str(data.get("id") or f"HTTP {status}")
            else:
                detail = str(data.get("error") or data.get("message") or f"HTTP {status}")
            return NotificationResult("ntfy", ok, detail)
        except Exception as exc:  # noqa: BLE001
            return NotificationResult("ntfy", False, f"推送异常：{exc}")
