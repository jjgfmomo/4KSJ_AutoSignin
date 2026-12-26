"""命令行入口：run / doctor / init-config。"""

import argparse
import json
import logging
import random
import sys
import time
from typing import List, Optional

from . import __version__
from .client import DiscuzClient
from .config import ConfigError, load_settings, write_example_config
from .runner import Runner

logger = logging.getLogger("fourksj")

COMMANDS = {"run", "doctor", "init-config"}


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("必须是整数秒") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("不能为负数")
    return number


def _configure_logging(verbose: bool, log_file: Optional[str] = None) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: List[logging.Handler] = [logging.StreamHandler(stream=sys.stderr)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )
    # 第三方库日志保持安静
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="4ksj",
        description="4KSJ AutoSignin：零依赖的 Discuz 每日自动登录/签到工具（默认适配 www.4ksj.org）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="执行每日登录（默认）或登录后签到")
    run_parser.add_argument("--config", help="配置文件路径（默认自动读取当前目录 config.toml）")
    run_parser.add_argument("--mode", choices=("login", "checkin"), help="临时覆盖运行模式：login 仅登录/验证会话；checkin 登录并签到")
    run_parser.add_argument(
        "--random-delay",
        type=_non_negative_int,
        default=0,
        metavar="MAX_SECONDS",
        help="执行前随机等待 0~MAX_SECONDS 秒，用于每天不定时间运行",
    )
    run_parser.add_argument("--dry-run", action="store_true", help="只校验配置，不登录、不签到、不推送")
    run_parser.add_argument("--json", action="store_true", help="以 JSON 输出结果（便于自动化消费）")
    run_parser.add_argument("--skip-notify", action="store_true", help="本次不发送任何通知")
    run_parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    run_parser.add_argument("--log-file", help="同时把日志写入文件")

    doctor_parser = subparsers.add_parser("doctor", help="检查目标站点是否可用、是否为 Discuz 登录页、是否带验证码")
    doctor_parser.add_argument("--config", help="配置文件路径")
    doctor_parser.add_argument("--url", help="临时覆盖 base_url 进行探测")
    doctor_parser.add_argument("-v", "--verbose", action="store_true")

    init_parser = subparsers.add_parser("init-config", help="生成 config.toml 配置模板（权限 600）")
    init_parser.add_argument("--output", default="config.toml", help="模板输出路径，默认 config.toml")
    init_parser.add_argument("--force", action="store_true", help="覆盖已存在的文件")
    return parser


def _print_doctor(result) -> None:
    print(f"站点：{result.base_url}")
    if result.final_url:
        print(f"最终地址：{result.final_url}")
    print(f"可访问：{'是' if result.reachable else '否'}" + (f"（HTTP {result.http_status}）" if result.http_status else ""))
    print(f"域名停放：{'是' if result.parked else '否'}")
    print(f"Discuz 登录入口：{'可用' if result.discuz_login else '未检测到'}")
    if result.discuz_login:
        print(f"登录图片验证码：{'需要（密码自动登录会被拦截，推荐 FOURKSJ_COOKIE 会话模式）' if result.login_captcha else '未检测到'}")
    print(f"结论：{result.message}")
    if not result.discuz_login:
        print("提示：")
        print("  1. 当前默认目标 www.4ksj.org 是 Discuz! X3.5 论坛；原 www.4ksj.com 已变为域名停放页。")
        print("  2. 若登录页要求图片验证码，请在浏览器手动登录后复制 Cookie，设置为 FOURKSJ_COOKIE 后使用 Cookie 会话模式；本工具不会绕过验证码。")
        print("  3. 需要签到插件的 Discuz 站点可通过 [site].mode = \"checkin\" 与 checkin_path 适配。")


def main(argv: Optional[List[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments:
        arguments = ["run"]
    elif arguments[0] not in COMMANDS and arguments[0] not in ("-h", "--help", "--version"):
        arguments = ["run"] + arguments

    parser = build_parser()
    args = parser.parse_args(arguments)

    if args.command == "init-config":
        try:
            path = write_example_config(args.output, force=args.force)
        except ConfigError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
        print(f"已生成配置模板：{path}")
        print("下一步：设置 FOURKSJ_COOKIE（4ksj.org 推荐）或 FOURKSJ_USERNAME / FOURKSJ_PASSWORD，然后运行 `python3 4ksj.py doctor`。")
        return 0

    _configure_logging(getattr(args, "verbose", False), getattr(args, "log_file", None))

    try:
        settings = load_settings(getattr(args, "config", None))
    except ConfigError as exc:
        logger.error("配置错误：%s", exc)
        return 2

    if args.command == "doctor":
        if getattr(args, "url", None):
            settings.base_url = args.url.strip().rstrip("/")
        inspection = DiscuzClient(settings).inspect_site()
        _print_doctor(inspection)
        return 0 if (inspection.discuz_login and not inspection.parked) else 3

    if getattr(args, "mode", None):
        settings.mode = args.mode
    if not args.dry_run and args.random_delay > 0:
        delay = random.randint(0, args.random_delay)
        logger.info("随机延迟 %s 秒后开始执行（上限 %s 秒）", delay, args.random_delay)
        time.sleep(delay)

    runner = Runner(settings)
    report = runner.run(dry_run=args.dry_run, skip_notify=args.skip_notify)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        for outcome in report.accounts:
            print(outcome.describe())
        for notification in report.notifications:
            state = "成功" if notification.ok else "失败"
            print(f"通知 {notification.service}：{state}（{notification.detail}）")
        totals = report.totals()
        if report.mode == "login":
            print(f"汇总：登录成功 {totals['logged_in']}，失败 {totals['failed']}，跳过 {totals['skipped']}")
        else:
            print(
                f"汇总：成功 {totals['success']}，已签 {totals['already']}，"
                f"失败 {totals['failed']}，跳过 {totals['skipped']}，共获得 {totals['delta']} K币"
            )
    return 1 if report.totals()["failed"] > 0 else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())