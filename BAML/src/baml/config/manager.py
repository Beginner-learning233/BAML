import json
from dataclasses import asdict, dataclass, field
from .privacy import sensitive
from ..storage.filesystem import SettingsFile
from ..storage.vault import Vault
from ..storage.path_guard import check_client, check_game
from ..storage.workspace import external_root, inspect_tree


@dataclass(frozen=True)
class Settings:
    version: int = 1
    language: str = "zh_CN"
    client: str = ""
    arguments: str = field(default="", repr=False)
    geometry: str = ""
    external: str = ""
    game_dir: str = ""

    def validate(self):
        if (type(self.version) is not int or self.version != 1
                or self.language not in ("zh_CN", "en_US")
                or not all(isinstance(s, str) for s in
                           (self.client, self.arguments, self.geometry, self.external, self.game_dir))
                or len(self.geometry) > 4096 or len(self.arguments) > 32767
                or any(c not in "0123456789abcdef" for c in self.geometry)
                or len(self.geometry) % 2):
            raise ValueError("配置格式异常 / Invalid settings")


class Manager:
    def __init__(self, root):
        self.file = SettingsFile(root)
        self.original = self.file.read()
        if self.original is None:
            self.current = Settings()
        else:
            obj = json.loads(self.original)
            if isinstance(obj, dict):
                obj.setdefault("external", "")
                obj.setdefault("game_dir", "")
            if not isinstance(obj, dict) or set(obj) != set(asdict(Settings())):
                raise ValueError("配置字段异常 / Invalid configuration keys")
            self.current = Settings(**obj)
        self.current.validate()
        check_client(root, self.current.client, False)
        check_game(root, self.current.game_dir, False)

    def save(self, settings, progress=lambda count: None):
        settings.validate()
        check_client(self.file.root, settings.client, settings.client != self.current.client)
        check_game(self.file.root, settings.game_dir, settings.game_dir != self.current.game_dir)
        changed = (settings.external != self.current.external or settings.client != self.current.client
                   or settings.game_dir != self.current.game_dir)
        inventory = None
        if settings.external and changed:
            path = external_root(self.file.root, settings)
            if settings.external != self.current.external:
                inventory = inspect_tree(path, progress)
        if self.file.read() != self.original:
            raise ValueError("配置已在其他窗口更改，请重新打开 / Settings changed, reopen BAML")
        payload = asdict(settings)
        if sensitive(settings.arguments):
            payload["arguments"] = ""
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        with Vault(self).lock():
            if settings.external and changed:
                external_root(self.file.root, settings)
            check_game(self.file.root, settings.game_dir, False)
            self.file.write(text, (self.current.client, settings.client))
        self.current, self.original = settings, text
        return inventory
