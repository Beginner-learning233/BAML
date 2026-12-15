from pathlib import Path
import sys, hashlib, re, gc
import tempfile,json,argparse
from datetime import datetime
base=Path(__file__).resolve().parent
output=base/'exports'
sys.path.insert(0,str(base/'vendor'))
import UnityPy

def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

root = Path(r'E:\YostarGames\BlueArchive_JP\BlueArchive_Data\StreamingAssets')
mods = base/'local-mods'/'CH0069'

def require(ok, message):
    if not ok:
        raise ValueError(message)

def objects(env):
    result = {}
    for obj in env.objects:
        if obj.type.name in ('Texture2D','TextAsset'):
            data = obj.read()
            key = (obj.type.name, obj.path_id, data.m_Name)
            require(key not in result, '重复对象 '+str(key))
            result[key] = data
    require(result,'资源为空')
    return result

def digest(data):
    return hashlib.sha256(data).digest()

def version(data):
    match = re.search(rb'\d+\.\d+\.\d+',data[:64])
    require(match,'Spine 版本无法识别')
    return match.group()

def raw(obj):
    return obj.m_Script.encode('utf8','surrogateescape')

def test_pair(source, target, pages, textures,stage):
    before=[sha(source),sha(target)]
    old = UnityPy.load(source.read_bytes())
    new = UnityPy.load(target.read_bytes())
    src, dst = objects(old), objects(new)
    require(src.keys()==dst.keys(),'对象名称或编号不同')
    expected = {}
    for key, obj in src.items():
        kind, _, name = key
        out = dst[key]
        if kind=='Texture2D':
            img = obj.image.convert('RGBA')
            expected[key] = digest(img.tobytes())
            require(name not in textures,'贴图重名')
            textures[name] = img.size
            out.set_image(img,target_format=4)
            del img
        else:
            data = raw(obj)
            if name.endswith('.skel'):
                require(version(data)==version(raw(out)),'Spine 版本不同')
            elif name.endswith('.atlas'):
                entries = re.findall(r'(?m)^([^\r\n]+)\.png\s*\nsize:\s*(\d+),\s*(\d+)',obj.m_Script)
                require(entries,'无法识别图集')
                for page,w,h in entries:
                    require(page not in pages,'图集重名')
                    pages[page]=(int(w),int(h))
            expected[key] = digest(data)
            out.m_Script = obj.m_Script
        out.save()
    blob = new.file.save(packer='lz4')
    if stage:
        path=stage/target.name
        with path.open('xb') as stream:
            stream.write(blob)
        require(sha(path)==digest(blob).hex(),'写入校验失败')
        blob=path.read_bytes()
    reread = UnityPy.load(blob)
    require(reread.file.version_engine==new.file.version_engine,'引擎版本变化')
    actual = objects(reread)
    require(actual.keys()==src.keys(),'回读对象不完整')
    for key,obj in actual.items():
        if key[0]=='Texture2D':
            image = obj.image.convert('RGBA')
            require(image.size==textures[key[2]],'尺寸变化')
            value = image.tobytes()
            del image
        else:
            value = raw(obj)
        require(digest(value)==expected[key],'回读内容不同 '+key[2])
        del value
    print('回读通过',old.file.version_engine,'->',new.file.version_engine,', '.join(k[2] for k in src),flush=True)

    require(before==[sha(source),sha(target)],'输入文件出现变化')
    return dict(source=str(source),original=str(target),source_sha256=before[0],
                original_sha256=before[1],file=target.name,sha256=digest(blob).hex(),
                size=len(blob),objects=sorted(k[2] for k in src),engine=new.file.version_engine)

def catalog():
    from collections import defaultdict
    indexes=[(root/p).read_bytes() for p in ['catalog_Remote.bin','AssetBundles/Catalog/BundlePackingInfo.bytes']]
    indexes=[set(re.findall(rb'assets-_mx-spine(?:characters|lobbies)-[a-zA-Z0-9_-]+[.]bundle',b)) for b in indexes]
    available=defaultdict(list)
    for file in (root/'AssetBundles').glob('*.bundle'):
        if 'spinecharacters-' in file.name or 'spinelobbies-' in file.name:
            available[file.name.rsplit('_',1)[0]].append(file)
    return indexes,available

def plan(folder,lookup):
    indexes,available=lookup
    files=sorted(folder.glob('*.bundle'))
    require(len(files)==4,'仅支持四包组合，当前文件数 '+str(len(files)))
    pairs=[]
    roles=set()
    ids=set()
    for source in files:
        prefix=source.name.rsplit('_',1)[0]
        match=re.fullmatch(r'assets-_mx-spine(characters|lobbies)-([a-z0-9_]+)_(spr|home)-_mxdependency-(textures|textassets)-[\d-]+_assets_all',prefix)
        require(match,'不支持的命名 '+source.name)
        group,code,role,kind=match.groups()
        require((group,role) in [('characters','spr'),('lobbies','home')],'资源类型错误')
        roles.add((role,kind))
        ids.add(code)
        candidates=available.get(prefix,[])
        matches=[f for f in candidates if all(f.name.encode() in b for b in indexes)]
        require(len(matches)==1,'索引无法唯一定位 '+prefix)
        pairs.append((source,matches[0]))
    require(len(ids)==1 and len(roles)==4,'角色编号不统一或资源重复')
    return ids.pop(),pairs

def run(mods,stage=None):
    code,pairs=plan(mods,catalog())
    print('角色',code,flush=True)
    records=[]
    pages,textures={},{}
    for source,target in pairs:
        records.append(test_pair(source,target,pages,textures,stage))
        gc.collect()
    extra=set(textures)-set(pages)
    require(all(n.upper().startswith('FX_TEX') for n in extra),'未识别的独立贴图 '+str(extra))
    if extra:
        print('已独立回读校验的特效贴图',sorted(extra))
    require(pages=={k:v for k,v in textures.items() if k not in extra} and len(pages)>0,'图集与贴图不符 '+str((pages,textures)))
    names=[name for r in records for name in r['objects']]
    for suffix in ('spr','home'):
        for ext in ('atlas','skel'):
            require(any(n.lower().endswith('_'+suffix+'.'+ext) for n in names),'缺少动画或图集 '+suffix+' '+ext)
    print(len(pages),'张贴图与图集尺寸一致。离线测试通过，游戏内加载未验证。',flush=True)
    if stage:
        report=dict(character=code,created=datetime.now().isoformat(),game_tested=False,textures=textures,files=records)
        (stage/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    return code

def export(mods):
    output.mkdir(exist_ok=True)
    require(output.resolve().parent==base,'输出目录不能指向项目外')
    with tempfile.TemporaryDirectory(dir=output,prefix='.partial-') as tmp:
        stage=Path(tmp)
        code=run(mods,stage)
        final=output/datetime.now().strftime(code+'-%Y%m%d-%H%M%S-%f')
        stage.rename(final)
    print('独立导出完成',final,flush=True)
    return final

def verify(folder):
    files=json.loads((folder/'manifest.json').read_text(encoding='utf8'))['files']
    require(len(files)==4 and len({r['file'] for r in files})==4,'清单不完整')
    for record in files:
        path=folder/record['file']
        require(path.resolve().parent==folder.resolve() and path.suffix=='.bundle','路径无效')
        require(sha(path)==record['sha256'],'校验失败 '+path.name)
    print('四个导出文件的 SHA-256 均与清单一致。')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path,nargs='?',default=mods)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--export',action='store_true')
    mode.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    if args.verify:
        verify(args.folder)
    elif args.export:
        export(args.folder)
    else:
        run(args.folder)
