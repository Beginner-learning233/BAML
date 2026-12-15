"""Observe client lifetime, including an elevated launcher's hand-off. Never kill processes."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
from threading import Event
from time import monotonic, sleep

from PySide6.QtCore import QThread, Signal

from .command import command, spawn
from ..mods import mika, deployment as dep


class Entry(ct.Structure):
    _fields_ = [("size",wt.DWORD),("usage",wt.DWORD),("pid",wt.DWORD),("heap",ct.c_size_t),
                ("module",wt.DWORD),("threads",wt.DWORD),("parent",wt.DWORD),
                ("priority",wt.LONG),("flags",wt.DWORD),("name",wt.WCHAR*260)]


def processes():
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.restype = wt.HANDLE
    handle = snapshot(2,0)
    if handle == ct.c_void_p(-1).value:
        raise ct.WinError(ct.get_last_error())
    names = set()
    try:
        entry = Entry()
        entry.size = ct.sizeof(entry)
        step = kernel.Process32FirstW
        while step(wt.HANDLE(handle), ct.byref(entry)):
            names.add(entry.name.casefold())
            step = kernel.Process32NextW
        if not names or ct.get_last_error()!=18:
            raise ct.WinError(ct.get_last_error())
    finally:
        kernel.CloseHandle(wt.HANDLE(handle))
    mika.require("services.exe" in names, "进程列表不完整，已停止 / Incomplete process list")
    return names


LAUNCHER = "bluearchive_jp_gamelauncher.exe"
GAME = "bluearchive.exe"


def busy(names, allow_launcher=False):
    return any(("bluearchive" in n or "yostar" in n) and
               not (allow_launcher and n==LAUNCHER) for n in names)


def observe(report, cancel, scan=processes, clock=monotonic, pause=sleep):
    start = clock()
    seen = False
    quiet = None
    state = ""
    while True:
        names = scan()
        now = clock()
        if GAME in names:
            seen = True
            quiet = None
            key = "modPlaying"
        elif seen or cancel.is_set() or now-start>=300:
            key = "modClosing"
            if busy(names,allow_launcher=seen):
                quiet = None
                key = "modBusy"
            else:
                if quiet is None:
                    quiet = now
                if now-quiet>=5:
                    return seen
        else:
            key = "modWaiting"
        if state!=key:
            report(key)
            state = key
        pause(0.5)


class AutoThread(QThread):
    progress = Signal(str)

    def __init__(self, presets, recovery=False, revision=None):
        super().__init__()
        self.presets = presets
        self.recovery = recovery
        self.revision = revision
        self.cancel = Event()
        self.error = ""
        self.result = "modRecovered"
        self.allow_launcher = False

    def idle(self):
        mika.require(not busy(processes(),self.allow_launcher),
                     "请先退出游戏和启动器（含托盘） / Close game and launcher first")

    def execute(self):
        vault = self.presets.repo.vault
        game, _, backup = mika.paths(vault)
        mika.require(bool(vault.manager.current.game_dir), "请保存游戏目录 / Save game directory")
        tx = dep.Deployment(vault.root,game,self.idle)
        with vault.lock(1), mika.lock(backup):
            if self.recovery:
                self.progress.emit("modRestoring")
                tx.finish()
                return
            with vault.transaction():
                argv = command(vault.manager)
                mika.require(Path(argv[0]).name.casefold()==LAUNCHER,
                             "请选择日服官方启动器 / Select JP launcher")
                snap = self.presets.run_locked(revision=self.revision)
                codes = dep.enabled(snap)
                self.progress.emit("modDeploying")
                before = tx.begin(codes)
                try:
                    vault.validate()
                    self.idle()
                    spawn(command(vault.manager))
                except Exception:
                    tx.finish(before)
                    raise
            self.allow_launcher = observe(self.progress.emit,self.cancel)
            self.progress.emit("modRestoring")
            tx.finish()
            self.result = "modRestored" if self.allow_launcher else "modCancelled"

    def run(self):
        try:
            self.execute()
        except Exception as exc:
            self.error = str(exc)[:400] or type(exc).__name__
            self.result = "modFailed"
