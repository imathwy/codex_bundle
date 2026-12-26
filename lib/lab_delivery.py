"""One-use distribution of launchers. Profile credentials stay out of packages."""
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import subprocess
import time
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path

TTL = 1800


class Problem(Exception):
    pass


def valid_profile(name):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name)
                and ".." not in name and name != "current")


def validate_target(alias):
    if alias and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}", alias):
        raise Problem("请填写 SSH 配置中的独立主机别名")


def launcher(profile, alias):
    if not valid_profile(profile):
        raise Problem("无效的账号名称")
    validate_target(alias)
    if alias:
        remote = f'ssh -t {alias} "~/codex_bundle/bin/codex-profile run {profile}"'
        posix = f"exec {remote}"
        win = remote
        info = f"使用已配置的独立 SSH 环境 {alias}。项目位于远程主机。"
    else:
        posix = f'''export CODEX_HOME="$HOME/.lab-codex/{profile}"
unset OPENAI_API_KEY CODEX_API_KEY CODEX_ACCESS_TOKEN OPENAI_BASE_URL
if [ ! -d "$CODEX_HOME" ] || ! codex login status >/dev/null 2>&1; then
    echo "Lab Codex is not configured. Contact your administrator." >&2
    exit 1
fi
exec codex'''
        win = rf'''set "CODEX_HOME=%USERPROFILE%\.lab-codex\{profile}"
set "OPENAI_API_KEY="
set "CODEX_API_KEY="
set "CODEX_ACCESS_TOKEN="
set "OPENAI_BASE_URL="
set "LAB_CLI="
for %%C in (codex.exe codex.cmd) do if not defined LAB_CLI set "LAB_CLI=%%~$PATH:C"
if not defined LAB_CLI goto missing
if not exist "%CODEX_HOME%\." goto missing
call "%LAB_CLI%" login status >nul 2>&1
if errorlevel 1 goto missing
call "%LAB_CLI%"
exit /b %errorlevel%
:missing
echo Lab Codex is not configured. Contact your administrator.
pause
exit /b 1'''
        info = f"使用本机已配置的 Codex CLI 和个人目录 .lab-codex/{profile}。请在项目目录中启动。"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("LabCodex.cmd", ("@echo off\nsetlocal\n" + win + "\n").replace("\n", "\r\n"))
        for suffix in ("command", "sh"):
            meta = zipfile.ZipInfo("LabCodex." + suffix)
            meta.external_attr = 0o100755 << 16
            archive.writestr(meta, "#!/usr/bin/env bash\nset -eu\n" + posix + "\n")
        archive.writestr("使用说明.txt", f"""课题组 Codex CLI

{info}
Windows 运行 LabCodex.cmd
macOS 在终端运行 bash LabCodex.command
WSL 在 Linux 终端运行 bash LabCodex.sh

如显示未配置，请联系管理员。不要发送验证码或登录文件。
""")
    return buf.getvalue()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Lab:
    def __init__(self, root, state, hook=None):
        self.root, self.hook = Path(root), hook
        state = Path(state)
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if state.is_symlink() or state.stat().st_mode & 0o077:
            raise Problem("管理数据目录必须为私有目录，权限 700")
        self.db = state / "admin.sqlite3"
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS bindings(
                    profile TEXT PRIMARY KEY, member TEXT NOT NULL,
                    student TEXT UNIQUE COLLATE NOCASE NOT NULL, alias TEXT NOT NULL,
                    phase TEXT NOT NULL, token TEXT UNIQUE, expires INTEGER,
                    updated INTEGER NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS host ON bindings(alias COLLATE NOCASE) WHERE alias != '';
                CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY, profile TEXT, member TEXT,
                    student TEXT, action TEXT, stamp INTEGER);
            """)
            if "issued_by" not in {r["name"] for r in db.execute("PRAGMA table_info(bindings)")}:
                db.execute("ALTER TABLE bindings ADD COLUMN issued_by TEXT")

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.db, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def profiles(self):
        parent = self.root / "profiles"
        if not parent.is_dir() or parent.is_symlink():
            return {}
        result = {}
        for path in sorted(parent.iterdir()):
            if not valid_profile(path.name) or path.is_symlink() or not path.is_dir():
                continue
            state = path / ".codex-profile-state"
            if state.is_symlink() or not state.is_dir():
                continue
            auth = state / "auth.json"
            result[path.name] = not auth.is_symlink() and auth.is_file() and auth.stat().st_size > 0
        return result

    def overview(self):
        with self.connection() as db:
            rows = {row["profile"]: dict(row) for row in db.execute(
                "SELECT profile,member,student,alias,phase,expires,updated FROM bindings")}
            events = [dict(row) for row in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 200")]
        profiles = self.profiles()
        items = []
        for name in sorted(profiles.keys() | rows.keys()):
            item = rows.get(name, dict(profile=name, phase="free"))
            item.update(ready=profiles.get(name, False), missing=name not in profiles)
            if item["phase"] == "pending" and item["expires"] <= time.time():
                item["phase"] = "expired"
            items.append(item)
        return dict(items=items, events=events, managed=bool(self.hook))

    def event(self, db, row, action):
        db.execute("INSERT INTO events(profile,member,student,action,stamp) VALUES(?,?,?,?,?)",
                   (row["profile"], row["member"], row["student"], action, int(time.time())))

    def manage(self, row, action):
        if row["issued_by"] and row["issued_by"] != str(self.hook):
            raise Problem("该下发关联的设备管理程序未加载，请使用原 --hook 配置重启")
        if self.hook:
            request = {key: row[key] for key in ("profile", "student", "alias")}
            request["action"] = action
            try:
                subprocess.run([self.hook], input=json.dumps(request), text=True, timeout=10,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               check=True, env={"PATH": os.defpath})
            except (OSError, subprocess.SubprocessError) as error:
                raise Problem("设备管理程序未确认成功，请核对设备状态后重试") from error

    def change(self, action, data):
        name = data.get("profile", "")
        if not valid_profile(name):
            raise Problem("账号名称无效")
        now = int(time.time())
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM bindings WHERE profile=?", (name,)).fetchone()
            if action == "init":
                if row or name in self.profiles():
                    raise Problem("该名称已使用")
                try:
                    subprocess.run([str(self.root / "bin/codex-profile"), "init", name],
                                   cwd=self.root, check=True, timeout=90,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL,
                                   env={k:v for k,v in os.environ.items()
                                        if not k.startswith("CODEX_") or k == "CODEX_ALLOW_PROXY"})
                except (OSError, subprocess.SubprocessError) as error:
                    raise Problem("初始化未完成，请在仓库终端运行 codex-profile init 检查原因") from error
                if name not in self.profiles():
                    raise Problem("未发现新账号目录，请检查路径")
                self.event(db, dict(profile=name, member="", student=""), "创建")
                return {}
            if action == "bind":
                if name not in self.profiles() or row:
                    raise Problem("账号已绑定或不存在，请刷新")
                member, student, alias = [data.get(k, "").strip() for k in ("member", "student", "alias")]
                if not member or len(member) > 48 or not re.fullmatch(r"[\w.-]{1,48}", student):
                    raise Problem("请填写姓名和有效学号或工号")
                validate_target(alias)
                try:
                    db.execute("""INSERT INTO bindings(profile,member,student,alias,phase,updated)
                                  VALUES(?,?,?,?,'bound',?)""",
                               (name, member, student, alias, now))
                except sqlite3.IntegrityError as error:
                    raise Problem("该学号或 SSH 主机已绑定其他账号") from error
                self.event(db, dict(profile=name, member=member, student=student), "绑定")
                return {}
            if not row or data.get("student") != row["student"]:
                raise Problem("绑定关系已变化，请刷新")
            if action == "issue":
                if not self.profiles().get(name):
                    raise Problem("未发现本地登录文件，请检查账号")
                self.manage(row, "issue")
                token = secrets.token_urlsafe(32)
                db.execute("""UPDATE bindings SET phase='pending',token=?,expires=?,updated=?,issued_by=?
                              WHERE profile=?""", (digest(token), now + TTL, now,
                                                   str(self.hook) if self.hook else None, name))
                self.event(db, row, "下发")
                return dict(token=token, expires=now + TTL)
            if action == "revoke" and row["phase"] not in ("bound", "revoked"):
                self.manage(row, "revoke")
                db.execute("""UPDATE bindings SET phase='revoked',token=NULL,expires=NULL,issued_by=NULL,
                              updated=? WHERE profile=?""", (now, name))
                self.event(db, row, "撤回")
            elif action == "unbind" and row["phase"] in ("bound", "revoked"):
                db.execute("DELETE FROM bindings WHERE profile=?", (name,))
                self.event(db, row, "解绑")
            else:
                raise Problem("该操作已失效，解绑前请先撤回下发")
        return {}

    def redeem(self, token):
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM bindings WHERE token=? AND phase='pending' AND expires>?",
                             (digest(token), int(time.time()))).fetchone()
            if not row or not self.profiles().get(row["profile"]):
                raise Problem("链接无效、已领取、过期或已撤回")
            package = launcher(row["profile"], row["alias"])
            db.execute("UPDATE bindings SET phase='claimed',token=NULL,updated=? WHERE profile=?",
                       (int(time.time()), row["profile"]))
            self.event(db, row, "领取")
            return package
