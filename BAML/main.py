import json
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).absolute().parent / "src"))

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QIcon
from baml import __version__
from baml.config.manager import Manager, Settings
from baml.runtime import LAYOUT
from baml.ui.main_window import Window


def output(**fields):
    if sys.stdout is not None:
        print(json.dumps(dict(version=__version__, **fields)), flush=True)


def main():
    options = sys.argv[1:]
    if options == ["--version"]:
        output()
        return 0
    if options not in ([], ["--self-test"]):
        output(error="Expected --version or --self-test")
        return 2
    testing = bool(options)
    app = QApplication(["BAML"])
    app.setApplicationName("BAML")
    app.setApplicationVersion(__version__)
    stage = "layout"
    try:
        LAYOUT.validate()
        stage = "settings"
        manager = Manager(LAYOUT.data)
        stage = "resources"
        icon = QIcon(str(LAYOUT.assets / "resources" / "baml.ico"))
        if icon.pixmap(32, 32).isNull():
            raise ValueError("Missing icon")
        app.setWindowIcon(icon)
        window = Window(manager)
        if testing:
            stage = "self-test"
            example = LAYOUT.assets / "examples" / "config.example.json"
            Settings(**json.loads(example.read_text("utf-8"))).validate()
            if set(window.translations["en_US"]) != set(window.translations["zh_CN"]):
                raise ValueError("Locale mismatch")
            # Exercise the actual GUI without saving geometry or invoking any actions.
            from PySide6.QtCore import QTimer
            from PySide6.QtCore import Qt
            window.setAttribute(Qt.WA_DontShowOnScreen)
            window.show()
            app.processEvents()
            for index in (0, 1):
                window.language.setCurrentIndex(index)
                if window.grab().isNull():
                    raise ValueError("Render failed")
            window.hide()
            QTimer.singleShot(0, lambda: app.exit(0))
            result = app.exec()
            output(ok=result == 0, frozen=bool(getattr(sys, "frozen", False)),
                   platform=app.platformName(), language=manager.current.language,
                   configured=manager.original is not None)
            return result
    except Exception:
        output(ok=False, error=stage)
        if not testing:
            QMessageBox.critical(None, "BAML", "启动失败，请检查程序目录、配置和资源。\n"
                                 "Check the installation, settings and resources.\n" + stage)
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
