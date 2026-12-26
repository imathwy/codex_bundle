import io
import json
import runpy
import subprocess
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
server = runpy.run_path(str(ROOT / "bin/codex-lab"))
Lab, Problem = server["Lab"], server["Problem"]


class LabTest(unittest.TestCase):
    def setUp(self):
        (ROOT / ".work").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=ROOT / ".work")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for p in ("alpha", "beta"):
            folder = self.root / "profiles" / p / ".codex-profile-state"
            folder.mkdir(parents=True)
            (folder / "auth.json").write_text("never-include-this-test-string")
        self.lab = Lab(self.root, self.root / "data")
        self.person = dict(profile="alpha", member="同学", student="A01", alias="lab-01")
        self.lab.change("bind", self.person)

    def issue(self):
        return self.lab.change("issue", self.person)["token"]

    def test_profiles(self):
        for name in ("current", "linked"):
            (self.root / "profiles" / name).symlink_to("alpha")
        self.assertEqual(self.lab.profiles(), {"alpha": True, "beta": True})
        for changes in (dict(student="a01", alias=""), dict(student="B02"),
                        dict(student="B02", alias="x;echo")):
            with self.assertRaises(Problem):
                self.lab.change("bind", {**self.person, "profile": "beta", **changes})
        self.assertNotIn("never-include", json.dumps(self.lab.overview()))

    def test_lifecycle(self):
        old, new = self.issue(), self.issue()
        self.assertNotIn(new, json.dumps(self.lab.overview()))
        with self.assertRaises(Problem):
            self.lab.redeem(old)
        with self.assertRaises(Problem):
            self.lab.change("unbind", self.person)
        self.lab.change("revoke", self.person)
        with self.assertRaises(Problem):
            self.lab.redeem(new)
        self.lab.change("unbind", self.person)
        self.assertEqual(len(self.lab.overview()["events"]), 5)

    def test_expiry(self):
        with patch("time.time", return_value=1):
            token = self.issue()
        with self.assertRaises(Problem):
            self.lab.redeem(token)
        self.assertEqual(self.lab.overview()["items"][0]["phase"], "expired")

    def test_atomic(self):
        token = self.issue()
        def claim(_):
            try:
                return self.lab.redeem(token)
            except Problem:
                return None
        with ThreadPoolExecutor(5) as executor:
            packages = list(filter(None, executor.map(claim, range(5))))
        self.assertEqual(len(packages), 1)
        with zipfile.ZipFile(io.BytesIO(packages[0])) as z:
            self.assertIn(b"codex-profile run alpha", z.read("LabCodex.sh"))
            for name in z.namelist():
                content = z.read(name)
                self.assertNotIn(b"never-include", content)
                self.assertNotIn(b"A01", content)
                if name.endswith((".sh", ".command")):
                    subprocess.run(["bash", "-n"], input=content, check=True)

    def test_no_change_on_hook_failure(self):
        self.lab.hook = "/bin/false"
        with self.assertRaises(Problem):
            self.issue()
        self.assertEqual(self.lab.overview()["items"][0]["phase"], "bound")

    def test_restart_without_original_hook_cannot_claim_revocation(self):
        self.lab.hook = "/example/provision"
        with patch("lab_delivery.subprocess.run"):
            self.issue()
        for hook in (None, "/example/other"):
            restarted = Lab(self.root, self.root / "data", hook)
            for action in ("revoke", "issue", "unbind"):
                with self.assertRaises(Problem):
                    restarted.change(action, self.person)
            self.assertEqual(restarted.overview()["items"][0]["phase"], "pending")

    def test_local_package_and_hook(self):
        self.lab.change("unbind", self.person)
        self.lab.change("bind", dict(self.person, alias=""))
        self.lab.hook = "/example/managed"
        with patch("lab_delivery.subprocess.run") as command:
            package = self.lab.redeem(self.issue())
            self.lab.change("revoke", self.person)
            requests = [json.loads(call.kwargs["input"]) for call in command.call_args_list]
            self.assertEqual([r["action"] for r in requests], ["issue", "revoke"])
            self.assertEqual(set(requests[0]), {"profile", "student", "alias", "action"})
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            self.assertIn(b".lab-codex/alpha", archive.read("LabCodex.sh"))
            self.assertIn(rb".lab-codex\alpha", archive.read("LabCodex.cmd"))
            self.assertNotIn(b"never-include", archive.read("LabCodex.cmd"))
            subprocess.run(["bash", "-n"], input=archive.read("LabCodex.sh"), check=True)

    def test_http(self):
        for public in (False, True):
            with server["serve"](self.lab, 0, "test", public=public) as s:
                threading.Thread(target=s.serve_forever, daemon=True).start()
                try:
                    url = "http://" + s.host
                    def post(key):
                        req = Request(url+"/api/overview", data=b"{}", headers={
                            "Origin": url, "Content-Type": "application/json", "X-Lab-Admin": key})
                        with urlopen(req, timeout=3) as response:
                            return json.load(response)
                    with self.assertRaises(HTTPError) as denied:
                        post("wrong")
                    denied.exception.close()
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(url+"/.work/lab/admin.key", timeout=3)
                    denied.exception.close()
                    if public:
                        with self.assertRaises(HTTPError) as denied:
                            post("test")
                        denied.exception.close()
                    else:
                        self.assertEqual(len(post("test")["items"]), 2)
                finally:
                    s.shutdown()


if __name__ == "__main__":
    unittest.main()
