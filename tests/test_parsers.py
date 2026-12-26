import unittest

from fourksj.discuz import (
    classify_checkin_response,
    classify_login_response,
    detect_parked_site,
    extract_coins,
    extract_formhash,
    extract_formhash_input,
    extract_loginhash,
    extract_uid,
    is_captcha_response,
)


class ParserTests(unittest.TestCase):
    def test_extract_login_tokens_attribute_variants(self):
        html = (
            '<form method="post"><input type="hidden" value="abc123456" name="formhash" />'
            '<form action="member.php?mod=logging&amp;action=login&amp;loginhash=AbC9x">'
        )
        self.assertEqual(extract_formhash_input(html), "abc123456")
        self.assertEqual(extract_loginhash(html), "AbC9x")

        html2 = "<input name='formhash' value='ff00aa'><a href='?loginhash=xyz_1'>login</a>"
        self.assertEqual(extract_formhash_input(html2), "ff00aa")
        self.assertEqual(extract_loginhash(html2), "xyz_1")
        self.assertIsNone(extract_formhash_input("<form></form>"))
        self.assertIsNone(extract_loginhash("<form></form>"))

    def test_extract_formhash_prefers_hidden_then_logout(self):
        self.assertEqual(extract_formhash("<input name='formhash' value='aaaa1111'>"), "aaaa1111")
        page = '<a href="member.php?mod=logging&amp;action=logout&amp;formhash=9f8e7d6c">退出</a>'
        self.assertEqual(extract_formhash(page), "9f8e7d6c")
        self.assertIsNone(extract_formhash("<div>没有签名</div>"))

    def test_extract_uid_variants(self):
        self.assertEqual(extract_uid("var discuz_uid = '12345';"), "12345")
        self.assertEqual(extract_uid('<a href="/space-uid-67890.html">空间</a>'), "67890")
        self.assertIsNone(extract_uid("<html>guest</html>"))

    def test_extract_coins_variants(self):
        self.assertEqual(extract_coins("<li><em>K币</em> 123 个</li>"), 123)
        self.assertEqual(extract_coins("<li><em>K币</em> 1,234 个</li>"), 1234)
        self.assertEqual(extract_coins("<span>K币</em> 88 </span>"), 88)
        self.assertEqual(extract_coins("K币：56"), 56)
        self.assertIsNone(extract_coins("<li><em>积分</em> 10 个</li>"))

    def test_classify_login_response_success_and_failure(self):
        self.assertEqual(classify_login_response("<div class='succeedmessage'>ok</div>")[0], True)
        self.assertEqual(classify_login_response("欢迎您回来")[0], True)

        ok, message = classify_login_response("<script>errorhandle_('密码错误，请重试', {</script>")
        self.assertFalse(ok)
        self.assertIn("密码错误", message)

        ok, message = classify_login_response('<div class="alert_error">用户名或密码错误</div>')
        self.assertFalse(ok)
        self.assertIn("用户名或密码错误", message)

        ok, message = classify_login_response("<html>something unknown</html>")
        self.assertFalse(ok)
        self.assertIn("未识别", message)

    def test_classify_login_response_detects_captcha(self):
        ok, message = classify_login_response('<input name="seccodeverify">请输入验证码')
        self.assertFalse(ok)
        self.assertIn("人机验证", message)
        self.assertTrue(is_captcha_response("请完成验证"))
        self.assertFalse(is_captcha_response("欢迎您回来"))

    def test_classify_checkin_response(self):
        self.assertEqual(classify_checkin_response("<root><![CDATA[]]></root>")[0], "success")
        self.assertEqual(classify_checkin_response("  <root><![CDATA[]]></root>\n")[0], "success")
        self.assertEqual(classify_checkin_response("签到成功，获得 5 个K币")[0], "success")
        self.assertEqual(classify_checkin_response("今日已签")[0], "already")
        self.assertEqual(classify_checkin_response("您今天已经签到过了")[0], "already")
        self.assertEqual(classify_checkin_response("请先登录")[0], "failed")
        self.assertEqual(classify_checkin_response("")[0], "failed")
        self.assertEqual(classify_checkin_response("奇怪的内容")[0], "failed")
        self.assertIn("未识别", classify_checkin_response("奇怪的内容")[1])

    def test_classify_checkin_captcha_not_bypassed(self):
        status, message = classify_checkin_response("seccode 验证码错误")
        self.assertEqual(status, "failed")
        self.assertIn("人机验证", message)

    def test_detect_parked_site(self):
        parked = '<script>window.location.replace("https://router.parklogic.com/")</script>'
        self.assertTrue(detect_parked_site(parked))
        self.assertTrue(detect_parked_site("This domain is for sale!"))
        self.assertFalse(detect_parked_site("<html><form>Discuz login</form></html>"))


if __name__ == "__main__":
    unittest.main()