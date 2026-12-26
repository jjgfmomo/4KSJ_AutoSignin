import os
import tempfile
import unittest
from pathlib import Path

from fourksj.config import (
    DEFAULT_CONFIG_TEMPLATE,
    load_settings,
    mask_username,
    write_example_config,
)
from fourksj.exceptions import ConfigError


class ConfigTests(unittest.TestCase):
    def test_env_only_single_account_defaults(self):
        env = {"FOURKSJ_USERNAME": "alice@example.com", "FOURKSJ_PASSWORD": "secret-pass"}
        settings = load_settings(env=env)
        self.assertEqual(settings.base_url, "https://www.4ksj.org")
        self.assertEqual(settings.mode, "login")
        self.assertEqual(settings.timeout, 15.0)
        self.assertEqual(settings.retries, 2)
        self.assertEqual(len(settings.accounts), 1)
        self.assertEqual(settings.accounts[0].username, "alice@example.com")
        self.assertEqual(settings.accounts[0].password, "secret-pass")
        self.assertIn("alice", "alice@example.com")
        # 安全视图不泄露密码
        self.assertNotIn("secret-pass", str(settings.public_dict()))
        self.assertNotIn("alice@example.com", str(settings.public_dict()))

    def test_missing_credentials_errors(self):
        with self.assertRaises(ConfigError) as ctx:
            load_settings(env={})
        self.assertIn("FOURKSJ_COOKIE", str(ctx.exception))
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_USERNAME": "only-user"})
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_PASSWORD": "only-pass"})

    def test_cookie_mode_ignores_missing_accounts_and_empty_credentials(self):
        env = {
            "FOURKSJ_COOKIE": "Cookie: fRU4_2132_saltkey=abc; fRU4_2132_auth=xyz",
            "FOURKSJ_USERNAME": "",
            "FOURKSJ_PASSWORD": "",
        }
        settings = load_settings(env=env)
        self.assertEqual(settings.mode, "login")
        self.assertTrue(settings.cookie.startswith("fRU4_2132_saltkey=abc"))
        self.assertEqual(len(settings.accounts), 1)
        self.assertEqual(settings.accounts[0].name, "Cookie 会话")
        public = str(settings.public_dict())
        self.assertEqual(settings.public_dict()["auth_mode"], "cookie")
        self.assertTrue(settings.public_dict()["cookie_enabled"])
        self.assertNotIn("xyz", public)
        self.assertNotIn("fRU4_2132", public)

    def test_cookie_mode_with_toml_and_credentials_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                """
[site]
mode = "checkin"
cookie = "auth=cookie-value"
[[accounts]]
username = "someone"
password = "old-password"
""",
                encoding="utf-8",
            )
            settings = load_settings(str(path), env={"FOURKSJ_USERNAME": "u", "FOURKSJ_PASSWORD": "p"})
            self.assertEqual(settings.mode, "checkin")
            self.assertEqual(settings.cookie, "auth=cookie-value")
            self.assertEqual([account.name for account in settings.accounts], ["Cookie 会话"])

    def test_invalid_mode_errors(self):
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_COOKIE": "auth=1", "FOURKSJ_MODE": "unknown"})

    def test_empty_workflow_credentials_ignored_when_cookie_set(self):
        # GitHub Actions 中未配置的 secret 会以空字符串注入
        env = {
            "FOURKSJ_COOKIE": "auth=1",
            "FOURKSJ_USERNAME": "",
            "FOURKSJ_PASSWORD": "",
            "FOURKSJ_USERNAME_2": "",
            "FOURKSJ_PASSWORD_2": "",
        }
        settings = load_settings(env=env)
        self.assertEqual(len(settings.accounts), 1)

    def test_numbered_env_accounts(self):
        env = {
            "FOURKSJ_USERNAME": "u1", "FOURKSJ_PASSWORD": "p1",
            "FOURKSJ_USERNAME_2": "u2", "FOURKSJ_PASSWORD_2": "p2",
            "FOURKSJ_USERNAME_3": "u1", "FOURKSJ_PASSWORD_3": "p3",  # 重复账号不追加
        }
        settings = load_settings(env=env)
        self.assertEqual([account.username for account in settings.accounts], ["u1", "u2"])
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_USERNAME": "u1", "FOURKSJ_PASSWORD": "p1", "FOURKSJ_USERNAME_2": "u2"})

    def test_toml_config_and_env_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                """
[site]
base_url = "https://forum.example.com/"
timeout = "8"
retries = 1
backoff = 0.1
account_delay = 0
verify_tls = false

[notify]
serverchan_key = "SCT_test_key"
pushplus_token = ""

[[accounts]]
name = "甲账号"
username = "${TEST_USER}"
password = "${TEST_PASS}"

[[accounts]]
name = "乙账号"
username = "second"
password = "pw2"
enabled = false
""",
                encoding="utf-8",
            )
            env = {"TEST_USER": "first", "TEST_PASS": "pw1"}
            settings = load_settings(str(path), env=env)
            self.assertEqual(settings.base_url, "https://forum.example.com")
            self.assertEqual(settings.timeout, 8.0)
            self.assertEqual(settings.retries, 1)
            self.assertEqual(settings.backoff, 0.1)
            self.assertEqual(settings.account_delay, 0.0)
            self.assertFalse(settings.verify_tls)
            self.assertEqual(settings.notify.serverchan_key, "SCT_test_key")
            self.assertEqual(settings.notify.enabled_services(), ["serverchan"])
            self.assertEqual(len(settings.accounts), 2)
            self.assertEqual(settings.accounts[0].name, "甲账号")
            self.assertEqual(settings.accounts[0].username, "first")
            self.assertEqual(settings.accounts[0].password, "pw1")
            self.assertFalse(settings.accounts[1].enabled)

    def test_missing_placeholder_env_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(DEFAULT_CONFIG_TEMPLATE, encoding="utf-8")
            with self.assertRaises(ConfigError) as ctx:
                load_settings(str(path), env={})
            self.assertIn("FOURKSJ_USERNAME", str(ctx.exception))

    def test_env_overrides_toml_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                """
[site]
base_url = "https://old.example.com"
timeout = 5
checkin_path = "/checkin?h={formhash}"
[notify]
serverchan_key = "old"
[[accounts]]
username = "olduser"
password = "oldpass"
name = "主号"
""",
                encoding="utf-8",
            )
            env = {
                "FOURKSJ_USERNAME": "newuser", "FOURKSJ_PASSWORD": "newpass",
                "FOURKSJ_BASE_URL": "https://new.example.com/",
                "FOURKSJ_TIMEOUT": "3",
                "FOURKSJ_SERVERCHAN_KEY": "env-key",
                "FOURKSJ_VERIFY_TLS": "false",
            }
            settings = load_settings(str(path), env=env)
            self.assertEqual(settings.base_url, "https://new.example.com")
            self.assertEqual(settings.timeout, 3.0)
            self.assertEqual(settings.accounts[0].username, "newuser")
            self.assertEqual(settings.accounts[0].password, "newpass")
            self.assertEqual(settings.accounts[0].name, "主号")
            self.assertEqual(settings.notify.serverchan_key, "env-key")
            self.assertFalse(settings.verify_tls)

    def test_invalid_configs_raise(self):
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_USERNAME": "u", "FOURKSJ_PASSWORD": "p", "FOURKSJ_BASE_URL": "ftp://x"})
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_USERNAME": "u", "FOURKSJ_PASSWORD": "p", "FOURKSJ_RETRIES": "abc"})
        with self.assertRaises(ConfigError):
            load_settings(env={"FOURKSJ_USERNAME": "u", "FOURKSJ_PASSWORD": "p", "FOURKSJ_VERIFY_TLS": "maybe"})
        with self.assertRaises(ConfigError):
            load_settings("/nonexistent/path/config.toml", env={})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text("[site]\nbase_url = 'https://x.com'\nunknown_key = 1\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_settings(str(path), env={})
            path.write_text("[site]\nmode = 'checkin'\ncheckin_path = '/no-placeholder'\n[[accounts]]\nusername='u'\npassword='p'\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_settings(str(path), env={})
            path.write_text("[site]\nmode = 'login'\ncheckin_path = '/no-placeholder'\n[[accounts]]\nusername='u'\npassword='p'\n", encoding="utf-8")
            settings = load_settings(str(path), env={})
            self.assertEqual(settings.mode, "login")

    def test_write_example_config_permissions_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "config.toml"
            path = write_example_config(str(target))
            self.assertTrue(path.is_file())
            self.assertEqual(path.read_text(encoding="utf-8"), DEFAULT_CONFIG_TEMPLATE)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(ConfigError):
                write_example_config(str(target))
            write_example_config(str(target), force=True)

    def test_mask_username(self):
        self.assertEqual(mask_username("alice@example.com"), "al***@example.com")
        self.assertEqual(mask_username("abc"), "ab***c")
        self.assertEqual(mask_username("a"), "a***")
        self.assertEqual(mask_username(""), "***")


if __name__ == "__main__":
    unittest.main()