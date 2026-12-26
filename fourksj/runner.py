"""登录/签到编排：多账号、失败隔离、结果汇总与推送。"""

import logging
import time
from datetime import datetime, timezone
from typing import Callable, List, Optional

from .client import DiscuzClient
from .config import Account, NotifyConfig, Settings, mask_username
from .exceptions import (
    CaptchaRequired,
    CheckinError,
    FourksjError,
    LoginError,
    NetworkError,
    SiteChangedError,
)
from .models import CheckinOutcome, NotificationResult, RunReport
from .notifier import Notifier

logger = logging.getLogger("fourksj.runner")

LOGGED_IN = "logged_in"
SUCCESS = "success"
ALREADY = "already"
FAILED = "failed"
SKIPPED = "skipped"


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Runner:
    def __init__(
        self,
        settings: Settings,
        client_factory: Optional[Callable[[Settings], DiscuzClient]] = None,
        notifier_factory: Optional[Callable[[NotifyConfig], Notifier]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.client_factory = client_factory or DiscuzClient
        self.notifier_factory = notifier_factory or (lambda config: Notifier(config))
        self.sleep_fn = sleep_fn

    def run(self, dry_run: bool = False, skip_notify: bool = False) -> RunReport:
        report = RunReport(
            site=self.settings.base_url,
            mode=self.settings.mode,
            dry_run=dry_run,
            started_at=_now_iso(),
        )
        enabled_accounts = [account for account in self.settings.accounts if account.enabled]

        if dry_run:
            for account in enabled_accounts:
                report.accounts.append(
                    CheckinOutcome(
                        account=account.label(),
                        username_masked=mask_username(account.username),
                        status=SKIPPED,
                        message="dry-run：仅校验配置，未登录、未签到、未推送",
                    )
                )
            report.finished_at = _now_iso()
            logger.info("dry-run 完成：配置校验通过，模式=%s，共 %s 个启用账号", self.settings.mode, len(enabled_accounts))
            return report

        for index, account in enumerate(enabled_accounts):
            client = self.client_factory(self.settings)
            outcome = self._run_account(client, account)
            report.accounts.append(outcome)
            logger.info("%s", outcome.describe())
            if index < len(enabled_accounts) - 1 and self.settings.account_delay > 0:
                self.sleep_fn(self.settings.account_delay)

        if not skip_notify:
            title, content = self.build_message(report)
            notifier = self.notifier_factory(self.settings.notify)
            for item in notifier.send(title, content):
                report.notifications.append(item)
                if not item.ok:
                    logger.warning("通知推送失败（%s）：%s", item.service, item.detail)
                else:
                    logger.info("通知推送成功（%s）", item.service)
        report.finished_at = _now_iso()
        return report

    def _run_account(self, client: DiscuzClient, account: Account) -> CheckinOutcome:
        label = account.label()
        masked = mask_username(account.username)
        coins_before: Optional[int] = None
        coins_after: Optional[int] = None
        logged_in = False
        try:
            login = client.login(account.username, account.password)
            logged_in = True
            if self.settings.mode != "checkin":
                return CheckinOutcome(
                    account=label,
                    username_masked=masked,
                    status=LOGGED_IN,
                    message=f"{login.message}（每日登录，不签到）",
                )
            coins_before = client.get_coins(login.space_url)
            status, message = client.checkin()
            coins_after = client.get_coins(login.space_url)
            delta: Optional[int] = None
            if coins_before is not None and coins_after is not None:
                delta = coins_after - coins_before
            if status == SUCCESS:
                if delta is not None and delta > 0:
                    message = f"签到成功，本次获得 {delta} 个K币"
                elif delta == 0:
                    message = "签到成功，K币余额暂未变化（可能奖励延迟）"
            return CheckinOutcome(
                account=label,
                username_masked=masked,
                status=status,
                message=message,
                coins_before=coins_before,
                coins_after=coins_after,
                delta=delta,
            )
        except CaptchaRequired as exc:
            hint = "；4ksj.org 登录带图片验证码，可改用 FOURKSJ_COOKIE 会话模式" if self.settings.mode != "checkin" else ""
            return CheckinOutcome(label, masked, FAILED, f"需要人机验证：{exc}{hint}")
        except LoginError as exc:
            return CheckinOutcome(label, masked, FAILED, f"登录失败：{exc}")
        except CheckinError as exc:
            return CheckinOutcome(label, masked, FAILED, f"签到失败：{exc}")
        except SiteChangedError as exc:
            return CheckinOutcome(label, masked, FAILED, f"站点结构/域名异常：{exc}")
        except NetworkError as exc:
            return CheckinOutcome(label, masked, FAILED, f"网络请求失败：{exc}")
        except FourksjError as exc:
            return CheckinOutcome(label, masked, FAILED, str(exc))
        except Exception as exc:  # noqa: BLE001 - 单账号异常不应中断其它账号
            logger.exception("账号 %s 运行时出现未预期异常", label)
            return CheckinOutcome(label, masked, FAILED, f"未预期异常：{type(exc).__name__}: {exc}")
        finally:
            # Cookie 会话模式不能退出登录，否则会销毁用户浏览器里的登录态
            if logged_in and not getattr(client, "using_cookie", False):
                try:
                    client.logout()
                except Exception:  # noqa: BLE001 - 退出失败不影响结果
                    logger.debug("退出登录异常（忽略）", exc_info=True)

    @staticmethod
    def build_message(report: RunReport) -> tuple:
        """生成推送标题与正文。"""
        totals = report.totals()
        failed = totals["failed"]
        total_delta = totals["delta"]

        if report.mode == "login":
            logged_in = totals["logged_in"]
            if len(report.accounts) == 1:
                item = report.accounts[0]
                title = "4K世界每日登录：登录成功" if item.status == LOGGED_IN else "4K世界每日登录：失败"
            elif failed == 0:
                title = f"4K世界每日登录：{logged_in} 个账号完成"
            else:
                title = f"4K世界每日登录：成功 {logged_in} / 失败 {failed}"
        else:
            success = totals["success"]
            already = totals["already"]
            if len(report.accounts) == 1:
                item = report.accounts[0]
                if item.status == SUCCESS:
                    if item.delta is not None and item.delta > 0:
                        title = f"4K世界签到：获得 {item.delta} 个K币"
                    else:
                        title = "4K世界签到：签到成功"
                elif item.status == ALREADY:
                    title = "4K世界签到：今日已签"
                else:
                    title = "4K世界签到：失败"
            elif failed == 0:
                if total_delta > 0:
                    title = f"4K世界签到：{success + already} 个账号完成，共获得 {total_delta} 个K币"
                else:
                    title = f"4K世界签到：{success + already} 个账号完成"
            else:
                title = f"4K世界签到：成功 {success} / 已签 {already} / 失败 {failed}"

        lines: List[str] = []
        for item in report.accounts:
            lines.append(item.describe())
        lines.append(f"时间：{report.finished_at or _now_iso()}")
        return title, "\n".join(lines)