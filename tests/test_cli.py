import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fourksj.cli import main
from tests.helpers import MockDiscuzServer


def run_cli(arguments, env):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with patch.dict(os.environ, env, clear=True):
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = main(arguments)
            except SystemExit as exc:  # argparse --help / --version
                code = exc.code if isinstance(exc.code, int) else 1
    return code, stdout.getvalue(), stderr.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.server = MockDiscuzServer()
        self.env = {
            "FOURKSJ_BASE_URL": self.server.base_url,
            "FOURKSJ_USERNAME": "rider",
            "FOURKSJ_PASSWORD": "s3cret-pass",
            "FOURKSJ_RETRIES": "0",
            "FOURKSJ_ACCOUNT_DELAY": "0",
            "FOURKSJ_MODE": "checkin",
        }

    def tearDown(self):
        self.server.stop()

    def test_run_json_success(self):
        code, out, err = run_cli(["run", "--json", "--skip-notify"], self.env)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["version"], "2.4.0")
        self.assertEqual(payload["totals"]["success"], 1)
        self.assertEqual(payload["totals"]["delta"], 12)
        account = payload["accounts"][0]
        self.assertEqual(account["status"], "success")
        self.assertEqual(account["coins_before"], 100)
        self.assertEqual(account["coins_after"], 112)
        self.assertEqual(account["delta"], 12)
        self.assertNotIn("s3cret-pass", out + err)
        self.assertEqual(payload["accounts"][0]["username_masked"], "ri***r")

    def test_run_text_output(self):
        code, out, err = run_cli(["run", "--skip-notify"], self.env)
        self.assertEqual(code, 0, err)
        self.assertIn("签到成功", out)
        self.assertIn("获得 12 个K币", out)
        self.assertIn("汇总：成功 1，已签 0，失败 0，跳过 0，共获得 12 K币", out)

    def test_run_failure_returns_1(self):
        env = dict(self.env)
        env["FOURKSJ_PASSWORD"] = "wrong-pass"
        code, out, err = run_cli(["run", "--json", "--skip-notify"], env)
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["accounts"][0]["status"], "failed")
        self.assertIn("登录失败", payload["accounts"][0]["message"])
        self.assertNotIn("wrong-pass", out + err)

    def test_dry_run_returns_0_and_makes_no_requests(self):
        code, out, err = run_cli(["--dry-run", "--json"], self.env)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["accounts"][0]["status"], "skipped")
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["checkin_hits"], 0)

    def test_config_error_returns_2(self):
        code, out, err = run_cli(["run", "--config", "/nonexistent/config.toml"], {})
        self.assertEqual(code, 2)
        self.assertIn("配置错误", err)
        self.assertEqual(out, "")

    def test_doctor_discuz_ok(self):
        code, out, err = run_cli(["doctor"], self.env)
        self.assertEqual(code, 0, err)
        self.assertIn("Discuz 登录入口：可用", out)
        self.assertIn("域名停放：否", out)

    def test_doctor_parked_returns_3(self):
        self.server.state["parked"] = True
        code, out, err = run_cli(["doctor"], self.env)
        self.assertEqual(code, 3)
        self.assertIn("域名停放：是", out)
        self.assertIn("4ksj.com", out)

    def test_doctor_url_override(self):
        env = dict(self.env)
        env["FOURKSJ_BASE_URL"] = "https://www.4ksj.com"
        code, out, err = run_cli(["doctor", "--url", self.server.base_url], env)
        self.assertEqual(code, 0, err)
        self.assertIn(self.server.base_url, out)

    def test_init_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config.toml"
            code, out, err = run_cli(["init-config", "--output", str(target)], {})
            self.assertEqual(code, 0, err)
            self.assertTrue(target.is_file())
            self.assertIn("[site]", target.read_text(encoding="utf-8"))

            code2, out2, err2 = run_cli(["init-config", "--output", str(target)], {})
            self.assertEqual(code2, 2)
            self.assertIn("已存在", err2)

            code3, out3, err3 = run_cli(["init-config", "--output", str(target), "--force"], {})
            self.assertEqual(code3, 0, err3)

    def test_login_mode_default_and_json(self):
        env = {
            "FOURKSJ_BASE_URL": self.server.base_url,
            "FOURKSJ_COOKIE": "auth=1",
            "FOURKSJ_RETRIES": "0",
        }
        code, out, err = run_cli(["run", "--json", "--skip-notify"], env)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mode"], "login")
        self.assertEqual(payload["totals"]["logged_in"], 1)
        self.assertEqual(payload["accounts"][0]["status"], "logged_in")
        self.assertEqual(self.server.state["login_attempts"], 0)
        self.assertEqual(self.server.state["logout_hits"], 0)
        self.assertNotIn("auth=1", out + err)

    def test_login_mode_text_output_and_expired_cookie(self):
        env = {
            "FOURKSJ_BASE_URL": self.server.base_url,
            "FOURKSJ_COOKIE": "auth=expired",
            "FOURKSJ_RETRIES": "0",
        }
        code, out, err = run_cli(["run", "--skip-notify"], env)
        self.assertEqual(code, 1)
        self.assertIn("登录失败", out)
        self.assertIn("汇总：登录成功 0，失败 1，跳过 0", out)
        ok_env = {
            "FOURKSJ_BASE_URL": self.server.base_url,
            "FOURKSJ_COOKIE": "auth=1",
            "FOURKSJ_RETRIES": "0",
        }
        code, out, err = run_cli(["run", "--skip-notify"], ok_env)
        self.assertEqual(code, 0, err)
        self.assertIn("Cookie 登录有效", out)
        self.assertIn("汇总：登录成功 1，失败 0，跳过 0", out)

    def test_random_delay_skipped_on_dry_run_and_used_normally(self):
        env = dict(self.env)
        env["FOURKSJ_MODE"] = "login"
        env["FOURKSJ_COOKIE"] = "auth=1"
        with patch("fourksj.cli.time.sleep") as sleep_mock, patch("fourksj.cli.random.randint", return_value=321) as rand_mock:
            code, out, err = run_cli(["run", "--dry-run", "--random-delay", "600"], env)
            self.assertEqual(code, 0, err)
            sleep_mock.assert_not_called()
            code, out, err = run_cli(["run", "--skip-notify", "--random-delay", "600"], env)
            self.assertEqual(code, 0, err)
            rand_mock.assert_called_once_with(0, 600)
            sleep_mock.assert_called_once_with(321)
            self.assertIn("随机延迟 321 秒", err)

    def test_mode_override_option(self):
        env = dict(self.env)
        env.pop("FOURKSJ_MODE", None)
        env["FOURKSJ_COOKIE"] = "auth=1"
        code, out, err = run_cli(["run", "--mode", "login", "--json", "--skip-notify"], env)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["mode"], "login")

    def test_version(self):
        code, out, err = run_cli(["--version"], {})
        self.assertEqual(code, 0)
        self.assertIn("4ksj 2.4.0", out)


if __name__ == "__main__":
    unittest.main()