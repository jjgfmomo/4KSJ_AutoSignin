import io
import json
import os
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fourksj.config import NotifyConfig
from fourksj.exceptions import CaptchaRequired, ConfigError, LoginError
from fourksj.models import NotificationResult
from fourksj.v2free import V2FreeClient, V2FreeRunner, V2FreeSettings, load_settings, main as v2free_main


LOGIN_PAGE = """<!doctype html><html><body>
<form id="loginForm"><input name="Email"><input name="Password"><button>确认登录</button></form>
</body></html>"""

USER_PAGE = """<!doctype html><html><body>
<h1>用户中心</h1><button hx-post="/user/checkin">签到</button>
</body></html>"""

CHALLENGE_PAGE = """<!doctype html><html><head><title>Just a moment...</title></head>
<body><div id="cf-browser-verification">Checking your browser before accessing v2free.org</div></body></html>"""

AUTH_COOKIE = "uid=12345; email=user%40example.com; key=keyhash; ip=iphash; expire_in=9999999999"


class MockV2FreeHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, body, headers=None, content_type="text/html; charset=utf-8"):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, payload, headers=None):
        return self._send(200, json.dumps(payload, ensure_ascii=False), headers=headers, content_type="application/json; charset=utf-8")

    def _redirect(self, location):
        return self._send(302, "", headers={"Location": location})

    def _has_auth(self):
        cookie = self.headers.get("Cookie", "")
        return "uid=12345" in cookie and "key=keyhash" in cookie

    def do_GET(self):
        state = self.server.state
        parsed = urlparse(self.path)
        if parsed.path == "/auth/login":
            if state["challenge_login"]:
                return self._send(403, CHALLENGE_PAGE)
            return self._send(200, LOGIN_PAGE)
        if parsed.path == "/user":
            state["user_hits"] += 1
            if state["challenge_user"]:
                return self._send(403, CHALLENGE_PAGE)
            if self._has_auth():
                return self._send(200, USER_PAGE)
            return self._redirect("/auth/login")
        return self._send(404, "not found")

    def do_POST(self):
        state = self.server.state
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        if parsed.path == "/auth/login":
            if state["challenge_login"]:
                return self._send(403, CHALLENGE_PAGE)
            state["login_attempts"] += 1
            form = parse_qs(body)
            state["last_login_form"] = form
            if state["login_captcha"]:
                return self._json({"ret": 0, "msg": "系统无法接受你的验证结果，请刷新页面后重试。"})
            if state["mfa"]:
                return self._json({"ret": 1, "msg": "请完成二步认证"}, headers={"HX-Redirect": "/auth/mfa"})
            email = form.get("email", [""])[0]
            password = form.get("passwd", form.get("password", [""]))[0]
            if email == state["email"] and password == state["password"] and form.get("agree", [""])[0] == "1":
                cookies = [
                    "uid=12345; Path=/",
                    "email=user%40example.com; Path=/",
                    "key=keyhash; Path=/",
                    "ip=iphash; Path=/",
                    "expire_in=9999999999; Path=/",
                ]
                payload = json.dumps({"ret": 1, "msg": "登录成功"}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                for cookie in cookies:
                    self.send_header("Set-Cookie", cookie)
                self.send_header("HX-Redirect", "/user")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            return self._json({"ret": 0, "msg": "邮箱或者密码错误"})

        if parsed.path == "/user/checkin":
            state["checkin_posts"] += 1
            if state["challenge_checkin"]:
                return self._send(403, CHALLENGE_PAGE)
            if not self._has_auth():
                return self._redirect("/auth/login")
            state["checkin_hits"] += 1
            if state["checkin_captcha"]:
                return self._json({"ret": 0, "msg": "系统无法接受你的验证结果，请刷新页面后重试。"})
            if state["checked"]:
                return self._json({"ret": 0, "msg": "暂时还不能签到"})
            state["checked"] = True
            return self._json({"ret": 1, "msg": state["reward_msg"], "data": {"last-checkin-time": "2026-12-26 14:00:00"}})
        return self._send(404, "not found")


class MockV2FreeServer:
    def __init__(self, **overrides):
        self.state = {
            "email": "user@example.com",
            "password": "secret-pass",
            "checked": False,
            "reward_msg": "获得了 1024MB 流量",
            "login_captcha": False,
            "mfa": False,
            "challenge_login": False,
            "challenge_user": False,
            "challenge_checkin": False,
            "checkin_captcha": False,
            "login_attempts": 0,
            "user_hits": 0,
            "checkin_posts": 0,
            "checkin_hits": 0,
            "last_login_form": {},
        }
        self.state.update(overrides)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockV2FreeHandler)
        self.httpd.state = self.state
        self.thread = threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.02), daemon=True)
        self.thread.start()

    @property
    def base_url(self):
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def send(self, title, content):
        self.messages.append((title, content))
        return [NotificationResult("serverchan", True, "ok")]


