"""Profile inventory and local personnel assignments."""
from contextlib import closing, contextmanager
from datetime import date
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import time
import zipfile

import lab_scan


class Problem(Exception):
    pass


def remote_command(remote, profile=None):
    host, _, path = remote.partition(":")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9@._-]*", host) or not path.startswith("/"):
        raise Problem("远程目录格式应为 host:/绝对路径/profiles")
    command = shlex.join(["python3", "-IB", "-", path] + ([profile] if profile else []))
    return ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=5",
            "-oClearAllForwardings=yes", host, command]


def copy_remote_auth(remote, name, output):
    with open(lab_scan.__file__, "rb") as script, subprocess.Popen(
            remote_command(remote, name), stdin=script, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL) as proc:
        try:
            shutil.copyfileobj(proc.stdout, output)
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise Problem("无法读取远程 .codex/auth.json，请检查 SSH 连接和文件权限")


def remote_profiles(remote):
    try:
        response = subprocess.run(remote_command(remote), input=Path(lab_scan.__file__).read_bytes(),
                                  capture_output=True, check=True, timeout=12)
        result = json.loads(response.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise Problem("扫描失败，请检查 SSH 连接、远程目录和 Python 环境") from error
    if not isinstance(result, list) or not all(
            isinstance(name, str) and lab_scan.valid_profile(name) for name in result):
        raise Problem("远程目录返回了无效数据")
    return set(result)


def natural_order(name):
    return [int(s) if s.isdigit() else s.lower() for s in re.split(r"([0-9]+)", name)]


class Lab:
    def __init__(self, root, state, remote=""):
        self.parent = Path(os.environ.get("CODEX_PROFILES_ROOT", Path(root) / "profiles"))
        self.remote = remote
        state = Path(state)
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if state.is_symlink() or state.stat().st_mode & 0o077:
            raise Problem("管理数据目录必须为私有目录，权限 700")
        self.db = state / "admin.sqlite3"
        with self.connection(write=True) as db:
            # Import the original local roster exactly once, retaining the old tables.
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "roster" not in tables:
                db.execute("""CREATE TABLE roster (
                    source TEXT NOT NULL, profile TEXT NOT NULL, member TEXT NOT NULL,
                    start_date TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
                    updated INTEGER NOT NULL, PRIMARY KEY(source,profile))""")
                if "assignments" in tables:
                    db.execute("""INSERT INTO roster(source,profile,member,updated)
                                  SELECT source,profile,member,updated FROM assignments""")
                elif "bindings" in tables:
                    db.execute("""INSERT INTO roster(source,profile,member,updated)
                                  SELECT '',profile,member,updated*1000 FROM bindings""")
            db.execute("""CREATE TABLE IF NOT EXISTS roster_events (
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, profile TEXT NOT NULL,
                action TEXT NOT NULL, stamp INTEGER NOT NULL,
                previous TEXT, current TEXT)""")
            db.execute("""CREATE INDEX IF NOT EXISTS roster_events_source
                          ON roster_events(source, id DESC)""")

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.db, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def profiles(self):
        if self.remote:
            return remote_profiles(self.remote)
        if not self.parent.exists() and not self.parent.is_symlink():
            return set()
        try:
            return lab_scan.scan(self.parent)
        except (ValueError, OSError) as error:
            raise Problem("无法扫描本机 profiles 目录") from error

    def overview(self):
        found = self.profiles()
        with self.connection() as db:
            rows = {row["profile"]: dict(row) for row in db.execute(
                "SELECT profile,member,start_date,note,updated FROM roster WHERE source=?", (self.remote,))}
        items = []
        for name in sorted(found | rows.keys(), key=natural_order):
            if not lab_scan.valid_profile(name):
                continue
            item = rows.get(name, dict(profile=name))
            item["missing"] = name not in found
            items.append(item)
        return dict(items=items, source=self.remote.partition(":")[0] or "本机")

    def export_config(self, name, output):
        if not lab_scan.valid_profile(name):
            raise Problem("无效的账号")
        try:
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                with archive.open(f"{name}/.codex/auth.json", "w", force_zip64=True) as entry:
                    if self.remote:
                        copy_remote_auth(self.remote, name, entry)
                    else:
                        lab_scan.copy_version(self.parent, name, entry)
        except (ValueError, OSError) as error:
            raise Problem("无法导出 .codex/auth.json，请检查文件、权限和磁盘空间") from error
        with self.connection(write=True) as db:
            db.execute("""INSERT INTO roster_events(source,profile,action,stamp)
                        VALUES(?,?,'export',?)""", (self.remote, name, int(time.time() * 1000)))

    def history(self, data):
        action = data.get("action", "")
        query = data.get("query", "").strip()
        cursor = data.get("before", "")
        if action not in ("", "bind", "edit", "unbind", "export") or len(query) > 128:
            raise Problem("筛选条件无效")
        if cursor and not re.fullmatch("[0-9]{1,18}", cursor):
            raise Problem("分页参数无效")
        where = ["source=?"]
        params = [self.remote]
        if action:
            where.append("action=?")
            params.append(action)
        if cursor:
            where.append("id<?")
            params.append(int(cursor))
        if query:
            where.append("""(instr(lower(profile), lower(?)) OR
                instr(lower(json_extract(previous, '$.member')), lower(?)) OR
                instr(lower(json_extract(current, '$.member')), lower(?)))""")
            params.extend([query] * 3)
        with self.connection() as db:
            rows = db.execute("SELECT id, profile, action, stamp, previous, current "
                              "FROM roster_events WHERE " + " AND ".join(where) +
                              " ORDER BY id DESC LIMIT 26", params).fetchall()
        items = [dict(row) for row in rows[:25]]
        for item in items:
            for field in ("previous", "current"):
                if item[field] is not None:
                    item[field] = json.loads(item[field])
        return dict(items=items, before=str(items[-1]["id"]) if len(rows) > 25 else "")

    def change(self, action, data):
        name = data.get("profile", "")
        if not lab_scan.valid_profile(name) or action not in ("bind", "edit", "unbind"):
            raise Problem("无效的账号操作")
        if action != "unbind":
            member = data.get("member", "").strip()
            note = data.get("note", "").strip()
            start = data.get("start_date", "").strip()
            if not member or len(member) > 48:
                raise Problem("请填写姓名，最多 48 个字符")
            if len(note) > 500:
                raise Problem("备注最多 500 个字符")
            try:
                if start and date.fromisoformat(start).isoformat() != start:
                    raise ValueError()
            except ValueError as error:
                raise Problem("启用日期无效") from error
            if name not in self.profiles():
                raise Problem("账号目录不存在，请刷新")
        with self.connection(write=True) as db:
            match = (self.remote, name)
            row = db.execute("""SELECT member,start_date,note,updated FROM roster
                                WHERE source=? AND profile=?""", match).fetchone()
            if action == "bind":
                if row:
                    raise Problem("账号已绑定，请刷新")
            elif not row or data.get("version") != str(row["updated"]):
                raise Problem("人员信息已变化，请刷新")
            previous = {k: row[k] for k in ("member", "start_date", "note")} if row else None
            current = None
            stamp = max(int(time.time() * 1000), row["updated"] + 1 if row else 0)
            if action == "unbind":
                db.execute("DELETE FROM roster WHERE source=? AND profile=?", match)
            else:
                current = dict(member=member, start_date=start, note=note)
                if current == previous:
                    return {}
                db.execute("""INSERT INTO roster(source,profile,member,start_date,note,updated)
                              VALUES(?,?,?,?,?,?) ON CONFLICT(source,profile) DO UPDATE SET
                              member=excluded.member,start_date=excluded.start_date,
                              note=excluded.note,updated=excluded.updated""",
                           (*match, member, start, note, stamp))
            db.execute("""INSERT INTO roster_events(source,profile,action,stamp,previous,current)
                          VALUES(?,?,?,?,?,?)""",
                       (*match, action, stamp, json.dumps(previous, ensure_ascii=False) if previous else None,
                        json.dumps(current, ensure_ascii=False) if current else None))
        return {}
