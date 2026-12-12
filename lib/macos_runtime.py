"""Install verified upstream macOS packages in the bundle, without npm or pip."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.177.3"
UV = "0.13.7"
# Platform, npm suffix, npm tarball SHA-256, PyPI wheel path and SHA-256.
PACKAGES = {
    "aarch64-apple-darwin": (
        "arm64",
        "36c1be20358cb69de2152265ebede052e9fc5cc0160f26a739d429e87cebe357",
        "40/a5/8756c38ace102fa13fd4e653e8bc40e1f65924f1c0a0d23350339dac97e5/"
        "uv-0.13.7-py3-none-macosx_11_0_arm64.whl",
        "f91a229093163eefca89ea1b220a221d64c3beade05d03519a6584d1797a5a5f",
    ),
    "x86_64-apple-darwin": (
        "x64",
        "6b2129bbbca3acd3cc297a2d882c6a011cc4b10666331afa5bff750108d5c8ef",
        "3d/5b/e0379e7b172659420b1ec99a8e8229830aa85ea59684847c80b1c959a056/"
        "uv-0.13.7-py3-none-macosx_10_12_x86_64.whl",
        "fd04bf01ba5f2829f4f94ca8f0c24a743f21e73d75045613ed6fc2fd66fc7bda",
    ),
}
EXECUTABLES = ("bin/codex", "bin/codex-code-mode-host", "codex-path/rg", "bin/uv", "bin/uvx")


def target() -> str:
    if sys.platform != "darwin":
        raise RuntimeError("macOS is required")
    # A terminal or Python running under Rosetta can report x86_64.
    arm = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    machine = platform.machine()
    if arm.stdout.strip() == "1" or machine in ("arm64", "aarch64"):
        return "aarch64-apple-darwin"
    if machine == "x86_64":
        return "x86_64-apple-darwin"
    raise RuntimeError(f"unsupported Mac architecture: {machine}")


def paths(root: Path, arch: str) -> tuple[Path, Path]:
    base = root / "runtime/codex"
    return base / f"current-{arch}", base / "versions" / f"{VERSION}-{arch}-uv-{UV}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def download(url: str, output: Path, expected: str) -> None:
    print(f"codex-bundle: downloading {url.rsplit('/', 1)[-1]}", file=sys.stderr)
    subprocess.run(["/usr/bin/curl", "-q", "-fsSL", "--proto", "=https",
                    "--proto-redir", "=https", "--retry", "2", "--connect-timeout", "20",
                    "--max-time", "600", "-o", str(output), url], check=True)
    if sha256(output) != expected:
        raise RuntimeError(f"SHA-256 mismatch for {output.name}")


def unpack(archive: Path, wheel: Path, stage: Path, arch: str) -> None:
    prefix = f"package/vendor/{arch}/"
    with tarfile.open(archive, "r|gz") as package:
        for member in package:
            if not member.name.startswith(prefix):
                continue
            name = member.name[len(prefix):]
            if (not member.isfile() or not name or name.startswith("/") or
                    ".." in Path(name).parts or "\n" in name):
                raise RuntimeError(f"invalid package member: {name!r}")
            path = stage / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with package.extractfile(member) as src, path.open("xb") as out:
                shutil.copyfileobj(src, out)
            path.chmod(0o700 if member.mode & 0o111 else 0o600)
    with zipfile.ZipFile(wheel) as package:
        for tool in ("uv", "uvx"):
            path = stage / "bin" / tool
            with package.open(f"uv-{UV}.data/scripts/{tool}") as src, path.open("xb") as out:
                shutil.copyfileobj(src, out)
            path.chmod(0o700)
    metadata = json.loads((stage / "codex-package.json").read_text())
    if metadata.get("target") != arch or metadata.get("version") != VERSION:
        raise RuntimeError("Codex package version or target mismatch")
    for name in EXECUTABLES:
        if not os.access(stage / name, os.X_OK):
            raise RuntimeError(f"missing executable: {name}")
    files = [p for p in sorted(stage.rglob("*")) if p.is_file()]
    (stage / "MANIFEST.sha256").write_text(
        "".join(f"{sha256(p)}  {p.relative_to(stage)}\n" for p in files), encoding="utf-8")


def install(root: Path, arch: str) -> Path:
    link, dest = paths(root, arch)
    suffix, digest, wheel_name, wheel_digest = PACKAGES[arch]
    for path in (root / "runtime", link.parent, dest.parent):
        if path.is_symlink():
            raise RuntimeError(f"unsafe runtime directory: {path}")
        path.mkdir(mode=0o700, exist_ok=True)
    with (dest.parent / ".macos-install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dest.is_symlink() or (link.exists() and not link.is_symlink()):
            raise RuntimeError("unsafe macOS runtime destination")
        if not dest.exists():
            with tempfile.TemporaryDirectory(prefix=".install-", dir=dest.parent) as directory:
                tmp = Path(directory)
                archive, wheel, stage = tmp / "codex.tgz", tmp / "uv.whl", tmp / "runtime"
                stage.mkdir(mode=0o700)
                download(f"https://registry.npmjs.org/@openai/codex/-/codex-{VERSION}-darwin-{suffix}.tgz",
                         archive, digest)
                download(f"https://files.pythonhosted.org/packages/{wheel_name}", wheel, wheel_digest)
                unpack(archive, wheel, stage, arch)
                for name, version in (("codex", VERSION), ("uv", UV), ("uvx", UV)):
                    result = subprocess.check_output([str(stage / "bin" / name), "--version"],
                                                     text=True, timeout=30)
                    if version not in result.split():
                        raise RuntimeError(f"unexpected {name} version: {result.strip()}")
                stage.rename(dest)
        if not (dest / "MANIFEST.sha256").is_file() or any(
            (dest / name).is_symlink() or not os.access(dest / name, os.X_OK)
            for name in EXECUTABLES
        ):
            raise RuntimeError(f"incomplete runtime at {dest}. Move it aside and retry.")
        relative = (dest / "bin/codex").relative_to(link.parent)
        if not link.is_symlink() or os.readlink(link) != str(relative):
            with tempfile.TemporaryDirectory(prefix=".link-", dir=dest.parent) as directory:
                tmp_link = Path(directory) / "current"
                tmp_link.symlink_to(relative)
                tmp_link.replace(link)
    return dest


def main() -> None:
    if sys.version_info < (3, 9):
        raise RuntimeError("Python 3.9+ required on macOS. Install with brew install python")
    arch = target()
    action = sys.argv[1]
    if action in ("uv", "uvx"):
        tool = install(ROOT, arch) / "bin" / action
        os.execv(tool, [str(tool), *sys.argv[2:]])
    root = Path(sys.argv[2]).resolve()
    if action == "link":
        print(paths(root, arch)[0])
    elif action == "install":
        install(root, arch)
    else:
        raise RuntimeError(f"unknown action: {action}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError,
            tarfile.TarError, zipfile.BadZipFile, KeyError) as exc:
        sys.exit(f"codex-bundle: {exc}")