def make_settings(base_url, **overrides):
    values = dict(
        base_url=base_url,
        email="user@example.com",
        password="secret-pass",
        timeout=5,
        retries=0,
        backoff=0,
        verify_tls=True,
        notify=NotifyConfig(serverchan_key="SCT-test"),
    )
    values.update(overrides)
    return V2FreeSettings(**values)


class V2FreeClientTests(unittest.TestCase):
    def setUp(self):
        self.server = MockV2FreeServer()

    def tearDown(self):
        self.server.stop()

    def test_password_login_and_checkin(self):
        client = V2FreeClient(make_settings(self.server.base_url))
        self.assertEqual(client.login("user@example.com", "secret-pass"), "登录成功")
        status, message = client.checkin()
        self.assertEqual(status, "success")
        self.assertIn("1024MB", message)
        state = self.server.state
        self.assertEqual(state["login_attempts"], 1)
        self.assertEqual(state["checkin_hits"], 1)
        self.assertEqual(state["last_login_form"]["agree"], ["1"])
        self.assertEqual(state["last_login_form"]["remember_me"], ["on"])
        self.assertEqual(state["last_login_form"]["passwd"], ["secret-pass"])

    def test_second_checkin_returns_already(self):
        first = V2FreeClient(make_settings(self.server.base_url))
        first.login("user@example.com", "secret-pass")
        self.assertEqual(first.checkin()[0], "success")

        second = V2FreeClient(make_settings(self.server.base_url))
        second.login("user@example.com", "secret-pass")
        status, message = second.checkin()
        self.assertEqual(status, "already")
        self.assertIn("暂时还不能签到", message)

    def test_cookie_mode_valid_without_login_post(self):
        client = V2FreeClient(make_settings(self.server.base_url, email="", password="", cookie=AUTH_COOKIE))
        self.assertTrue(client.using_cookie)
        self.assertEqual(client.login("", ""), "Cookie 登录有效")
        status, message = client.checkin()
        self.assertEqual(status, "success")
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["user_hits"], 1)
        self.assertEqual(self.server.state["checkin_hits"], 1)

    def test_incomplete_cookie_reports_missing_names(self):
        client = V2FreeClient(make_settings(self.server.base_url, email="", password="", cookie="ip=x; expire_in=9999999999"))
        with self.assertRaises(LoginError) as ctx:
            client.login("", "")
        self.assertIn("缺少关键 Cookie", str(ctx.exception))
        self.assertIn("uid", str(ctx.exception))
        self.assertIn("key", str(ctx.exception))
        self.assertEqual(self.server.state["login_attempts"], 0)

    def test_invalid_cookie_raises_login_error(self):
        client = V2FreeClient(make_settings(self.server.base_url, email="", password="", cookie="uid=1; email=a; key=wrong; ip=x"))
        with self.assertRaises(LoginError) as ctx:
            client.login("", "")
        self.assertIn("/auth/login", str(ctx.exception))

    def test_wrong_password_raises_login_error(self):
        client = V2FreeClient(make_settings(self.server.base_url))
        with self.assertRaises(LoginError) as ctx:
            client.login("user@example.com", "wrong-pass")
        self.assertIn("邮箱或者密码错误", str(ctx.exception))

    def test_mfa_detected(self):
        self.server.state["mfa"] = True
        client = V2FreeClient(make_settings(self.server.base_url))
        with self.assertRaises(LoginError) as ctx:
            client.login("user@example.com", "secret-pass")
        self.assertIn("两步验证", str(ctx.exception))
        self.assertIn("V2FREE_COOKIE", str(ctx.exception))

    def test_login_captcha_raises_captcha_required(self):
        self.server.state["login_captcha"] = True
        client = V2FreeClient(make_settings(self.server.base_url))
        with self.assertRaises(CaptchaRequired) as ctx:
            client.login("user@example.com", "secret-pass")
        self.assertIn("人机验证", str(ctx.exception))

    def test_checkin_captcha_raises_captcha_required(self):
        self.server.state["checkin_captcha"] = True
        client = V2FreeClient(make_settings(self.server.base_url))
        client.login("user@example.com", "secret-pass")
        with self.assertRaises(CaptchaRequired):
            client.checkin()

    def test_cloudflare_challenge_login_raises_captcha(self):
        self.server.state["challenge_login"] = True
        client = V2FreeClient(make_settings(self.server.base_url))
        with self.assertRaises(CaptchaRequired) as ctx:
            client.login("user@example.com", "secret-pass")
        self.assertIn("Cloudflare", str(ctx.exception))

    def test_cloudflare_challenge_checkin_raises_captcha(self):
        self.server.state["challenge_checkin"] = True
        client = V2FreeClient(make_settings(self.server.base_url))
        client.login("user@example.com", "secret-pass")
        with self.assertRaises(CaptchaRequired) as ctx:
            client.checkin()
        self.assertIn("Cloudflare", str(ctx.exception))

    def test_redirect_checkin_after_session_loss_raises_login_error(self):
        client = V2FreeClient(make_settings(self.server.base_url))
        client.login("user@example.com", "secret-pass")
        self.server.state["checked"] = False
        # 模拟服务端会话失效：清空客户端 CookieJar
        client.cookies.clear()
        with self.assertRaises(LoginError) as ctx:
            client.checkin()
        self.assertIn("登录态已失效", str(ctx.exception))


