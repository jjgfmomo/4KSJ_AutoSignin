import unittest

from fourksj.config import Account, NotifyConfig, Settings
from fourksj.exceptions import CaptchaRequired, CheckinError, LoginError, NetworkError, SiteChangedError
from fourksj.models import LoginResult, NotificationResult
from fourksj.runner import Runner


class FakeClient:
    """可编排行为的假客户端。"""

    def __init__(self, script, log):
        self.script = script
        self.log = log
        self.space_url = None
        self.uid = None
        self.checkin_calls = 0
        self.logout_calls = 0

    def login(self, username, password):
        self.log.append(("login", username))
        action = self.script.get(username, {})
        error = action.get("login_error")
        if error:
            raise error
        self.space_url = f"https://example.invalid/space-{username}.html"
        self.uid = "1"
        return LoginResult(uid=self.uid, space_url=self.space_url)

    def get_coins(self, space_url=None):
        action = self.script.get(self._current, {})
        values = action.get("coins", [100, 100])
        index = max(0, self.checkin_calls)
        return values[min(index, len(values) - 1)]

    def checkin(self):
        self._current = getattr(self, "_current", "")
        self.checkin_calls += 1
        action = self.script.get(self._current, {})
        if action.get("checkin_error"):
            raise action["checkin_error"]
        return action.get("checkin", ("success", "签到成功"))

    def logout(self):
        self.logout_calls += 1
        return True


class FakeNotifier:
    def __init__(self, results=None, error=None):
        self.messages = []
        self.results = results
        self.error = error

    def send(self, title, content):
        self.messages.append((title, content))
        if self.error:
            raise self.error
        if self.results is not None:
            return self.results
        return [NotificationResult("serverchan", True, "ok")]


def make_settings(accounts, mode="checkin", cookie=""):
    return Settings(
        base_url="https://example.invalid",
        mode=mode,
        cookie=cookie,
        timeout=2,
        retries=0,
        backoff=0,
        account_delay=0,
        accounts=accounts,
        notify=NotifyConfig(serverchan_key="SCT-test"),
    )


def make_runner(settings, script, notifier=None, log=None):
    log = log if log is not None else []
    created = []

    def factory(_settings):
        client = FakeClient(script, log)
        # 记录当前账号以便 get_coins/checkin 读取对应脚本
        original_login = client.login

        def login(username, password):
            client._current = username
            return original_login(username, password)

        client.login = login
        created.append(client)
        return client

    notifier_obj = notifier or FakeNotifier()
    runner = Runner(settings, client_factory=factory, notifier_factory=lambda _cfg: notifier_obj, sleep_fn=lambda _: None)
    return runner, notifier_obj, created, log


