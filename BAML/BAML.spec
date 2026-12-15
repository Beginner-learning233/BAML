# PyInstaller onedir: a GUI launcher and a diagnostic console share the same runtime.
from pathlib import Path
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
    VarFileInfo, VarStruct
)

root = Path(SPECPATH)
version = "1.5.0"
a = Analysis([str(root / "main.py")], pathex=[str(root / "src")],
             datas=[(str(root / name), name) for name in ("resources", "examples")],
             excludes=["pytest", "tkinter", "PySide6.QtNetwork", "PySide6.QtQml",
                       "PySide6.QtQuick", "PySide6.QtWebEngineCore"])
pyz = PYZ(a.pure)


def executable(name, console):
    strings = [StringStruct(key, value) for key, value in (
        ("FileDescription", "Blue Archive Mod Launcher"),
        ("FileVersion", version), ("ProductName", "BAML"),
        ("ProductVersion", version), ("OriginalFilename", name + ".exe"))]
    info = VSVersionInfo(ffi=FixedFileInfo(filevers=(1,5,0,0), prodvers=(1,5,0,0),
                                          OS=0x40004, fileType=1),
                         kids=[StringFileInfo([StringTable("040904b0", strings)]),
                               VarFileInfo([VarStruct("Translation", [1033, 1200])])])
    return EXE(pyz, a.scripts, [], exclude_binaries=True, name=name,
               console=console, upx=False, strip=False, version=info,
               icon=str(root / "resources/baml.ico"))


gui = executable("BAML", False)
debug = executable("BAML-Debug", True)
bundle = COLLECT(gui, debug, a.binaries, a.datas, strip=False, upx=False, name="BAML")
