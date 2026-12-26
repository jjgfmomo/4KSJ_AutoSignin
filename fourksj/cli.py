"""命令行入口：run / doctor / init-config。"""

import argparse
import json
import logging
import sys
from typing import List, Optional

from . import __version__
from .client import DiscuzClient
from .config import ConfigError, load_settings, write_example_config
from .runner import Runner

logger = logging.getLogger("fourksj")

COMMANDS = {"run", "doctor", "init-config"}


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
        description="4KSJ AutoSignin：零依赖的 Discuz 论坛每日自动签到工具（默认适配原 4K世界流程）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="执行登录与签到（默认命令）")
    run_parser.add_argument("--config", help="配置文件路径（默认自动读取当前目录 config.toml）")
    run_parser.add_argument("--dry-run", action="store_true", help="只校验配置，不登录、不签到、不推送")
    run_parser.add_argument("--json", action="store_true", help="以 JSON 输出结果（便于自动化消费）")
    run_parser.add_argument("--skip-notify", action="store_true", help="本次不发送任何通知")
    run_parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    run_parser.add_argument("--log-file", help="同时把日志写入文件")

    doctor_parser = subparsers.add_parser("doctor", help="检查目标站点是否仍可用、是否为 Discuz 登录页")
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
    print(f"结论：{result.message}")
    if not result.discuz_login:
        print("提示：")
        print("  1. 原项目默认域名 www.4ksj.com 已变为域名停放页；4K世界公告的新域名 4kzn.com 目前是 WordPress/OneNav 站点，未发现每日签到入口。")
        print("  2. 本工具适用于采用 Discuz + 签到插件的论坛，可通过 [site].base_url 与 checkin_path 适配其它站点；请先确认站点规则与验证码情况。")
        print("  3. 本工具不会绕过验证码或人机验证。")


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
        print("下一步：设置环境变量 FOURKSJ_USERNAME / FOURKSJ_PASSWORD，或编辑文件后运行 `python3 4ksj.py doctor`。")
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
        print(
            f"汇总：成功 {totals['success']}，已签 {totals['already']}，"
            f"失败 {totals['failed']}，跳过 {totals['skipped']}，共获得 {totals['delta']} K币"
        )
    return 1 if report.totals()["failed"] > 0 else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())