import io
import json
import runpy
import sqlite3
import sys
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
server = runpy.run_path(str(ROOT / "bin/codex-lab"))
Lab, Problem = server["Lab"], server["Problem"]


class RegistryTest(unittest.TestCase):
    def setUp(self):
        (ROOT / ".work").mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=ROOT / ".work")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.parent = self.root / "profiles"
        self.state = self.root / "state"
        self.env = patch.dict("os.environ", CODEX_PROFILES_ROOT=str(self.parent))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.lab = Lab(self.root, self.state)
        self.profile = self.parent / "shs-2"
        self.profile.mkdir(parents=True)
        self.person = dict(profile="shs-2", member="王同学")

    @patch("time.time")
    def test_auth_limits(self, clock):
        db = self.state / "auth.sqlite3"
        auth = server["Auth"](db, "key")
        addr = "192.0.2.1"
        clock.return_value = 100
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: auth.check(addr, "bad"), range(12)))
        self.assertEqual(results.count((False, 0)), 5)
        self.assertEqual(results.count((False, 60)), 7)
        clock.return_value = 159.5
        self.assertEqual(auth.check("::ffff:192.0.2.1", "key"), (False, 1))
        self.assertEqual(auth.check("192.0.2.2", "key"), (True, 0))
        clock.return_value = 160
        for _ in range(4):
            self.assertEqual(auth.check(addr, "bad"), (False, 0))
        self.assertEqual(auth.check(addr, "bad"), (False, 1800))
        auth = server["Auth"](db, "key")
        clock.return_value = 1959
        self.assertEqual(auth.check(addr, "key"), (False, 1))
        clock.return_value = 1960
        self.assertEqual(auth.check(addr, "key"), (True, 0))

    @patch("time.time")
    def test_success_only_resets_streak(self, clock):
        auth = server["Auth"](self.state / "auth.sqlite3", "key")
        addr = "2001:db8::1"
        for now in (100, 160):
            clock.return_value = now
            for _ in range(4):
                self.assertEqual(auth.check(addr, "bad"), (False, 0))
            self.assertEqual(auth.check(addr, "key"), (True, 0))
            self.assertEqual(auth.check(addr, "bad"), (False, 0))
            self.assertEqual(auth.check(addr, "bad"), (False, 60))

    def test_http_rate_limit(self):
        for proxy in (False, True):
            with server["serve"](self.lab, 0, "test", proxy) as s:
                threading.Thread(target=s.serve_forever, daemon=True).start()
                url = "http://" + s.host
                def post(ip, key):
                    return Request(url + "/api/overview", b"{}", headers={
                        "Origin": url, "Content-Type": "application/json", "X-Lab-Admin": key,
                        "X-Lab-IP": ip})
                try:
                    for _ in range(5):
                        with self.assertRaises(HTTPError) as err:
                            urlopen(post("192.0.2.1", "bad"), timeout=3)
                        err.exception.close()
                        self.assertEqual(err.exception.code, 403)
                    with self.assertRaises(HTTPError) as err:
                        urlopen(post("192.0.2.1" if proxy else "192.0.2.2", "test"), timeout=3)
                    err.exception.close()
                    self.assertEqual(err.exception.code, 429)
                    self.assertGreater(int(err.exception.headers["Retry-After"]), 0)
                    if proxy:
                        with self.assertRaises(HTTPError) as err:
                            urlopen(post("invalid", "test"), timeout=3)
                        err.exception.close()
                        self.assertEqual(err.exception.code, 400)
                        with urlopen(post("192.0.2.2", "test"), timeout=3) as resp:
                            self.assertEqual(resp.status, 200)
                finally:
                    s.shutdown()

    def test_profiles_and_refresh(self):
        (self.parent / "current").symlink_to(self.profile)
        (self.parent / "linked").symlink_to(self.profile)
        for name in ("default", "shs-10", ".private", "shs-1"):
            (self.parent / name).mkdir()
        with self.lab.connection(write=True) as db:
            db.execute("INSERT INTO roster VALUES('','default','旧记录','','',1)")
        self.assertEqual([r["profile"] for r in self.lab.overview()["items"]],
                         ["shs-1", "shs-2", "shs-10"])
        (self.profile / "nested").mkdir()
        self.assertEqual(self.lab.overview()["items"][1], {"profile": "shs-2", "missing": False})
        (self.parent / "shs-3").mkdir()
        self.assertIn("shs-3", self.lab.profiles())

    def check_export(self, lab, expected):
        out = io.BytesIO()
        lab.export_config("shs-2", out)
        with zipfile.ZipFile(out) as archive:
            self.assertEqual(archive.namelist(), ["shs-2/.codex/auth.json"])
            self.assertEqual(archive.read(archive.namelist()[0]), expected)

    def test_export_only_version_as_is(self):
        home = self.profile / ".codex"
        home.mkdir()
        (home / "auth.json").write_text("never-export")
        (home / "config.toml").write_text("never-export")
        for payload in (b"", b"\xffnot json\r\n", b'{"secret":"' + b'x' * 1048577 + b'"}\r\n'):
            with self.subTest(size=len(payload)):
                (home / "auth.json").write_bytes(payload)
                self.check_export(self.lab, payload)
        events = self.lab.history({"action": "export"})["items"]
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0]["profile"], "shs-2")
        self.assertIsNone(events[0]["current"])

    def test_remote_export(self):
        remote = Lab(self.root, self.state, "server:/profiles")
        home = self.root / "remote/shs-2/.codex"
        home.mkdir(parents=True)
        (self.profile / ".codex").mkdir()
        (self.profile / ".codex/auth.json").write_text("local")
        # Run the actual SSH payload in a local interpreter.
        command = [sys.executable, "-IB", "-", str(self.root / "remote"), "shs-2"]
        with patch("lab_registry.remote_command", return_value=command) as invoke:
            with self.assertRaisesRegex(Problem, r"version\.json"):
                remote.export_config("shs-2", io.BytesIO())
            self.assertFalse(remote.history({})["items"])
            payload = b"\x00remote\r\n" * 150000
            (home / "auth.json").write_bytes(payload)
            self.check_export(remote, payload)
            invoke.assert_called_with(remote.remote, "shs-2")
        self.assertEqual(len(remote.history({"action": "export"})["items"]), 1)
        self.assertFalse(self.lab.history({})["items"])

    def test_invalid_export(self):
        home = self.profile / ".codex"
        home.mkdir()
        external = self.root / "other.json"
        external.write_text("private")
        (home / "auth.json").symlink_to(external)
        (self.parent / "linked").symlink_to(self.profile)
        for name in ("default", "current", "shs-2", "../shs-2", "linked", "absent"):
            with self.assertRaises(Problem):
                self.lab.export_config(name, io.BytesIO())
        (home / "auth.json").unlink()
        (home / "auth.json").hardlink_to(external)
        with self.assertRaises(Problem):
            self.lab.export_config("shs-2", io.BytesIO())
        self.assertEqual(self.lab.history({})["items"], [])

    def test_changes(self):
        self.lab.change("bind", self.person)
        version = str(self.lab.overview()["items"][0]["updated"])
        with self.assertRaises(Problem):
            self.lab.change("bind", self.person)
        self.lab.change("edit", dict(self.person, version=version, member="新姓名",
                                     start_date="2026-12-01", note="测算项目"))
        with self.assertRaises(Problem):
            self.lab.change("unbind", dict(self.person, version=version))
        self.profile.rmdir()
        row = self.lab.overview()["items"][0]
        self.assertTrue(row["missing"])
        self.assertEqual(row["member"], "新姓名")
        self.assertEqual((row["start_date"], row["note"]), ("2026-12-01", "测算项目"))
        self.lab.change("unbind", dict(self.person, version=str(row["updated"])))
        self.assertEqual(self.lab.overview()["items"], [])

    def test_name_only_and_invalid_profile(self):
        self.lab.change("bind", self.person)
        (self.parent / "other").mkdir()
        self.lab.change("bind", dict(self.person, profile="other"))
        for row in self.lab.overview()["items"]:
            self.assertEqual((row["member"], row["note"], row["start_date"]), ("王同学", "", ""))
            self.assertNotIn("student", row)
        for name in ("../name", "missing", "current"):
            with self.assertRaises(Problem):
                self.lab.change("bind", dict(self.person, profile=name))

    def test_validation(self):
        for item in ({"member": " "}, {"note": "a"*501}, {"start_date": "2026-02-29"}):
            with self.assertRaises(Problem):
                self.lab.change("bind", {**self.person, **item})

    def test_registry_migration(self):
        old = self.root / "previous"
        old.mkdir(mode=0o700)
        db = sqlite3.connect(old / "admin.sqlite3")
        db.executescript("""
            CREATE TABLE assignments(source,profile,member,student,updated);
            INSERT INTO assignments VALUES('','shs-2','王同学','S01',123);
        """)
        db.close()
        row = Lab(self.root, old).overview()["items"][0]
        self.assertNotIn("student", row)
        self.assertEqual((row["member"], row["start_date"], row["note"]), ("王同学", "", ""))

    def test_old_database_import(self):
        old = self.root / "legacy"
        old.mkdir(mode=0o700)
        db = sqlite3.connect(old / "admin.sqlite3")
        db.executescript("""
            CREATE TABLE bindings(profile,member,student,updated,token);
            INSERT INTO bindings VALUES('shs-2','王同学','S01',123,'old-secret');
        """)
        db.close()
        migrated = Lab(self.root, old)
        row = migrated.overview()["items"][0]
        self.assertEqual(row["member"], "王同学")
        self.assertNotIn("token", row)
        migrated.change("unbind", dict(self.person, version=str(row["updated"])))
        self.assertNotIn("member", Lab(self.root, old).overview()["items"][0])

    def test_remote_separation(self):
        self.lab.change("bind", self.person)
        with patch("lab_registry.remote_profiles", return_value={"shs-2"}):
            remote = Lab(self.root, self.state, "server:/profiles")
            self.assertNotIn("member", remote.overview()["items"][0])
            remote.change("bind", dict(self.person, member="另一人"))
        self.assertEqual(self.lab.overview()["items"][0]["member"], "王同学")

    def test_history_and_search(self):
        self.lab.change("bind", self.person)
        version = str(self.lab.overview()["items"][0]["updated"])
        self.lab.change("edit", dict(self.person, version=version))
        with self.assertRaises(Problem):
            self.lab.change("unbind", dict(self.person, version="stale"))
        self.lab.change("edit", dict(self.person, version=version, member="新姓名",
                                     note="项目一", start_date="2026-01-02"))
        version = str(self.lab.overview()["items"][0]["updated"])
        self.lab.change("unbind", dict(self.person, version=version))
        lab = Lab(self.root, self.state)
        events = lab.history({"query":"SHS-2"})["items"]
        self.assertEqual([e["action"] for e in events], ["unbind","edit","bind"])
        self.assertEqual(events[0]["previous"], events[1]["current"])
        self.assertIsNone(events[0]["current"])
        self.assertEqual(events[1]["previous"]["member"], self.person["member"])
        self.assertEqual(events[1]["current"]["note"], "项目一")
        self.assertEqual(events[1]["current"]["start_date"], "2026-01-02")
        for name in ("新姓名", self.person["member"]):
            self.assertEqual(lab.history({"query":name,"action":"edit"})["items"], [events[1]])
        self.assertFalse(Lab(self.root, self.state, "other:/profiles").history({})["items"])

    def test_history_pages(self):
        for i in range(27):
            name = f"page-{i}"
            (self.parent / name).mkdir()
            self.lab.change("bind", dict(self.person, profile=name))
        first = self.lab.history({})
        second = self.lab.history({"before": first["before"]})
        self.assertEqual([e["profile"] for e in first["items"] + second["items"]],
                         [f"page-{i}" for i in reversed(range(27))])
        self.assertFalse(second["before"])

    def test_export_error_returns_json(self):
        with server["serve"](self.lab, 0, "test") as s, \
                patch.object(self.lab, "export_config", side_effect=AttributeError("internal")), \
                patch.object(s, "handle_error") as log:
            threading.Thread(target=s.serve_forever, daemon=True).start()
            url = "http://" + s.host
            req = Request(url + "/api/export", b'{"profile":"shs-2"}', headers={
                "Origin": url, "Content-Type": "application/json", "X-Lab-Admin": "test"})
            try:
                with self.assertRaises(HTTPError) as err:
                    urlopen(req, timeout=3)
                with err.exception as response:
                    self.assertEqual(response.code, 500)
                    self.assertEqual(response.headers.get_content_type(), "application/json")
                    self.assertNotIn("internal", json.load(response)["error"])
                log.assert_called_once()
            finally:
                s.shutdown()

    def test_local_download(self):
        home = self.profile / ".codex"
        home.mkdir()
        payload = b'{"latest_version":"1.2.3"}\r\n'
        (home / "auth.json").write_bytes(payload)
        with server["serve"](self.lab, 0, "test") as s:
            threading.Thread(target=s.serve_forever, daemon=True).start()
            url = "http://" + s.host
            request = Request(url + "/api/export", data=b'{"profile":"shs-2"}', headers={
                "Origin": url, "Content-Type": "application/json", "X-Lab-Admin": "test"})
            try:
                with patch("lab_registry.copy_remote_auth") as ssh, urlopen(request, timeout=3) as response:
                    self.assertEqual(response.headers.get_content_type(), "application/zip")
                    self.assertEqual(response.headers.get_filename(), "shs-2-config.zip")
                    data = response.read()
                    self.assertEqual(int(response.headers["Content-Length"]), len(data))
                    ssh.assert_not_called()
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertEqual(archive.namelist(), ["shs-2/.codex/auth.json"])
                    self.assertEqual(archive.read(archive.namelist()[0]), auth)
            finally:
                s.shutdown()

    def test_removed_endpoints_and_admin(self):
        with server["serve"](self.lab, 0, "test") as s:
            threading.Thread(target=s.serve_forever, daemon=True).start()
            url = "http://" + s.host
            def post(route, key="test"):
                return Request(url + "/api/" + route, data=b"{}", headers={
                    "Origin": url, "Content-Type": "application/json", "X-Lab-Admin": key})
            try:
                with urlopen(post("overview"), timeout=3) as response:
                    self.assertEqual(len(json.load(response)["items"]), 1)
                with urlopen(post("history"), timeout=3) as response:
                    self.assertEqual(json.load(response)["items"], [])
                with self.assertRaises(HTTPError) as err:
                    urlopen(post("export", key="bad"), timeout=3)
                err.exception.close()
                self.assertEqual(err.exception.code, 403)
                with self.assertRaises(HTTPError) as err:
                    urlopen(post("history", key="bad"), timeout=3)
                err.exception.close()
                self.assertEqual(err.exception.code, 403)
                for req in [url + "/receive", url + "/.work/lab/admin.key",
                            post("issue"), post("redeem"), post("revoke"), post("init")]:
                    with self.assertRaises(HTTPError) as err:
                        urlopen(req, timeout=3)
                    err.exception.close()
                    self.assertEqual(err.exception.code, 404)
                with self.assertRaises(HTTPError) as err:
                    urlopen(post("overview", key="bad"), timeout=3)
                err.exception.close()
                self.assertEqual(err.exception.code, 403)
            finally:
                s.shutdown()


if __name__ == "__main__":
    unittest.main()
