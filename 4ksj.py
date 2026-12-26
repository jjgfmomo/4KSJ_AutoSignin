#!/usr/bin/env python3
"""兼容入口：等价于 `python3 -m fourksj` / `4ksj` 命令。

用法：
    python3 4ksj.py                    # 默认执行 run
    python3 4ksj.py --dry-run          # 仅校验配置
    python3 4ksj.py doctor             # 检查站点是否仍为 Discuz
    python3 4ksj.py --json             # JSON 输出（便于青龙/脚本消费）
"""

import os
import sys

# 允许在任意工作目录通过绝对路径运行本文件
ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fourksj.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())