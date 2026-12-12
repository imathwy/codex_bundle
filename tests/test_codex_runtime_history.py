from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RuntimeHistoryTests(unittest.TestCase):
    def test_history_projection_is_private_and_never_merges_sqlite_sidecars(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "profiles/selected"
            codex = home / ".codex"
            codex.mkdir(parents=True)
            (codex / "config.toml").write_text('model = "test"\n')
            # The queue is durable state, so it must retain the existing routing.
            (codex / "queue_1.sqlite").write_bytes(b"durable queue placeholder")
            original = {}
            for suffix in ("", "-wal", "-shm", "-journal"):
                name = "thread_history_1.sqlite" + suffix
                original[name] = b"damaged old projection " + name.encode()
                (codex / name).write_bytes(original[name])
            environment = os.environ.copy()
            environment["CODEX_BUNDLE_ROOT"] = str(root)
            environment["CODEX_RUNTIME_HOME_ROOT"] = str(root / ".work/runtime-homes")

            def shell(script: str, *args: Path) -> subprocess.CompletedProcess[str]:
                result = subprocess.run(
                    ["bash", "-c", 'source "$1" help >/dev/null; ' + script,
                     "test", str(ROOT / "bin/codex-profile"), str(home),
                     *(str(arg) for arg in args)],
                    env=environment, text=True, capture_output=True, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result

            # These fixture profiles contain no credentials. Both live homes
            # are prepared before either one merges or exits.
            result = shell(
                'ensure_trusted_profile_state "$2"; '
                'prepare_runtime_codex_home "$2"; prepare_runtime_codex_home "$2"'
            )
            first, second = map(Path, result.stdout.splitlines())
            connections = []
            try:
                for runtime, value in ((first, "first"), (second, "second")):
                    for name in original:
                        self.assertFalse((runtime / name).exists(), name)
                        self.assertFalse((runtime / name).is_symlink(), name)
                    self.assertEqual((runtime / "queue_1.sqlite").resolve(), codex / "queue_1.sqlite")
                    db = sqlite3.connect(runtime / "thread_history_1.sqlite")
                    connections.append(db)
                    self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                    db.execute("CREATE TABLE projected (value TEXT)")
                    db.execute("INSERT INTO projected VALUES (?)", (value,))
                    db.commit()
                    self.assertTrue((runtime / "thread_history_1.sqlite-wal").exists())
                    # Also cover a newly created cache version absent in the
                    # profile, and rollback journals, without broad DB exclusion.
                    for suffix in ("", "-wal", "-shm", "-journal"):
                        (runtime / ("thread_history_2.sqlite" + suffix)).write_text(value)

                shell('merge_runtime_codex_state "$2" "$3"; '
                      'merge_runtime_codex_state "$2" "$4"', first, second)
                for name, data in original.items():
                    self.assertEqual((codex / name).read_bytes(), data)
                self.assertEqual(list(codex.glob("thread_history_2.sqlite*")), [])
                for db, value in zip(connections, ("first", "second")):
                    self.assertEqual(db.execute("SELECT value FROM projected").fetchall(), [(value,)])
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            finally:
                for db in connections:
                    db.close()
                shell('cleanup_runtime_codex_home "$3"; cleanup_runtime_codex_home "$4"', first, second)
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())


if __name__ == "__main__":
    unittest.main()
