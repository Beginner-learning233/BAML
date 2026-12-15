import os
import tempfile
from pathlib import Path
from .path_guard import check_path, check_client


class SettingsFile:
    def __init__(self, root: Path):
        self.root = root
        self.target = root / "Config" / "settings.json"

    def read(self):
        check_path(self.target)
        try:
            return self.target.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def write(self, text, clients):
        def verify():
            check_path(self.target)
            for client in clients:
                check_client(self.root, client, require_file=False)

        verify()
        directory = self.target.parent
        directory.mkdir(parents=True, exist_ok=True)
        verify()
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                         delete=False, suffix=".tmp") as out:
            temp = Path(out.name)
            try:
                out.write(text)
                out.flush()
                os.fsync(out.fileno())
                out.close()
                verify()
                check_path(temp)
                os.replace(temp, self.target)
            finally:
                out.close()
                check_path(temp)
                temp.unlink(missing_ok=True)
