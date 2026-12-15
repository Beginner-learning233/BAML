"""Keep read-only bundled resources separate from the portable data directory."""
from dataclasses import dataclass
from pathlib import Path
import sys

from .storage.path_guard import check_path


@dataclass(frozen=True)
class Layout:
    program: Path
    assets: Path

    @property
    def data(self):
        return self.program.parent / "BAML-Data"

    def validate(self):
        check_path(self.program)
        check_path(self.data)
        if self.program == self.data or self.data.is_relative_to(self.program):
            raise ValueError("Invalid portable location")
        if self.data.exists() and not self.data.is_dir():
            raise ValueError("Invalid data directory")


def locate():
    if getattr(sys, "frozen", False):
        return Layout(Path(sys.executable).parent, Path(sys._MEIPASS))
    root = Path(__file__).absolute().parents[2]
    return Layout(root, root)


LAYOUT = locate()