class RunnerTests(unittest.TestCase):
    def test_success_delta_and_notification(self):
        settings = make_settings([Account("alice", "pw", name="主号")])
        script = {"alice": {"coins": [100, 112], "checkin": ("success", "签到成功")}}
        runner, notifier, clients, log = make_runner(settings, script)
        report = runner.run()
        outcome = report.accounts[0]
        self.assertEqual(outcome.status, "success")
        self.assertEqual(outcome.coins_before, 100)
        self.assertEqual(outcome.coins_after, 112)
        self.assertEqual(outcome.delta, 12)
        self.assertIn("获得 12 个K币", outcome.message)
        self.assertEqual(report.totals()["success"], 1)
        self.assertEqual(report.totals()["delta"], 12)
        self.assertEqual(len(notifier.messages), 1)
        title, content = notifier.messages[0]
        self.assertIn("获得 12 个K币", title)
        self.assertIn("本次 +12 K币", content)
        self.assertIn("累计 112 个", content)
        self.assertEqual(len(report.notifications), 1)
        self.assertTrue(report.notifications[0].ok)
        self.assertEqual(clients[0].logout_calls, 1)
        self.assertEqual(len(log), 1)

    def test_already_signed(self):
        settings = make_settings([Account("alice", "pw")])
        script = {"alice": {"coins": [50, 50], "checkin": ("already", "今日已签到")}}
        runner, notifier, _, _ = make_runner(settings, script)
        report = runner.run()
        self.assertEqual(report.accounts[0].status, "already")
        self.assertEqual(report.accounts[0].delta, 0)
        self.assertEqual(notifier.messages[0][0], "4K世界签到：今日已签")

    def test_dry_run_makes_no_clients_and_no_notifications(self):
        settings = make_settings([Account("alice", "pw"), Account("bob", "pw2")])

        def factory(_settings):
            raise AssertionError("dry-run 不应创建客户端")

        notifier = FakeNotifier()
        runner = Runner(settings, client_factory=factory, notifier_factory=lambda _c: notifier, sleep_fn=lambda _: None)
        report = runner.run(dry_run=True)
        self.assertTrue(report.dry_run)
        self.assertEqual([item.status for item in report.accounts], ["skipped", "skipped"])
        self.assertEqual(notifier.messages, [])
        self.assertEqual(report.totals()["skipped"], 2)
        self.assertNotIn("pw", str(report.to_dict()))

    def test_multi_account_failure_isolated_and_notified(self):
        settings = make_settings([
            Account("alice", "pw", name="甲"),
            Account("bob", "pw2", name="乙"),
            Account("carol", "pw3", name="丙"),
        ])
        script = {
            "alice": {"login_error": LoginError("密码错误")},
            "bob": {"coins": [10, 20]},
            "carol": {"checkin_error": NetworkError("超时")},
        }
        runner, notifier, clients, _ = make_runner(settings, script)
        report = runner.run()
        by_name = {item.account: item for item in report.accounts}
        self.assertEqual(by_name["甲"].status, "failed")
        self.assertIn("登录失败", by_name["甲"].message)
        self.assertEqual(by_name["乙"].status, "success")
        self.assertEqual(by_name["乙"].delta, 10)
        self.assertEqual(by_name["丙"].status, "failed")
        self.assertIn("网络请求失败", by_name["丙"].message)
        self.assertEqual(report.totals()["failed"], 2)
        self.assertEqual(report.totals()["success"], 1)
        title, content = notifier.messages[0]
        self.assertIn("成功 1 / 已签 0 / 失败 2", title)
        self.assertIn("甲", content)
        self.assertIn("乙", content)
        # 失败的登录不会调用 logout；登录成功但签到失败会调用 logout
        self.assertEqual(clients[0].logout_calls, 0)
        self.assertEqual(clients[1].logout_calls, 1)
        self.assertEqual(clients[2].logout_calls, 1)

    def test_captcha_and_unexpected_exception_are_reported(self):
        settings = make_settings([Account("alice", "pw", name="甲"), Account("bob", "pw2", name="乙")])
        script = {
            "alice": {"login_error": CaptchaRequired("站点要求人机验证（验证码/安全验证），本工具不会绕过")},
            "bob": {"login_error": RuntimeError("boom")},
        }
        runner, _, _, _ = make_runner(settings, script)
        report = runner.run(skip_notify=True)
        self.assertEqual(report.accounts[0].status, "failed")
        self.assertIn("人机验证", report.accounts[0].message)
        self.assertEqual(report.accounts[1].status, "failed")
        self.assertIn("RuntimeError", report.accounts[1].message)
        self.assertEqual(report.notifications, [])

    def test_site_changed_and_missing_coins(self):
        settings = make_settings([Account("alice", "pw"), Account("bob", "pw2")])
        script = {
            "alice": {"login_error": SiteChangedError("站点已更换")},
            "bob": {"coins": [None, None], "checkin": ("success", "签到成功")},
        }
        runner, notifier, _, _ = make_runner(settings, script)
        report = runner.run()
        self.assertEqual(report.accounts[0].status, "failed")
        self.assertIn("站点结构/域名异常", report.accounts[0].message)
        self.assertEqual(report.accounts[1].status, "success")
        self.assertIsNone(report.accounts[1].delta)
        title, _ = notifier.messages[0]
        self.assertIn("成功 1 / 已签 0 / 失败 1", title)

    def test_checkin_error_logout_still_called(self):
        settings = make_settings([Account("alice", "pw")])
        script = {"alice": {"checkin_error": CheckinError("未找到 formhash")}}
        runner, _, clients, _ = make_runner(settings, script)
        report = runner.run(skip_notify=True)
        self.assertEqual(report.accounts[0].status, "failed")
        self.assertIn("签到失败", report.accounts[0].message)
        self.assertEqual(clients[0].logout_calls, 1)

    def test_notifier_failure_does_not_break_report(self):
        settings = make_settings([Account("alice", "pw")])
        script = {"alice": {"coins": [0, 5]}}
        notifier = FakeNotifier(results=[NotificationResult("serverchan", False, "推送异常：boom")])
        runner, _, _, _ = make_runner(settings, script, notifier=notifier)
        report = runner.run()
        self.assertEqual(report.accounts[0].status, "success")
        self.assertFalse(report.notifications[0].ok)
        self.assertEqual(report.totals()["success"], 1)

    def test_no_delta_single_success_title(self):
        settings = make_settings([Account("alice", "pw")])
        script = {"alice": {"coins": [None, None], "checkin": ("success", "签到成功")}}
        runner, notifier, _, _ = make_runner(settings, script)
        report = runner.run()
        self.assertEqual(notifier.messages[0][0], "4K世界签到：签到成功")
        self.assertEqual(report.accounts[0].status, "success")

    def test_zero_delta_success_message(self):
        settings = make_settings([Account("alice", "pw")])
        script = {"alice": {"coins": [100, 100], "checkin": ("success", "签到成功")}}
        runner, _, _, _ = make_runner(settings, script)
        report = runner.run(skip_notify=True)
        self.assertIn("暂未变化", report.accounts[0].message)

    def test_login_mode_only_logs_in_no_checkin_or_coins(self):
        settings = make_settings([Account("alice", "pw", name="主号")], mode="login")
        runner, notifier, clients, log = make_runner(settings, {"alice": {}})
        report = runner.run()
        outcome = report.accounts[0]
        self.assertEqual(report.mode, "login")
        self.assertEqual(outcome.status, "logged_in")
        self.assertEqual(outcome.status_label(), "登录成功")
        self.assertIn("每日登录", outcome.message)
        self.assertEqual(outcome.coins_before, None)
        self.assertEqual(clients[0].checkin_calls, 0)
        self.assertEqual(clients[0].logout_calls, 1)
        self.assertEqual(report.totals()["logged_in"], 1)
        self.assertEqual(len(notifier.messages), 1)
        self.assertEqual(notifier.messages[0][0], "4K世界每日登录：登录成功")
        self.assertIn("时间：", notifier.messages[0][1])

    def test_login_mode_failure_title_and_no_logout_on_login_failure(self):
        settings = make_settings([
            Account("alice", "pw", name="甲"),
            Account("bob", "pw2", name="乙"),
        ], mode="login")
        script = {
            "alice": {"login_error": LoginError("Cookie 已失效")},
            "bob": {},
        }
        runner, notifier, clients, _ = make_runner(settings, script)
        report = runner.run()
        self.assertEqual(report.accounts[0].status, "failed")
        self.assertEqual(report.accounts[1].status, "logged_in")
        self.assertEqual(report.totals()["logged_in"], 1)
        self.assertEqual(report.totals()["failed"], 1)
        self.assertEqual(notifier.messages[0][0], "4K世界每日登录：成功 1 / 失败 1")
        self.assertEqual(clients[0].logout_calls, 0)
        self.assertEqual(clients[1].logout_calls, 1)

    def test_login_mode_captcha_hint(self):
        settings = make_settings([Account("alice", "pw")], mode="login")
        script = {"alice": {"login_error": CaptchaRequired("验证码错误")}}
        runner, _, _, _ = make_runner(settings, script)
        report = runner.run(skip_notify=True)
        self.assertEqual(report.accounts[0].status, "failed")
        self.assertIn("FOURKSJ_COOKIE", report.accounts[0].message)

    def test_cookie_session_not_logged_out(self):
        class CookieClient(FakeClient):
            using_cookie = True
        settings = make_settings([Account("", "", name="Cookie 会话")], mode="login", cookie="auth=1")
        holder = {}
        def factory(_settings):
            client = CookieClient({}, [])
            holder["client"] = client
            return client
        runner = Runner(settings, client_factory=factory, notifier_factory=lambda _c: FakeNotifier(), sleep_fn=lambda _: None)
        report = runner.run(skip_notify=True)
        self.assertEqual(report.accounts[0].status, "logged_in")
        self.assertEqual(holder["client"].logout_calls, 0)


if __name__ == "__main__":
    unittest.main()