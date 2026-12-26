"""测试用本地 Mock Discuz 服务器。"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

LOGIN_PAGE = """<!doctype html><html><body>
<form method="post" action="member.php?mod=logging&amp;action=login&amp;loginhash=Lh9aBc">
<input type="hidden" name="formhash" value="fh123456" />
<input name="username" /><input type="password" name="password" />
</form></body></html>"""

LOGIN_CAPTCHA_PAGE = """<!doctype html><html><body>
<form method="post" action="member.php?mod=logging&amp;action=login&amp;loginhash=Lh9aBc">
<input type="hidden" name="formhash" value="fh123456" />
<input name="username" /><input type="password" name="password" />
</form>
<span id="seccode_cS"></span>
<script type="text/javascript">updateseccode('cS', '<div><sec></div>', 'member::logging');</script>
</body></html>"""

SPACE_PAGE = """<html><body><ul><li><em>K币</em> {coins} 个</li></ul></body></html>"""

CHECKIN_PAGE = """<html><body>
<a href="member.php?mod=logging&amp;action=logout&amp;formhash=fh_check_7788">退出登录</a>
</body></html>"""

PARKED_PAGE = """<!doctype html><html><head><title>Redirecting...</title></head><body>
<script>window.location.replace("https://router.parklogic.com/");</script></body></html>"""

WORDPRESS_LOGIN_PAGE = """<!doctype html><html><head><title>登录 - 4K指南</title></head>
<body><form method="post" action="" class="form-validate wp-user-form" id="wp_login_form">
<input name="log" /><input name="pwd" /></form></body></html>"""


class MockDiscuzHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 保持测试输出干净
        return

    def _send(self, code, body, headers=None):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _has_auth(self):
        cookie = self.headers.get("Cookie", "")
        return "auth=1" in cookie

    def do_GET(self):
        state = self.server.state
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        path = parsed.path

        if path == "/member.php":
            action = query.get("action", [""])[0]
            if action == "login":
                state["login_page_hits"] += 1
                if state.get("wordpress"):
                    return self._send(200, WORDPRESS_LOGIN_PAGE)
                if state.get("login_page_captcha"):
                    return self._send(200, LOGIN_CAPTCHA_PAGE)
                return self._send(200, LOGIN_PAGE)
            if action == "logout":
                state["logout_hits"] += 1
                return self._send(200, "logout ok")

        if path == "/":
            if state.get("parked"):
                return self._send(200, PARKED_PAGE)
            if state.get("home_fail_times", 0) > 0:
                state["home_fail_times"] -= 1
                return self._send(503, "busy")
            if self._has_auth():
                return self._send(
                    200,
                    "<script>var discuz_uid = '4242';</script>"
                    "<a href=\"member.php?mod=logging&amp;action=logout&amp;formhash=fh_home_7788\">退出</a>",
                )
            return self._send(200, "<html>guest</html>")

        if path == "/space-uid-4242.html":
            if not self._has_auth():
                return self._send(200, "<html>guest</html>")
            state["space_hits"] += 1
            return self._send(200, SPACE_PAGE.format(coins=state["coins"]))

        if path == "/qiandao/":
            if not self._has_auth():
                return self._send(200, "<html>请先登录</html>")
            state["checkin_page_hits"] += 1
            if state.get("checkin_page_captcha"):
                return self._send(200, "<html>请输入验证码 <input name='seccodeverify'></html>")
            return self._send(200, CHECKIN_PAGE)

        if path == "/qiandao.php":
            if not self._has_auth():
                return self._send(200, "请先登录")
            if query.get("sign", [""])[0] != "fh_check_7788":
                return self._send(200, "验证失败")
            state["checkin_hits"] += 1
            if state.get("checkin_captcha"):
                return self._send(200, "seccode 验证码错误")
            if state.get("checkin_already") or state.get("checked"):
                return self._send(200, "今日已签")
            state["checked"] = True
            state["coins"] += state["reward"]
            return self._send(200, "<root><![CDATA[]]></root>")

        return self._send(404, "not found")

    def do_POST(self):
        state = self.server.state
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path != "/member.php" or query.get("loginsubmit", [""])[0] != "yes":
            return self._send(404, "not found")
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        form = parse_qs(body)
        state["login_attempts"] += 1
        if state.get("captcha_login"):
            return self._send(200, "<script>errorhandle_('请输入验证码', {</script><input name='seccodeverify'>")
        username = form.get("username", [""])[0]
        password = form.get("password", [""])[0]
        formhash = form.get("formhash", [""])[0]
        if username == state["username"] and password == state["password"] and formhash == "fh123456":
            return self._send(200, "<div class='succeedmessage'>欢迎您回来</div>", {"Set-Cookie": "auth=1; Path=/"})
        return self._send(200, "<script>errorhandle_('密码错误，请重试', {</script>")


class MockDiscuzServer:
    def __init__(self, **overrides):
        self.state = {
            "username": "rider",
            "password": "s3cret-pass",
            "coins": 100,
            "reward": 12,
            "checked": False,
            "parked": False,
            "wordpress": False,
            "captcha_login": False,
            "login_page_captcha": False,
            "checkin_captcha": False,
            "checkin_already": False,
            "checkin_page_captcha": False,
            "home_fail_times": 0,
            "login_page_hits": 0,
            "login_attempts": 0,
            "space_hits": 0,
            "checkin_page_hits": 0,
            "checkin_hits": 0,
            "logout_hits": 0,
        }
        self.state.update(overrides)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockDiscuzHandler)
        self.httpd.state = self.state
        self.thread = threading.Thread(
            target=lambda: self.httpd.serve_forever(poll_interval=0.02), daemon=True
        )
        self.thread.start()

    @property
    def base_url(self):
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)