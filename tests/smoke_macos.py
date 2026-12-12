#!/usr/bin/env python3
"""Exercise the native download and account workflow, with no real profile or API call."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import macos_runtime as runtime
import macos_tools as tools


def main() -> None:
    arch = runtime.target()
    print(f"Testing {arch} with /bin/bash", flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".work") as temp:
        scratch = Path(temp)
        bundle = scratch / "Mac bundle"
        bundle.mkdir()
        for path in ["bin", "lib"]:
            shutil.copytree(ROOT / path, bundle / path, symlinks=True)
        shutil.copy2(ROOT / "AGENTS.md", bundle / "AGENTS.md")
        # Use the system Bash and BSD utilities even on runners with Homebrew.
        (scratch / "python3").symlink_to(sys.executable)
        env = {
            "PATH": f"{scratch}:/usr/bin:/bin:/usr/sbin:/sbin",
            "TMPDIR": str(scratch), "TMP": str(scratch), "TEMP": str(scratch),
            "XDG_CACHE_HOME": str(scratch / "cache"), "PYTHONDONTWRITEBYTECODE": "1",
        }

        def run(program, *args, success=True):
            print(program, *args, flush=True)
            result = subprocess.run([program, *args], env=env, cwd=bundle,
                                    text=True, stdout=subprocess.PIPE, timeout=720)
            if (result.returncode == 0) != success:
                raise RuntimeError(f"{program} returned {result.returncode}: {result.stdout}")
            return result.stdout.strip()

        profile = "./bin/codex-profile"
        first = bundle / "profiles/first"
        for path in (".codex", ".config", ".cache", ".local/share", ".local/bin"):
            (first / path).mkdir(parents=True)
        run(profile, "init", "first")
        run(profile, "init", "first", success=False)
        run(profile, "init", "second")
        second = bundle / "profiles/second"
        assert (first / ".codex/sessions").samefile(second / ".codex/sessions")
        assert not (first / ".codex/config.toml").samefile(second / ".codex/config.toml")
        run(profile, "switch", "first")
        assert run(profile, "current") == "first"
        assert "Runtime hash:   ok" in run(profile, "doctor")
        assert run("./bin/codex", "--version") == f"codex-cli {runtime.VERSION}"
        assert "login" in run(profile, "run", "second", "--", "login", "--help").lower()
        for name in ("uv", "uvx"):
            assert runtime.UV in run("./bin/" + name, "--version")
        link, dest = runtime.paths(bundle, arch)
        assert link.resolve() == dest / "bin/codex"
        assert not (bundle / "runtime/codex/current").is_symlink()
        assert "installed: True" in run("./bin/update-codex-runtime", "--check")
        for name in runtime.EXECUTABLES:
            info = run("/usr/bin/file", str(dest / name))
            assert ("arm64" if arch.startswith("aarch64") else "x86_64") in info, info
        with (scratch / "open-file").open("w") as handle:
            opened = os.fstat(handle.fileno())
            assert (opened.st_dev, opened.st_ino) in tools.open_file_keys()
        moved = scratch / "moved bundle"
        bundle.rename(moved)
        bundle = moved
        run(profile, "switch", "second")
        assert run(profile, "current") == "second"
        assert run("./bin/codex", "--version") == f"codex-cli {runtime.VERSION}"
        assert "Runtime hash:   ok" in run(profile, "doctor")
        print("Native runtime, profile recovery, switching, isolation and relocation OK")


if __name__ == "__main__":
    main()
