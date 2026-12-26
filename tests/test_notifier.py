import json
import unittest

from fourksj.config import NotifyConfig
from fourksj.notifier import Notifier


class NotifierTests(unittest.TestCase):
    def test_no_services_returns_empty(self):
        notifier = Notifier(NotifyConfig())
        self.assertEqual(notifier.send("title", "content"), [])

    def test_serverchan_new_and_old_endpoint(self):
        calls = []

        def fake(url, data, headers, timeout):
            calls.append((url, data, headers, timeout))
            return 200, b'{"code": 0, "message": "ok"}'

        notifier = Notifier(NotifyConfig(serverchan_key="SCT12345"), request_fn=fake)
        results = notifier.send("标题", "第一行\n第二行")
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].service, "serverchan")
        self.assertEqual(calls[0][0], "https://sctapi.ftqq.com/SCT12345.send")
        body = calls[0][1].decode("utf-8")
        self.assertIn("title=", body)
        self.assertIn("desp=", body)

        notifier_old = Notifier(NotifyConfig(serverchan_key="legacyKey"), request_fn=fake)
        notifier_old.send("标题", "内容")
        self.assertEqual(calls[1][0], "https://sc.ftqq.com/legacyKey.send")

    def test_ntfy_publish_payload_and_bearer_token(self):
        calls = []

        def fake(url, data, headers, timeout):
            calls.append((url, data, headers))
            return 200, b'{"id":"abc123","event":"message","topic":"4ksj-push"}'

        notifier = Notifier(
            NotifyConfig(ntfy_url="https://push.example.com/", ntfy_topic="4ksj-push", ntfy_token="tk_secret"),
            request_fn=fake,
        )
        results = notifier.send("V2FREE 每日签到：签到成功", "第一行\n第二行")
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].service, "ntfy")
        self.assertEqual(calls[0][0], "https://push.example.com/")
        self.assertEqual(calls[0][2]["Authorization"], "Bearer tk_secret")
        body = json.loads(calls[0][1].decode("utf-8"))
        self.assertEqual(body["topic"], "4ksj-push")
        self.assertEqual(body["title"], "V2FREE 每日签到：签到成功")
        self.assertIn("第二行", body["message"])

    def test_ntfy_without_token_and_trailing_slash(self):
        calls = []

        def fake(url, data, headers, timeout):
            calls.append((url, headers))
            return 200, b'{"id":"x1"}'

        notifier = Notifier(
            NotifyConfig(ntfy_url="http://127.0.0.1:2586/", ntfy_topic="push"),
            request_fn=fake,
        )
        results = notifier.send("t", "c")
        self.assertTrue(results[0].ok)
        self.assertEqual(calls[0][0], "http://127.0.0.1:2586/")
        self.assertNotIn("Authorization", calls[0][1])

    def test_ntfy_failure_is_reported_not_raised(self):
        notifier = Notifier(
            NotifyConfig(ntfy_url="https://push.example.com", ntfy_topic="push"),
            request_fn=lambda *_: (403, b'{"error":"forbidden"}'),
        )
        result = notifier.send("t", "c")[0]
        self.assertFalse(result.ok)
        self.assertIn("forbidden", result.detail)

        def boom(*_):
            raise RuntimeError("down")

        notifier2 = Notifier(
            NotifyConfig(ntfy_url="https://push.example.com", ntfy_topic="push"),
            request_fn=boom,
        )
        result2 = notifier2.send("t", "c")[0]
        self.assertFalse(result2.ok)
        self.assertIn("down", result2.detail)

    def test_bark_push_payload_and_group(self):
        calls = []

        def fake(url, data, headers, timeout):
            calls.append((url, data, headers))
            return 200, b'{"code":200,"message":"success","timestamp":123}'

        notifier = Notifier(
            NotifyConfig(bark_url="https://bark.example.com/", bark_key="deviceKey123", bark_group="4KSJ"),
            request_fn=fake,
        )
        results = notifier.send("V2FREE 每日签到：签到成功", "第一行\n第二行")
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].service, "bark")
        self.assertEqual(results[0].detail, "success")
        self.assertEqual(calls[0][0], "https://bark.example.com/push")
        body = json.loads(calls[0][1].decode("utf-8"))
        self.assertEqual(body["device_key"], "deviceKey123")
        self.assertEqual(body["title"], "V2FREE 每日签到：签到成功")
        self.assertIn("第二行", body["body"])
        self.assertEqual(body["group"], "4KSJ")
        self.assertEqual(calls[0][2]["Content-Type"], "application/json; charset=utf-8")
        # Cloudflare 会拦截 Python-urllib 默认 UA（error 1010），Bark 请求必须带正常 UA
        self.assertEqual(calls[0][2]["User-Agent"], "4KSJ-AutoSignin/2.4")

    def test_bark_long_body_truncated_without_breaking_utf8(self):
        calls = []

        def fake(url, data, headers, timeout):
            calls.append(data)
            return 200, b'{"code":200,"message":"success"}'

        notifier = Notifier(
            NotifyConfig(bark_url="https://bark.example.com", bark_key="k", bark_group=""),
            request_fn=fake,
        )
        results = notifier.send("标题" * 200, "签到详情" * 2000)
        self.assertTrue(results[0].ok)
        body = json.loads(calls[0].decode("utf-8"))
        self.assertLessEqual(len(body["body"].encode("utf-8")), 2800)
        self.assertTrue(body["body"].endswith("…"))
        self.assertLessEqual(len(body["title"].encode("utf-8")), 300)
        self.assertTrue(body["title"].endswith("…"))
        self.assertNotIn("group", body)

    def test_bark_failure_is_reported_not_raised(self):
        notifier = Notifier(
            NotifyConfig(bark_url="https://bark.example.com", bark_key="k"),
            request_fn=lambda *_: (400, b'{"code":400,"message":"push failed: BadDeviceToken"}'),
        )
        result = notifier.send("t", "c")[0]
        self.assertFalse(result.ok)
        self.assertIn("BadDeviceToken", result.detail)

        def boom(*_):
            raise RuntimeError("network down")

        notifier2 = Notifier(
            NotifyConfig(bark_url="https://bark.example.com", bark_key="k"),
            request_fn=boom,
        )
        result2 = notifier2.send("t", "c")[0]
        self.assertFalse(result2.ok)
        self.assertIn("network down", result2.detail)

    def test_bark_partial_config_raises(self):
        from fourksj.exceptions import ConfigError

        with self.assertRaises(ConfigError):
            NotifyConfig(bark_url="https://bark.example.com").validate()
        with self.assertRaises(ConfigError):
            NotifyConfig(bark_key="deviceKey123").validate()

    def test_ntfy_partial_config_raises(self):
        from fourksj.exceptions import ConfigError

        with self.assertRaises(ConfigError):
            NotifyConfig(ntfy_url="https://push.example.com").validate()
        with self.assertRaises(ConfigError):
            NotifyConfig(ntfy_topic="push").validate()

    def test_serverchan_failure_reported_not_raised(self):
        notifier = Notifier(
            NotifyConfig(serverchan_key="SCTbad"),
            request_fn=lambda *_: (200, b'{"code": 40001, "message": "invalid key"}'),
        )
        results = notifier.send("t", "c")
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].ok)
        self.assertIn("invalid key", results[0].detail)

    def test_pushplus_and_webhook(self):
        calls = []

        def fake(url, data, headers, timeout):
            calls.append((url, data, headers))
            if "pushplus" in url:
                return 200, '{"code": 200, "msg": "请求成功"}'.encode("utf-8")
            return 204, b""

        notifier = Notifier(
            NotifyConfig(pushplus_token="pp-token", webhook_url="https://hook.example.com/x"),
            request_fn=fake,
        )
        results = notifier.send("标题", "内容")
        self.assertEqual([item.service for item in results], ["pushplus", "webhook"])
        self.assertTrue(all(item.ok for item in results))
        self.assertIn('"token": "pp-token"'.encode("utf-8"), calls[0][1])
        self.assertEqual(calls[1][0], "https://hook.example.com/x")
        self.assertIn("标题".encode("utf-8"), calls[1][1])

    def test_webhook_http_error_and_exception_are_not_raised(self):
        notifier = Notifier(
            NotifyConfig(webhook_url="https://hook.example.com/x"),
            request_fn=lambda *_: (500, b""),
        )
        result = notifier.send("t", "c")[0]
        self.assertFalse(result.ok)
        self.assertEqual(result.detail, "HTTP 500")

        def boom(*_):
            raise RuntimeError("network down")

        notifier2 = Notifier(NotifyConfig(webhook_url="https://hook.example.com/x"), request_fn=boom)
        result2 = notifier2.send("t", "c")[0]
        self.assertFalse(result2.ok)
        self.assertIn("network down", result2.detail)


if __name__ == "__main__":
    unittest.main()