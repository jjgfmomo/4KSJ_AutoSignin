import unittest

from fourksj.client import DiscuzClient
from fourksj.config import Account, NotifyConfig, Settings
from fourksj.exceptions import CaptchaRequired, LoginError, SiteChangedError
from fourksj.models import NotificationResult
from fourksj.runner import Runner
from tests.helpers import MockDiscuzServer


def local_settings(base_url, **overrides):
    values = dict(
        base_url=base_url,
        mode="checkin",
        timeout=5,
        retries=0,
        backoff=0,
        account_delay=0,
        accounts=[Account("rider", "s3cret-pass", name="测试主号")],
        notify=NotifyConfig(serverchan_key="SCT-test"),
    )
    values.update(overrides)
    return Settings(**values)


class ClientIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = MockDiscuzServer()

    def tearDown(self):
        self.server.stop()

    def test_full_login_checkin_cycle(self):
        settings = local_settings(self.server.base_url, retries=1, backoff=0)
        client = DiscuzClient(settings)
        login = client.login("rider", "s3cret-pass")
        self.assertEqual(login.uid, "4242")
        self.assertTrue(login.space_url.endswith("/space-uid-4242.html"))
        self.assertEqual(client.get_coins(), 100)

        status, _message = client.checkin()
        self.assertEqual(status, "success")
        self.assertEqual(client.get_coins(), 112)
        self.assertTrue(client.logout())
        state = self.server.state
        self.assertTrue(state["checked"])
        self.assertEqual(state["login_attempts"], 1)
        self.assertEqual(state["checkin_hits"], 1)
        self.assertEqual(state["logout_hits"], 1)

    def test_second_checkin_returns_already(self):
        settings = local_settings(self.server.base_url)
        first = DiscuzClient(settings)
        first.login("rider", "s3cret-pass")
        self.assertEqual(first.checkin()[0], "success")
        first.logout()

        second = DiscuzClient(settings)
        second.login("rider", "s3cret-pass")
        before = second.get_coins()
        status, message = second.checkin()
        self.assertEqual(status, "already")
        self.assertIn("已签", message)
        self.assertEqual(second.get_coins(), before)

    def test_wrong_password_raises_login_error(self):
        client = DiscuzClient(local_settings(self.server.base_url))
        with self.assertRaises(LoginError) as ctx:
            client.login("rider", "wrong-password")
        self.assertIn("密码错误", str(ctx.exception))

    def test_captcha_login_raises_without_bypass(self):
        self.server.state["captcha_login"] = True
        client = DiscuzClient(local_settings(self.server.base_url))
        with self.assertRaises(CaptchaRequired) as ctx:
            client.login("rider", "s3cret-pass")
        self.assertIn("不会绕过", str(ctx.exception))

    def test_checkin_captcha_raises_captcha_required(self):
        self.server.state["checkin_captcha"] = True
        client = DiscuzClient(local_settings(self.server.base_url))
        client.login("rider", "s3cret-pass")
        with self.assertRaises(CaptchaRequired):
            client.checkin()

    def test_checkin_page_captcha_raises(self):
        self.server.state["checkin_page_captcha"] = True
        client = DiscuzClient(local_settings(self.server.base_url))
        client.login("rider", "s3cret-pass")
        with self.assertRaises(CaptchaRequired):
            client.checkin()

    def test_retry_on_503_then_success(self):
        self.server.state["home_fail_times"] = 2
        settings = local_settings(self.server.base_url, retries=2, backoff=0)
        client = DiscuzClient(settings)
        login = client.login("rider", "s3cret-pass")
        self.assertEqual(login.uid, "4242")

    def test_parked_site_detection_and_doctor(self):
        self.server.state["parked"] = True
        client = DiscuzClient(local_settings(self.server.base_url))
        with self.assertRaises(SiteChangedError) as ctx:
            client.login("rider", "s3cret-pass")
        self.assertIn("停放", str(ctx.exception))

        inspection = DiscuzClient(local_settings(self.server.base_url)).inspect_site()
        self.assertTrue(inspection.reachable)
        self.assertTrue(inspection.parked)
        self.assertFalse(inspection.discuz_login)
        self.assertIn("停放", inspection.message)

    def test_doctor_recognizes_discuz(self):
        inspection = DiscuzClient(local_settings(self.server.base_url)).inspect_site()
        self.assertTrue(inspection.reachable)
        self.assertFalse(inspection.parked)
        self.assertTrue(inspection.discuz_login)
        self.assertIn("Discuz", inspection.message)

    def test_doctor_recognizes_wordpress_like_site(self):
        self.server.state["wordpress"] = True
        inspection = DiscuzClient(local_settings(self.server.base_url)).inspect_site()
        self.assertTrue(inspection.reachable)
        self.assertFalse(inspection.discuz_login)
        self.assertIn("Discuz", inspection.message)

    def test_cookie_session_login_and_no_logout(self):
        settings = local_settings(
            self.server.base_url,
            mode="login",
            cookie="auth=1",
            accounts=[Account("", "", name="Cookie 会话")],
        )
        client = DiscuzClient(settings)
        self.assertTrue(client.using_cookie)
        login = client.login("", "")
        self.assertEqual(login.uid, "4242")
        self.assertIn("Cookie", login.message)
        self.assertFalse(client.logout())
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["logout_hits"], 0)

    def test_invalid_cookie_raises_login_error(self):
        settings = local_settings(
            self.server.base_url,
            mode="login",
            cookie="auth=invalid",
            accounts=[Account("", "", name="Cookie 会话")],
        )
        client = DiscuzClient(settings)
        with self.assertRaises(LoginError) as ctx:
            client.login("", "")
        self.assertIn("Cookie", str(ctx.exception))

    def test_login_mode_runner_with_real_client(self):
        settings = local_settings(self.server.base_url, mode="login", accounts=[Account("rider", "s3cret-pass", name="测试主号")])
        runner = Runner(settings, notifier_factory=lambda _cfg: None, sleep_fn=lambda _: None)
        report = runner.run(skip_notify=True)
        outcome = report.accounts[0]
        self.assertEqual(outcome.status, "logged_in")
        self.assertEqual(self.server.state["login_attempts"], 1)
        self.assertEqual(self.server.state["checkin_hits"], 0)
        self.assertEqual(self.server.state["logout_hits"], 1)

    def test_doctor_detects_login_captcha(self):
        self.server.state["login_page_captcha"] = True
        inspection = DiscuzClient(local_settings(self.server.base_url)).inspect_site()
        self.assertTrue(inspection.discuz_login)
        self.assertTrue(inspection.login_captcha)
        self.assertIn("FOURKSJ_COOKIE", inspection.message)

    def test_runner_end_to_end_with_real_client(self):
        class DummyNotifier:
            def __init__(self):
                self.sent = []

            def send(self, title, content):
                self.sent.append((title, content))
                return [NotificationResult("webhook", True, "HTTP 204")]

        notifier = DummyNotifier()
        settings = local_settings(self.server.base_url)
        runner = Runner(settings, notifier_factory=lambda _cfg: notifier, sleep_fn=lambda _: None)
        report = runner.run()
        outcome = report.accounts[0]
        self.assertEqual(outcome.status, "success")
        self.assertEqual(outcome.coins_before, 100)
        self.assertEqual(outcome.coins_after, 112)
        self.assertEqual(outcome.delta, 12)
        self.assertEqual(report.totals()["success"], 1)
        self.assertEqual(len(notifier.sent), 1)
        self.assertIn("获得 12 个K币", notifier.sent[0][0])
        self.assertNotIn("s3cret-pass", notifier.sent[0][1])
        self.assertNotIn("s3cret-pass", str(report.to_dict()))


if __name__ == "__main__":
    unittest.main()