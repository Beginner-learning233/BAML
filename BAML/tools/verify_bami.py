"""End-to-end local test with the active preset. Never starts a game."""
import os
import sys
from pathlib import Path
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from main import QApplication, Window, Manager, LAYOUT, QMessageBox
from PySide6.QtCore import QTimer
app=QApplication([])
w=Window(Manager(LAYOUT.data))
bar=w.launcher
def finish(box):
    print(box.text(), flush=True)
    passed = box.icon()==QMessageBox.Information and "True True" in box.text() and bar.worker is None
    QTimer.singleShot(0,lambda:app.exit(0 if passed else 2))
    return 0
QMessageBox.exec=finish
def start():
    bar.bami.click()
    if bar.worker is None:
        app.exit(3)
QTimer.singleShot(1,start)
QTimer.singleShot(360000,lambda:app.exit(4))
sys.exit(app.exec())