class V2FreeRunnerTests(unittest.TestCase):
    def setUp(self):
        self.server = MockV2FreeServer()

    def tearDown(self):
        self.server.stop()

    def test_runner_success_and_notification_without_secrets(self):
        settings = make_settings(self.server.base_url)
        notifier = FakeNotifier()
        runner = V2FreeRunner(settings, notifier_factory=lambda _c: notifier)
        report = runner.run()
        self.assertEqual(report["service"], "v2free")
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["auth_mode"], "password")
        self.assertIn("1024MB", report["message"])
        self.assertEqual(len(notifier.messages), 1)
        title, content = notifier.messages[0]
        self.assertEqual(title, "V2FREE 每日签到：获得了 1024MB 流量")
        self.assertNotIn("secret-pass", content)
        self.assertNotIn("secret-pass", json.dumps(report, ensure_ascii=False))
        self.assertEqual(report["notifications"][0]["ok"], True)

    def test_runner_already_then_expired_cookie_titles(self):
        self.server.state["checked"] = True
        notifier = FakeNotifier()
        runner = V2FreeRunner(make_settings(self.server.base_url), notifier_factory=lambda _c: notifier)
        report = runner.run()
        self.assertEqual(report["status"], "already")
        self.assertEqual(notifier.messages[0][0], "V2FREE 每日签到：今日已签")

        secret_cookie = "uid=1; email=a; key=wrong; ip=x; expire_in=9999999999"
        notifier2 = FakeNotifier()
        runner2 = V2FreeRunner(
            make_settings(self.server.base_url, email="", password="", cookie=secret_cookie),
            notifier_factory=lambda _c: notifier2,
        )
        report2 = runner2.run()
        self.assertEqual(report2["status"], "failed")
        self.assertIn("登录失败", report2["message"])
        self.assertEqual(notifier2.messages[0][0], "V2FREE 每日签到：失败")
        self.assertNotIn("wrong", notifier2.messages[0][1])
        self.assertNotIn("wrong", json.dumps(report2, ensure_ascii=False))

    def test_runner_dry_run_makes_no_requests(self):
        runner = V2FreeRunner(make_settings(self.server.base_url), notifier_factory=lambda _c: FakeNotifier())
        report = runner.run(dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["status"], "skipped")
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["user_hits"], 0)
        self.assertEqual(self.server.state["checkin_posts"], 0)
        self.assertEqual(report["notifications"], [])

    def test_runner_skip_notify(self):
        runner = V2FreeRunner(make_settings(self.server.base_url), notifier_factory=lambda _c: FakeNotifier())
        report = runner.run(skip_notify=True)
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["notifications"], [])


