from __future__ import annotations

import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import macos_runtime as runtime
import macos_tools as tools


class MacTests(unittest.TestCase):
    def test_recover_only_the_empty_scaffold(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            for directory in (".codex", ".config", ".cache", ".local/share", ".local/bin"):
                (home / directory).mkdir(parents=True)
            self.assertTrue(tools.empty_scaffold(home))
            config = home / ".codex/config.toml"
            config.touch()
            self.assertFalse(tools.empty_scaffold(home))
            config.unlink()
            (home / ".cache").rmdir()
            (home / ".cache").symlink_to(home / ".config")
            self.assertFalse(tools.empty_scaffold(home))

    def test_lock_lives_in_parent_after_helper_quits(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "lock"
            with path.open("a") as first, path.open("a") as second:
                def lock(file, *args):
                    fd = file.fileno()
                    return subprocess.run(
                        [sys.executable, "-I", "-S", tools.__file__, "flock", *args, str(fd)],
                        pass_fds=(fd,), timeout=5).returncode
                self.assertEqual(lock(first, "-n"), 0)
                self.assertEqual(lock(second, "-n"), 1)
                self.assertEqual(lock(second, "-w", "0.05"), 1)
                self.assertEqual(lock(first, "-u"), 0)
                self.assertEqual(lock(second, "-w", "1"), 0)

    def test_target_native_and_rosetta(self):
        with patch.object(runtime.sys, "platform", "darwin"), \
                patch.object(runtime.platform, "machine", return_value="x86_64"), \
                patch.object(runtime.subprocess, "run") as run:
            run.return_value.stdout = "0"
            self.assertEqual(runtime.target(), "x86_64-apple-darwin")
            run.return_value.stdout = "1\n"
            self.assertEqual(runtime.target(), "aarch64-apple-darwin")

    def test_invalid_download_never_activates_or_changes_linux(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            current = root / "runtime/codex/current"
            current.parent.mkdir(parents=True)
            current.symlink_to("versions/linux/bin/codex")
            with patch.object(runtime.subprocess, "run", side_effect=lambda args, **kw:
                              Path(args[args.index("-o") + 1]).write_bytes(b"bad package")):
                for arch in runtime.PACKAGES:
                    with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                        runtime.install(root, arch)
                    link, dest = runtime.paths(root, arch)
                    self.assertFalse(link.is_symlink())
                    self.assertFalse(dest.exists())
            self.assertEqual(os.readlink(current), "versions/linux/bin/codex")

    def test_reject_archive_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stage = root / "runtime"
            stage.mkdir()
            arch = next(iter(runtime.PACKAGES))
            archive = root / "archive.tgz"
            with tarfile.open(archive, "w:gz") as tar:
                entry = tarfile.TarInfo(f"package/vendor/{arch}/../outside")
                tar.addfile(entry, io.BytesIO())
            with self.assertRaisesRegex(RuntimeError, "invalid package member"):
                runtime.unpack(archive, root / "unused", stage, arch)
            self.assertFalse((root / "outside").exists())

    def test_lsof_ids_ignore_paths(self):
        data = b"p123\0\nf12\0D0x1000012\0i9876\0\nf13\0D0x18\0i111\0\n"
        with patch.object(tools.subprocess, "check_output", return_value=data):
            self.assertEqual(tools.open_file_keys(), {(0x1000012, 9876), (24, 111)})
