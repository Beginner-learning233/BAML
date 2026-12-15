"""Fixed paths only. All writes occur inside Vault.transaction()."""
import os
from uuid import uuid4

from .filesystem import SettingsFile
from .path_guard import check_path


class PresetFile(SettingsFile):
    filename = "presets.json"

    def __init__(self, vault):
        super().__init__(vault.root)
        self.vault = vault
        self.target = self.root / "Config" / self.filename

    def read_bytes(self):
        self.vault.validate()
        check_path(self.target)
        try:
            return self.target.read_bytes()
        except FileNotFoundError:
            return None

    def commit(self, text, original, recovery=False):
        if self.read_bytes() != original:
            raise ValueError("配置已变更，请刷新 / Configuration changed, refresh")
        if recovery:
            backup = self.target.with_name(f"{self.target.stem}.bad-{uuid4().hex}.json")
            check_path(backup)
            with backup.open("xb") as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
        self.vault.validate()
        self.write(text, [self.vault.manager.current.client])
