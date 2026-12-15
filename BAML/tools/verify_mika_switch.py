import tempfile, shutil, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from baml.mods import mika as m
with tempfile.TemporaryDirectory() as tmp:
    game=Path(tmp)/'Game'
    backup=Path(tmp)/'Backups'
    path='BlueArchive_Data/StreamingAssets/AssetBundles'
    assets=game/path
    assets.mkdir(parents=True)
    for config in ("manifest.json", "game-launcher-config.json"):
        (game / config).write_text('{"version":"1.75.0"}')
    for name in m.FILES:
        original = m.BACKUP/name
        shutil.copyfile(original if original.exists() else m.GAME/path/name, assets/name)
    def run(action):
        m.switch(action,game,m.MOD,backup,lambda game: None)
    def verify(index):
        assert all(m.sha(assets/n)==pair[index] for n,pair in m.FILES.items())
    run("backup")
    original=m.copy_checked
    def fault(src,dst,*args):
        if dst.name==list(m.FILES)[2] and src.parent==m.MOD: raise OSError("forced")
        original(src,dst,*args)
    with patch.object(m,"copy_checked",fault):
        try: run("apply")
        except OSError as exc: assert str(exc)=="forced"
        else: raise AssertionError
    verify(0)
    run("apply")
    verify(1)
    run("apply")
    run("restore")
    verify(0)
    (assets/next(iter(m.FILES))).write_bytes(b"unknown")
    try: run("apply")
    except ValueError: pass
    else: raise AssertionError
    print("PASS apply, repeat, restore, rollback, reject unknown")
