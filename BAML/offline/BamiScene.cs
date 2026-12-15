using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using UnityEngine;
using Spine.Unity;

// For a cooperating standalone Unity project with spine-unity 4.2.
// One component per scene, one binding per character/role. No live reload.
public sealed class BamiScene : MonoBehaviour {
    [Serializable] public class Entry {
        public string character, file, sha256, engine;
    }
    [Serializable] public class Session { public Entry[] files; }
    [Serializable] public class Binding {
        public string character = "ch0069", role = "spr", animationName;
        public SkeletonAnimation target;
        [NonSerialized] public SkeletonDataAsset previous;
        [NonSerialized] public SkeletonDataAsset replacement;
        [NonSerialized] public string previousAnimation;
    }
    public Binding[] bindings;
    public Material spineMaterial;
    readonly List<AssetBundle> opened = new List<AssetBundle>();
    readonly List<UnityEngine.Object> created = new List<UnityEngine.Object>();
    readonly List<Binding> active = new List<Binding>();
    string root;

    AssetBundle Read(Entry entry) {
        string path = Path.Combine(root, "BlueArchive_Data/StreamingAssets/AssetBundles", entry.file);
        byte[] bytes = File.ReadAllBytes(path);
        using (var sha = SHA256.Create()) {
            string hash = BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
            if (hash != entry.sha256) throw new InvalidDataException("BAMI hash mismatch");
        }
        var bundle = AssetBundle.LoadFromMemory(bytes);
        if (!bundle) throw new InvalidDataException("Cannot load private bundle " + entry.file);
        opened.Add(bundle);
        return bundle;
    }

    void Prepare(Binding b, Entry[] rows) {
        if (!Regex.IsMatch(b.character, @"\Ach[0-9]+\z") || (b.role!="spr" && b.role!="home") ||
            !b.target || !b.target.skeletonDataAsset || active.Any(x=>x.target==b.target))
            throw new InvalidDataException("Invalid BAMI binding");
        string id = b.character + "_" + b.role;
        string prefix = "assets-_mx-spine" + (b.role=="spr" ? "characters-" : "lobbies-") + id + "-_mxdependency-";
        var pair = rows.Where(r=>r.character==b.character && r.file.StartsWith(prefix,StringComparison.Ordinal)).ToArray();
        if (pair.Length==0) return; // No selection for this slot.
        if (pair.Length!=2 || pair.Any(r=>r.engine!=Application.unityVersion ||
            !Regex.IsMatch(r.file, @"\A"+prefix+@"(textassets|textures)-[0-9-]+_assets_all_[a-f0-9]{32}\.bundle\z")))
            throw new InvalidDataException("Version or pair mismatch " + id);
        var text = Read(pair.Single(r=>r.file.Contains("-textassets-"))).LoadAllAssets<TextAsset>();
        var pages = Read(pair.Single(r=>r.file.Contains("-textures-"))).LoadAllAssets<Texture2D>();
        string stem = b.character.ToUpperInvariant()+"_"+b.role;
        var atlas = text.Single(t=>t.name==stem+".atlas");
        var binary = text.Single(t=>t.name==stem+".skel");
        var ordered = Regex.Matches(atlas.text, @"(?m)^([^\r\n]+)\.png\r?$").Cast<Match>()
            .Select(m=>pages.Single(p=>p.name==m.Groups[1].Value)).ToArray();
        if (ordered.Length==0) throw new InvalidDataException("No atlas pages");
        var runtime = SpineAtlasAsset.CreateRuntimeInstance(atlas, ordered, spineMaterial, true);
        created.Add(runtime);
        foreach(var mat in runtime.Materials) if (mat!=spineMaterial) created.Add(mat);
        b.previous=b.target.skeletonDataAsset;
        b.previousAnimation=b.target.AnimationName;
        b.replacement=SkeletonDataAsset.CreateRuntimeInstance(binary, runtime, false);
        created.Add(b.replacement);
        b.replacement.scale=b.previous.scale;
        var data=b.replacement.GetSkeletonData(false);
        if (data==null || (!String.IsNullOrEmpty(b.animationName) && data.FindAnimation(b.animationName)==null))
            throw new InvalidDataException("Invalid skeleton or animation " + id);
        active.Add(b);
    }

    void Start() {
        var args=Environment.GetCommandLineArgs();
        int i=Array.IndexOf(args,"--bami-session");
        if (i<0) return;
        try {
            if (i+1>=args.Length || !spineMaterial) throw new InvalidDataException("Missing session or material");
            root=Path.GetFullPath(args[i+1]);
            var session=JsonUtility.FromJson<Session>(File.ReadAllText(Path.Combine(root,"session.json")));
            foreach(var b in bindings) Prepare(b,session.files);
            if(active.Count==0) throw new InvalidDataException("No matching scene slots");
            foreach(var b in active) {
                b.target.skeletonDataAsset=b.replacement;
                b.target.Initialize(true);
                if (b.target.Skeleton==null || b.target.Skeleton.Data!=b.replacement.GetSkeletonData(false))
                    throw new InvalidDataException("Binding failed");
                if(!String.IsNullOrEmpty(b.animationName)) b.target.AnimationState.SetAnimation(0,b.animationName,true);
            }
            Debug.Log("BAMI: bound " + active.Count + " scene slots from " + root);
        } catch(Exception e) { Restore(); Debug.LogException(e); }
    }

    void Restore() {
        foreach (var b in active) {
            if (!b.target || b.target.skeletonDataAsset!=b.replacement) continue;
            try {
                b.target.skeletonDataAsset=b.previous;
                b.target.Initialize(true);
                b.target.AnimationName=b.previousAnimation;
            } catch(Exception ex) { Debug.LogException(ex); }
        }
        active.Clear();
        foreach(var asset in created) if(asset) Destroy(asset);
        created.Clear();
        foreach(var bundle in opened) if(bundle) bundle.Unload(true);
        opened.Clear();
    }
    void OnDestroy() { Restore(); }
}
