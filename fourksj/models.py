"""数据结构与报告模型。"""

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from . import __version__


@dataclass
class LoginResult:
    uid: str
    space_url: str
    message: str = "登录成功"


@dataclass
class SiteInspection:
    """`doctor` 子命令的站点探测结果。"""

    base_url: str
    final_url: str = ""
    reachable: bool = False
    http_status: Optional[int] = None
    parked: bool = False
    discuz_login: bool = False
    login_captcha: bool = False
    message: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class CheckinOutcome:
    account: str
    username_masked: str
    status: str  # logged_in / success / already / failed / skipped
    message: str = ""
    coins_before: Optional[int] = None
    coins_after: Optional[int] = None
    delta: Optional[int] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def describe(self) -> str:
        """单行可读描述。"""
        parts = [f"[{self.account}] {self.status_label()}：{self.message}"]
        if self.delta is not None:
            parts.append(f"（本次 {self.delta:+d} K币，累计 {self.coins_after} 个）")
        elif self.coins_after is not None:
            parts.append(f"（累计 {self.coins_after} 个）")
        return "".join(parts)

    def status_label(self) -> str:
        return {
            "logged_in": "登录成功",
            "success": "签到成功",
            "already": "今日已签",
            "failed": "失败",
            "skipped": "已跳过",
        }.get(self.status, self.status)


@dataclass
class NotificationResult:
    service: str
    ok: bool
    detail: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class RunReport:
    site: str
    dry_run: bool
    started_at: str
    mode: str = "checkin"
    finished_at: str = ""
    accounts: List[CheckinOutcome] = field(default_factory=list)
    notifications: List[NotificationResult] = field(default_factory=list)

    def totals(self) -> Dict[str, int]:
        total = {"logged_in": 0, "success": 0, "already": 0, "failed": 0, "skipped": 0, "delta": 0}
        for item in self.accounts:
            if item.status in total:
                total[item.status] += 1
            if isinstance(item.delta, int):
                total["delta"] += item.delta
        return total

    def to_dict(self) -> Dict[str, object]:
        return {
            "version": __version__,
            "site": self.site,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "totals": self.totals(),
            "accounts": [item.to_dict() for item in self.accounts],
            "notifications": [item.to_dict() for item in self.notifications],
        }