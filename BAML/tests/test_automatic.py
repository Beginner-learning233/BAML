from pathlib import Path
from threading import Event
from types import SimpleNamespace
import json
import pytest
from baml.mods import deployment as d, mika
from baml.launcher import automatic as a
from baml.config.manager import Manager, Settings
from baml.config.presets import Presets
from baml.mods.manager import Repository


@pytest.fixture
def example(tmp_path,monkeypatch):
    root=tmp_path/'Data'
    game=tmp_path/'Game'
    target=game/'BlueArchive_Data/StreamingAssets/AssetBundles'
    target.mkdir(parents=True)
    (game/'BlueArchive.exe').touch()
    for f in ('manifest.json','game-launcher-config.json'):
        (game/f).write_text('{"version":"1.75.0"}')
    (target.parent/'catalog').write_bytes(b'catalog')
    monkeypatch.setattr(d,'INDEXES',{'catalog':mika.sha(target.parent/'catalog')})
    cache=root/'AutoAssets'/d.VERSION
    cache.mkdir(parents=True)
    packs={}
    for c in ['ch0069','ch0139']:
        files={}
        for i in range(4):
            n=f'{c}-{i}.bundle'
            (target/n).write_bytes(n.encode())
            (cache/n).write_bytes(b'mod'+n.encode())
            files[n]=[mika.sha(target/n),mika.sha(cache/n)]
        packs[c]=dict(files=files,source={'id':c})
    monkeypatch.setattr(d,'PACKS',packs)
    return d.Deployment(root,game,lambda:None)


@pytest.mark.parametrize('codes',[set(),{'ch0139'},{'ch0069'},{'ch0139','ch0069'}])
def test_combinations(example,codes):
    t=example
    t.begin(codes)
    assert sum(t.inspect().values())==4*len(codes)
    assert d.pending(t.root)
    with pytest.raises(ValueError): t.begin(codes)
    t.finish()
    assert not any(t.inspect().values()) and not d.pending(t.root)


def test_existing_mika_and_rollback(example):
    t=example
    t.begin({'ch0069'})
    t.journal.unlink()
    before=t.begin({'ch0139'})
    assert sum(before.values())==4
    t.finish(before)
    assert t.inspect()==before
    t.begin({'ch0139','ch0069'})
    t.finish()
    assert not any(t.inspect().values())


@pytest.mark.parametrize('issue',['backup','unknown','index','version','conversion','busy'])
def test_unsafe(example,issue):
    t=example
    t.begin(set())
    t.finish()
    n=next(iter(t.files))
    if issue=='busy': t.idle=lambda:(_ for _ in ()).throw(ValueError('busy'))
    else:
        p=dict(backup=t.backup(n),unknown=t.target/n,index=t.assets/'catalog',
               version=t.game/'manifest.json',conversion=t.cache/n)[issue]
        p.write_bytes(b'{}')
    before=[mika.sha(t.target/n) for n in t.files]
    with pytest.raises((ValueError,KeyError)): t.begin(set(d.PACKS))
    assert before==[mika.sha(t.target/n) for n in t.files]
    assert not d.pending(t.root)


def test_midwrite(example,monkeypatch):
    t=example
    copy=mika.copy_checked
    def fault(src,dst,*args):
        if src.parent==t.cache and dst.name=='ch0139-1.bundle': raise OSError('disk full')
        copy(src,dst,*args)
    monkeypatch.setattr(mika,'copy_checked',fault)
    with pytest.raises(OSError): t.begin(set(d.PACKS))
    assert not any(t.inspect().values()) and not d.pending(t.root)


def test_recover_after_restart(example):
    t=example
    t.begin(set(d.PACKS))
    n=next(iter(t.files))
    (t.target/n).write_bytes(b'updated')
    with pytest.raises(ValueError): t.finish()
    assert d.pending(t.root) and (t.target/n).read_bytes()==b'updated'
    (t.target/n).write_bytes(t.backup(n).read_bytes())
    d.Deployment(t.root,t.game,t.idle).finish()
    assert not any(t.inspect().values()) and not d.pending(t.root)


@pytest.mark.parametrize('cancel,seen',[(True,False),(False,True),(False,False)])
def test_monitor(cancel,seen):
    event=Event()
    if cancel:event.set()
    ticks=[0]
    msgs=[]
    def scan():
        n=ticks[0]
        if seen and n in (3,4,7):return {a.GAME}
        if n<2 or seen and n>7:return {a.LAUNCHER}
        return set()
    assert a.observe(msgs.append,event,scan,lambda:ticks[0],lambda _:ticks.__setitem__(0,ticks[0]+1))==seen
    assert ticks[0]>=(13 if seen else 7 if cancel else 305)
    assert msgs[-1]=='modClosing'


def test_bad_selection():
    snap=SimpleNamespace(damaged=False,warnings=[],rule_errors=[],analysis=SimpleNamespace(
        collisions=[],problems=[]),records=[SimpleNamespace(id='m',name='unknown',hashes={})],enabled={'m'})
    with pytest.raises(ValueError):d.enabled(snap)


@pytest.mark.parametrize('fail',[False,True])
def test_launcher(example,monkeypatch,fail):
    t=example
    manager=Manager(t.root)
    manager.save(Settings(game_dir=str(t.game)))
    p=Presets(Repository(manager))
    monkeypatch.setattr(a,'command',lambda m:[a.LAUNCHER])
    monkeypatch.setattr(a,'processes',lambda:set())
    monkeypatch.setattr(d,'enabled',lambda s:set(d.PACKS))
    def launch(args):
        assert all(t.inspect().values())
        if fail: raise OSError('denied')
    monkeypatch.setattr(a,'spawn',launch)
    monkeypatch.setattr(a,'observe',lambda *args:True)
    worker=a.AutoThread(p)
    worker.run()
    assert bool(worker.error)==fail, worker.error
    assert not any(t.inspect().values()) and not d.pending(t.root)
