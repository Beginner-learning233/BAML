using UnityEngine;
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

// Attach to an active GameObject in a standalone offline test scene.
public sealed class BamlOfflineDemo : MonoBehaviour {
    [Serializable] public class Plan {
        public int schema;
        public string host, version, adapter;
        public Package[] mods;
    }
    [Serializable] public class Package { public int order; public Entry[] mappings; }
    [Serializable] public class Entry { public string target, sha256; }
    public Renderer surface;
    public string target = "demo.png";
    Texture2D loaded;
    Material instance;
    Texture original;

    void Start() {
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, "--baml-session");
        if (i < 0) return;
        try {
            string root = Path.GetFullPath(args[i+1]);
            var plan = JsonUtility.FromJson<Plan>(File.ReadAllText(Path.Combine(root, "session.json")));
            if (plan.schema != 1 || plan.host != "BAML.Offline" || plan.version != "1.0.0" ||
                plan.adapter != "texture-preview" || !surface) throw new InvalidDataException();
            if (plan.mods.Length == 0) { File.WriteAllText(Path.Combine(root,"receipt"), "clean"); return; }
            if (!Regex.IsMatch(target, @"\A[A-Za-z0-9_]+\.png\z")) throw new InvalidDataException();
            string expected = null;
            int index = 0;
            foreach (var mod in plan.mods) {
                if (mod.order != index++) throw new InvalidDataException();
                foreach (var entry in mod.mappings) {
                    if (entry.target != target) continue;
                    if (expected != null) throw new InvalidDataException();
                    expected = entry.sha256;
                }
            }
            if (string.IsNullOrEmpty(expected)) throw new InvalidDataException();
            byte[] bytes = File.ReadAllBytes(Path.Combine(root, target));
            using (var sha = SHA256.Create()) {
                if (BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant() != expected)
                    throw new InvalidDataException();
            }
            loaded = new Texture2D(2,2);
            if (!loaded.LoadImage(bytes)) throw new InvalidDataException();
            instance = surface.material;
            original = instance.mainTexture;
            instance.mainTexture = loaded;
            if (instance.mainTexture != loaded) throw new InvalidDataException();
            File.WriteAllText(Path.Combine(root,"receipt"), expected);
            Debug.Log("BAML bound " + target);
        } catch (Exception e) {
            Restore();
            Debug.LogException(e);
            Application.Quit(2);
        }
    }
    void Restore() {
        if (instance) { instance.mainTexture = original; Destroy(instance); instance = null; }
        if (loaded) { Destroy(loaded); loaded = null; }
    }
    void OnDestroy() { Restore(); }
}
