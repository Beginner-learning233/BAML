"""No shell, no command expansion, and no raw argument values in diagnostics."""
import ctypes
from contextlib import contextmanager
import sys
from ctypes import wintypes
import os
from pathlib import Path
import subprocess

from ..storage.path_guard import check_client
from ..config.privacy import sensitive


class LaunchError(Exception):
    """Only stable localization keys may be surfaced in the launch history."""


def parse_arguments(text):
    if not isinstance(text, str) or len(text) > 32766:
        raise LaunchError("badArgs")
    if any(ord(ch) < 32 and ch != "\t" for ch in text):
        raise LaunchError("badArgs")
    quoted = False
    slashes = 0
    for char in text:
        if char == '"' and slashes % 2 == 0:
            quoted = not quoted
        slashes = slashes + 1 if char == "\\" else 0
    if quoted:
        raise LaunchError("badArgs")
    if not text.strip(" \t"):
        return []
    # Windows treats the first token specially; supply a fixed dummy program.
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    tokens = split("client.exe " + text, ctypes.byref(count))
    if not tokens:
        raise LaunchError("badArgs")
    try:
        return [tokens[i] for i in range(1, count.value)]
    finally:
        release = ctypes.windll.kernel32.LocalFree
        release.argtypes = [ctypes.c_void_p]
        release.restype = ctypes.c_void_p
        release(tokens)


def executable(manager):
    config = manager.current
    if not config.client:
        raise LaunchError("noClient")
    path = Path(config.client)
    try:
        check_client(manager.file.root, config.client)
        kind = wintypes.DWORD()
        binary = ctypes.windll.kernel32.GetBinaryTypeW
        binary.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
        binary.restype = wintypes.BOOL
        if (not os.access(path, os.X_OK) or not binary(str(path), ctypes.byref(kind))
                or kind.value not in (0, 6)):
            raise LaunchError("badBinary")
    except (ValueError, OSError):
        raise LaunchError("badClient") from None
    return path


def arguments(path, text):
    argv = [str(path), *parse_arguments(text)]
    try:
        length = len(subprocess.list2cmdline(argv).encode("utf-16-le")) // 2
    except UnicodeError:
        raise LaunchError("badArgs") from None
    if length >= 32767:
        raise LaunchError("badArgs")
    return argv


def command(manager):
    return arguments(executable(manager), manager.current.arguments)


@contextmanager
def client_search_path():
    """Do not make a frozen launcher's private DLLs the client's DLL directory."""
    if not getattr(sys, "frozen", False):
        yield
        return
    kernel = ctypes.windll.kernel32
    previous = ctypes.create_unicode_buffer(32768)
    kernel.GetDllDirectoryW(len(previous), previous)
    if not kernel.SetDllDirectoryW(None):
        raise LaunchError("launchFailed")
    try:
        yield
    finally:
        kernel.SetDllDirectoryW(previous.value or None)


# Shell activation returns no child handle. Never invent a PID or use a name lookup.
HANDED_OFF = object()


def request_launcher(exe, argv):
    try:
        with client_search_path():
            os.startfile(str(exe), "runas", arguments=subprocess.list2cmdline(argv[1:]),
                         cwd=str(exe.parent))
    except OSError as error:
        code = getattr(error, "winerror", None)
        if code == 1223:
            raise LaunchError("uacCancelled") from None
        if code in (5, 740) or isinstance(error, PermissionError):
            raise LaunchError("launchDenied") from None
        raise LaunchError("launchFailed") from None
    return HANDED_OFF


def spawn(argv):
    if sensitive(" ".join(argv[1:])):
        raise LaunchError("privateArgs")
    exe = Path(argv[0])
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("BAML_", "_PYI_"))}
    if getattr(sys, "frozen", False):
        for key in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            if sys._MEIPASS.casefold() in env.get(key, "").casefold():
                env.pop(key, None)
    try:
        with client_search_path():
            return subprocess.Popen(argv, executable=str(exe), cwd=str(exe.parent), shell=False,
                                env=env, close_fds=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        if getattr(error, "winerror", None) == 740:
            return request_launcher(exe, argv)
        if isinstance(error, PermissionError) or getattr(error, "winerror", None) == 5:
            raise LaunchError("launchDenied") from None
        raise LaunchError("launchFailed") from None
