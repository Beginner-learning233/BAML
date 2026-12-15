"""Windows x64 release gate. Build in a new tree and never replace previous releases."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from baml import __version__
from baml.config.manager import Manager
from baml.storage.path_guard import check_path
from baml.storage.vault import overlap

NAME = f"BAML-{__version__}-win-x64"


def require(condition, text):
    if not condition:
        raise RuntimeError(text)


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run_test(exe, cwd, expected=0):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "QT_", "QML", "_PYI_", "VIRTUAL_ENV"))}
    env["PATH"] = os.path.join(os.environ["SystemRoot"], "System32") + ";" + os.environ["SystemRoot"]
    result = subprocess.run([str(exe), "--self-test"], cwd=cwd, env=env,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            capture_output=True, timeout=60)
    require(result.returncode == expected, f"{exe.name} failed with {result.returncode}")
    if exe.name == "BAML.exe":
        return
    info = json.loads(result.stdout)
    require(info["version"] == __version__, "Version mismatch")
    if expected == 0:
        require(info["ok"] and info["frozen"] and info["platform"] == "windows",
                "Windows Qt startup failed")
    return info


def verify_bundle(directory):
    for filename in ("BAML.exe", "BAML-Debug.exe", "BAML-PC/BAML-PC.exe"):
        with (directory / filename).open("rb") as file:
            file.seek(60)
            file.seek(struct.unpack("<I", file.read(4))[0])
            require(file.read(6) == b"PE\0\0\x64\x86", "Expected an AMD64 PE executable")
    for filename in ("python313.dll", "PySide6/plugins/platforms/qwindows.dll",
                     "resources/themes/light.qss", "resources/baml.ico",
                     "resources/locales/zh_CN.json", "resources/locales/en_US.json",
                     "examples/config.example.json"):
        require((directory / "_internal" / filename).is_file(), "Missing " + filename)
    require(not any(p.name in ("BAML-Data", "settings.json", "repository.lock", ".venv")
                    for p in directory.rglob("*")), "Unexpected user data in bundle")


def verify_zip(archive):
    # Only called on the just-created local ZIP, never a user-provided archive.
    with TemporaryDirectory(prefix="BAML 中文 验证 ") as tmp:
        base = Path(tmp)
        cwd = base / "other"
        cwd.mkdir()
        with ZipFile(archive) as bundle:
            require(bundle.testzip() is None, "ZIP CRC failure")
            bundle.extractall(base)
        directory = base / NAME
        verify_bundle(directory)
        for line in (directory / "SHA256SUMS.txt").read_text("utf8").splitlines():
            checksum, relative = line.split("  ", 1)
            require(digest(directory / relative) == checksum, "File digest mismatch")
        debug = directory / "BAML-Debug.exe"
        require(not run_test(debug, cwd)["configured"], "Expected clean data path")
        run_test(directory / "BAML.exe", cwd)
        data = base / "BAML-Data"
        require(not data.exists(), "Self-test created user data")
        config = data / "Config/settings.json"
        config.parent.mkdir(parents=True)
        legacy = dict(version=1, client="", language="en_US", arguments="", geometry="")
        original = json.dumps(legacy).encode()
        config.write_bytes(original)
        report = run_test(debug, cwd)
        require(report["configured"] and report["language"] == "en_US", "Sibling settings not loaded")
        require(config.read_bytes() == original, "Rewrote legacy settings")
        config.write_bytes(b"{")
        require(run_test(debug, cwd, 1)["error"] == "settings", "Bad settings not detected")
        require(config.read_bytes() == b"{", "Damaged settings changed")
        require(not list(cwd.iterdir()) and not (directory / "BAML-Data").exists(),
                "Unexpected runtime write")
    print("PASS: ZIP / SHA-256 / AMD64 / both EXEs / Windows Qt / legacy and damaged settings")


def build():
    require(sys.version_info[:3] == (3, 13, 5) and platform.machine().upper() == "AMD64"
            and sys.maxsize > 2**32 and os.name == "nt", "Use Windows CPython 3.13.5 x64")
    check_path(ROOT)
    work = ROOT / "build" / uuid4().hex
    check_path(work)
    target = ROOT.parent / NAME
    if any(path.exists() for path in (target,
                                      Path(str(target) + ".zip"), Path(str(target) + ".zip.sha256"))):
        target = ROOT.parent / (NAME + "-" + work.name[:8])
    check_path(target)
    manager = Manager(ROOT.parent / "BAML-Data")
    for item in (manager.current.external, manager.current.game_dir, manager.current.client):
        if item:
            path = Path(item)
            check_path(path)
            protected = path.parent if item == manager.current.client else path
            require(not overlap(protected, ROOT) and not overlap(protected, target),
                    "Move source and release outside protected folders")
    work.mkdir(parents=True)
    python = [sys.executable, "-B", "-m"]
    subprocess.run(python + ["pip", "check"], cwd=ROOT, check=True)
    subprocess.run(python + ["pytest", "-q"], cwd=ROOT, check=True)
    subprocess.run(python + ["PyInstaller", "--log-level", "WARN", "--workpath", str(work / "work"),
                             "--distpath", str(work / "dist"), "BAML.spec"], cwd=ROOT, check=True)
    directory = work / "dist" / "BAML"
    vendor = ROOT.parent / "vendor"
    subprocess.run(python + [
        "PyInstaller", "--onedir", "--console", "--name", "BAML-PC",
        "--paths", str(ROOT / "src"), "--paths", str(ROOT.parent), "--paths", str(vendor),
        "--add-data", str(vendor / "UnityPy/resources/lzma.tpk") + ";UnityPy/resources",
        "--distpath", str(directory), "--workpath", str(work / "worker"),
        "--specpath", str(work), "--log-level", "WARN", "pc_worker.py"
    ], cwd=ROOT, check=True)
    internals = directory / "BAML-PC/_internal"
    for pattern in ("archspec/json/**/*.json", "astc_encoder/*.pyd", "etcpak/*.pyd",
                    "fmod_toolkit/libfmod/Windows/x64/fmod.dll"):
        for src in vendor.glob(pattern):
            dst = internals / src.relative_to(vendor)
            dst.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dst)
    verify_bundle(directory)
    shutil.copyfile(ROOT / "README.md", directory / "README.md")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", directory / "Python-LICENSE.txt")
    sums = "".join(f"{digest(f)}  {f.relative_to(directory).as_posix()}\n"
                   for f in sorted(directory.rglob("*")) if f.is_file())
    (directory / "SHA256SUMS.txt").write_text(sums, encoding="utf8")
    archive = work / "bundle.zip"
    with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=6) as out:
        for f in sorted(directory.rglob("*")):
            if f.is_file():
                out.write(f, Path(NAME) / f.relative_to(directory))
    verify_zip(archive)
    checksum = digest(archive)
    release = Path(str(target) + ".zip")
    sidecar = work / "bundle.sha256"
    sidecar.write_text(f"{checksum}  {release.name}\n", encoding="ascii")
    directory.rename(target)
    archive.rename(release)
    sidecar.rename(Path(str(release) + ".sha256"))
    print(target / "BAML.exe")
    print(release)
    print("SHA-256", checksum)


if __name__ == "__main__":
    build()
