"""List profiles or stream a single profile's version.json."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys


def valid_profile(name):
    return (name not in ("current", "default") and ".." not in name
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) is not None)


def scan(parent):
    if parent.is_symlink():
        raise ValueError("请指定实际的 profiles 目录")
    return {path.name for path in parent.iterdir()
            if valid_profile(path.name) and not path.is_symlink() and path.is_dir()}


def copy_auth(parent, name, output):
    if not valid_profile(name):
        raise ValueError("无效的账号")
    with ExitStack() as stack:
        fd = None
        for part in (parent, name, ".codex"):
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            stack.callback(os.close, fd)
        source = os.open("auth.json", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        stack.callback(os.close, source)
        info = os.fstat(source)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("不支持该文件类型")
        with os.fdopen(source, "rb", closefd=False) as stream:
            shutil.copyfileobj(stream, output)


if __name__ == "__main__":
    parent = Path(sys.argv[1])
    if len(sys.argv) == 2:
        print(json.dumps(sorted(scan(parent))))
    else:
        try:
            copy_auth(parent, sys.argv[2], sys.stdout.buffer)
        except (ValueError, OSError):
            sys.exit(1)