class V2FreeConfigAndCliTests(unittest.TestCase):
    def setUp(self):
        self.server = MockV2FreeServer()
        self.base_env = {
            "V2FREE_BASE_URL": self.server.base_url,
            "V2FREE_EMAIL": "user@example.com",
            "V2FREE_PASSWORD": "secret-pass",
            "V2FREE_RETRIES": "0",
            "V2FREE_BACKOFF": "0",
        }

    def tearDown(self):
        self.server.stop()

    def run_cli(self, arguments, env):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.dict(os.environ, env, clear=True):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                try:
                    code = v2free_main(arguments)
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 1
        return code, stdout.getvalue(), stderr.getvalue()

    def test_load_settings_validation(self):
        with self.assertRaises(ConfigError) as ctx:
            load_settings(env={})
        self.assertIn("V2FREE_EMAIL", str(ctx.exception))
        with self.assertRaises(ConfigError):
            load_settings(env={"V2FREE_EMAIL": "only@example.com"})
        settings = load_settings(env={"V2FREE_COOKIE": "Cookie: uid=1; key=k", "V2FREE_EMAIL": "", "V2FREE_PASSWORD": ""})
        self.assertEqual(settings.auth_mode(), "cookie")
        self.assertEqual(settings.cookie, "uid=1; key=k")
        public = str(settings.public_dict())
        self.assertNotIn("key=k", public)
        self.assertNotIn("uid=1", public)
        self.assertEqual(settings.public_dict()["auth_mode"], "cookie")

    def test_load_settings_notify_fallback_and_public_view(self):
        env = dict(self.base_env)
        env.update({"FOURKSJ_SERVERCHAN_KEY": "SCT-fallback", "V2FREE_WEBHOOK_URL": "https://hook.example/x"})
        settings = load_settings(env=env)
        self.assertEqual(settings.notify.serverchan_key, "SCT-fallback")
        self.assertEqual(settings.notify.webhook_url, "https://hook.example/x")
        public = json.dumps(settings.public_dict(), ensure_ascii=False)
        self.assertNotIn("secret-pass", public)
        self.assertNotIn("user@example.com", public)

    def test_load_settings_ntfy_env_and_validation(self):
        env = dict(self.base_env)
        env.update({
            "V2FREE_NTFY_URL": "https://push.example.com",
            "V2FREE_NTFY_TOPIC": "4ksj-push",
            "V2FREE_NTFY_TOKEN": "tk_secret",
        })
        settings = load_settings(env=env)
        self.assertIn("ntfy", settings.notify.enabled_services())
        self.assertEqual(settings.notify.ntfy_url, "https://push.example.com")
        self.assertEqual(settings.notify.ntfy_topic, "4ksj-push")
        public = json.dumps(settings.public_dict(), ensure_ascii=False)
        self.assertNotIn("tk_secret", public)

        # 回退 FOURKSJ_NTFY_*，且 V2FREE_* 优先
        env2 = dict(self.base_env)
        env2.update({"FOURKSJ_NTFY_URL": "https://fallback.example.com", "FOURKSJ_NTFY_TOPIC": "fallback"})
        settings2 = load_settings(env=env2)
        self.assertEqual(settings2.notify.ntfy_url, "https://fallback.example.com")
        self.assertEqual(settings2.notify.ntfy_topic, "fallback")

        env3 = dict(self.base_env, V2FREE_NTFY_URL="https://push.example.com")
        with self.assertRaises(ConfigError):
            load_settings(env=env3)

    def test_load_settings_bark_env_fallback_and_validation(self):
        env = dict(self.base_env)
        env.update({
            "V2FREE_BARK_URL": "https://bark.example.com",
            "V2FREE_BARK_KEY": "deviceKey123",
            "V2FREE_BARK_GROUP": "V2FREE",
        })
        settings = load_settings(env=env)
        self.assertIn("bark", settings.notify.enabled_services())
        self.assertEqual(settings.notify.bark_url, "https://bark.example.com")
        self.assertEqual(settings.notify.bark_key, "deviceKey123")
        self.assertEqual(settings.notify.bark_group, "V2FREE")
        public = json.dumps(settings.public_dict(), ensure_ascii=False)
        self.assertNotIn("deviceKey123", public)

        # 回退 FOURKSJ_BARK_*，且 V2FREE_* 优先
        env2 = dict(self.base_env)
        env2.update({"FOURKSJ_BARK_URL": "https://fallback-bark.example.com", "FOURKSJ_BARK_KEY": "sharedKey"})
        settings2 = load_settings(env=env2)
        self.assertEqual(settings2.notify.bark_url, "https://fallback-bark.example.com")
        self.assertEqual(settings2.notify.bark_key, "sharedKey")
        self.assertEqual(settings2.notify.bark_group, "4KSJ")

        env3 = dict(self.base_env, V2FREE_BARK_URL="https://bark.example.com")
        with self.assertRaises(ConfigError):
            load_settings(env=env3)

    def test_cli_json_success_and_version(self):
        code, out, err = self.run_cli(["--json", "--skip-notify"], self.base_env)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["service"], "v2free")
        self.assertEqual(payload["version"], "2.4.0")
        self.assertEqual(payload["status"], "success")
        self.assertNotIn("secret-pass", out + err)

        code, out, err = self.run_cli(["--version"], {})
        self.assertEqual(code, 0)
        self.assertIn("v2free 2.4.0", out)

    def test_cli_text_output_and_failure_exit_1(self):
        code, out, err = self.run_cli(["--skip-notify"], self.base_env)
        self.assertEqual(code, 0, err)
        self.assertIn("签到成功", out)
        self.assertIn("获得了 1024MB 流量", out)

        env = dict(self.base_env, V2FREE_PASSWORD="wrong")
        code, out, err = self.run_cli(["--json", "--skip-notify"], env)
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "failed")
        self.assertIn("登录失败", payload["message"])
        self.assertNotIn("wrong", out + err)

    def test_cli_dry_run_and_config_error(self):
        code, out, err = self.run_cli(["--dry-run", "--json"], self.base_env)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["status"], "skipped")
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["checkin_posts"], 0)

        code, out, err = self.run_cli(["--dry-run"], {})
        self.assertEqual(code, 2)
        self.assertIn("配置错误", err)
        self.assertEqual(out, "")

    def test_cli_random_delay_skipped_on_dry_run(self):
        with patch("fourksj.v2free.time.sleep") as sleep_mock, patch("fourksj.v2free.random.randint", return_value=456) as rand_mock:
            code, out, err = self.run_cli(["--dry-run", "--random-delay", "900"], self.base_env)
            self.assertEqual(code, 0, err)
            sleep_mock.assert_not_called()
            code, out, err = self.run_cli(["--skip-notify", "--random-delay", "900"], self.base_env)
            self.assertEqual(code, 0, err)
            rand_mock.assert_called_once_with(0, 900)
            sleep_mock.assert_called_once_with(456)
            self.assertIn("随机延迟 456 秒", err)

    def test_cli_cookie_mode(self):
        env = {"V2FREE_BASE_URL": self.server.base_url, "V2FREE_COOKIE": AUTH_COOKIE, "V2FREE_RETRIES": "0"}
        code, out, err = self.run_cli(["--json", "--skip-notify"], env)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["auth_mode"], "cookie")
        self.assertEqual(payload["status"], "success")
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["checkin_hits"], 1)


if __name__ == "__main__":
    unittest.main()