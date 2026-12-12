"""macOS primitives for the profile launcher. Requires only the standard library."""
from __future__ import annotations

import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time


def flock(args: list[str]) -> int:
    # Darwin locks belong to the open file description shared with the parent
    # shell. The shell keeps its descriptor until the protected section ends.
    fd = int(args[-1])
    if args[:-1] == ["-u"]:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return 0
    if args[:-1] == ["-n"]:
        wait = 0.0
    elif len(args) == 3 and args[0] == "-w" and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", args[1]):
        wait = float(args[1])
    else:
        raise ValueError("unsupported flock options")
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return 0
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return 1
            time.sleep(min(0.05, remaining))


def empty_scaffold(home: Path) -> bool:
    """Recognize exactly the empty directories created before the old flock error."""
    expected = {".codex", ".config", ".cache", ".local", ".local/share", ".local/bin"}
    if home.is_symlink() or not home.is_dir():
        return False
    for directory in (home, home / ".local"):
        if directory.is_symlink() or not directory.is_dir():
            return False
        for path in directory.iterdir():
            name = str(path.relative_to(home))
            if name not in expected or path.is_symlink() or not path.is_dir():
                return False
            if name != ".local" and any(path.iterdir()):
                return False
            expected.remove(name)
    return not expected


def open_file_keys() -> set[tuple[int, int]]:
    """Identify open local rollouts by device and inode, without parsing paths."""
    data = subprocess.check_output(
        ["/usr/sbin/lsof", "-nP", "-u", str(os.getuid()), "-F0fDi"], timeout=30
    )
    keys = set()
    for line in data.splitlines():
        fields = {item[:1]: item[1:] for item in line.split(b"\0") if item}
        if b"D" in fields and b"i" in fields:
            keys.add((int(fields[b"D"], 16), int(fields[b"i"])))
    if not keys:
        raise RuntimeError("lsof did not return open file identifiers")
    return keys


def process_uses_home(pid: int, expected: bytes) -> bool:
    """Compare the exact CODEX_HOME entry, even when a path contains spaces."""
    import ctypes
    import errno
    libc = ctypes.CDLL(None, use_errno=True)
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2, pid
    capacity = ctypes.c_size_t(os.sysconf("SC_ARG_MAX"))
    buf = ctypes.create_string_buffer(capacity.value)
    if libc.sysctl(mib, 3, buf, ctypes.byref(capacity), None, 0) != 0:
        code = ctypes.get_errno()
        if code in (errno.ESRCH, errno.EINVAL, errno.EPERM, errno.EACCES):
            return False  # exited or inaccessible, as with a Linux /proc scan
        raise OSError(code, os.strerror(code))
    argc = ctypes.c_int.from_buffer(buf).value
    # The executable path is followed by NUL padding, argv and then environ.
    _, _, body = buf.raw[ctypes.sizeof(ctypes.c_int):capacity.value].partition(b"\0")
    return expected in body.lstrip(b"\0").split(b"\0")[argc:]


def direct_pids(home: Path, exclude_pid: int | None) -> list[int]:
    expected = b"CODEX_HOME=" + os.fsencode(home / ".codex")
    processes = subprocess.check_output(["/bin/ps", "-axww", "-o", "uid=,pid=,comm="], timeout=15)
    result = []
    for line in processes.splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3 or int(fields[0]) != os.getuid():
            continue
        pid = int(fields[1])
        if pid == exclude_pid or os.path.basename(fields[2]) not in (b"codex", b"codex-code-mode-host"):
            continue
        if process_uses_home(pid, expected):
            result.append(pid)
    return sorted(result)


def main(action: str, args: list[str]) -> int:
    if action == "flock":
        return flock(args)
    if action == "empty-scaffold":
        return 0 if empty_scaffold(Path(args[0])) else 1
    if action == "realpath":
        print(os.path.realpath(args[0]))
    elif action == "relative":
        print(os.path.relpath(os.path.realpath(args[1]), os.path.realpath(args[0])))
    elif action == "rename":
        os.rename(args[0], args[1])
    elif action == "stat":
        info = os.lstat(args[1])
        print({"%u": info.st_uid, "%a": format(stat.S_IMODE(info.st_mode), "o"),
               "%Y": int(info.st_mtime),
               "%d:%i:%s:%y:%z:%F": (info.st_dev, info.st_ino, info.st_size,
                                     info.st_mtime_ns, info.st_ctime_ns, info.st_mode)}[args[0]])
    elif action == "cutoff":
        age = re.fullmatch(r"(\d+)\s*(second|minute|hour|day|week)s?", args[0])
        if not age:
            return 1
        seconds = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800}
        cutoff = time.time() - int(age[1]) * seconds[age[2]]
        Path(args[1]).touch()
        os.utime(args[1], (cutoff, cutoff))
    else:
        raise ValueError(f"unknown operation: {action}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], sys.argv[2:]))
    except (OSError, ValueError) as exc:
        sys.exit(f"codex-profile: {exc}")
