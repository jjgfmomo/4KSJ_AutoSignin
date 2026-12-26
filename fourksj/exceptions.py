"""项目异常类型。"""


class FourksjError(Exception):
    """所有业务异常的基类。"""


class ConfigError(FourksjError):
    """配置缺失或格式错误。"""


class NetworkError(FourksjError):
    """网络请求失败（超时、连接错误、非预期 HTTP 状态码等）。"""


class SiteChangedError(FourksjError):
    """目标站点结构或域名发生变化，当前流程无法继续。"""


class LoginError(FourksjError):
    """登录失败。"""


class CaptchaRequired(LoginError):
    """站点要求人机验证；本工具不会尝试绕过。"""


class CheckinError(FourksjError):
    """签到步骤失败。"""