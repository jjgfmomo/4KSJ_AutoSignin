#!/usr/bin/env python3
"""开发期校验：语法编译检查。"""
import compileall
import pathlib
import sys

root = pathlib.Path(__file__).resolve().parents[1]
ok = compileall.compile_dir(str(root / "fourksj"), quiet=1, force=True)
ok = compileall.compile_file(str(root / "4ksj.py"), quiet=1, force=True) and ok
sys.exit(0 if ok else 1)