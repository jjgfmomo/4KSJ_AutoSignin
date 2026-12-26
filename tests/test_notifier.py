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