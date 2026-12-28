// Sharp close-up materials for any warframe. The game lays small repeating patterns (leather,
// bronze, porcelain) over a mask while drawing. Baking that into one picture loses the fine
// grain, so this keeps the patterns separate and Warframe/Live Layers draws them.
// Reads live_layers.json from the export, and the game pictures it names. Kinds of material
// that are not in that file keep their baked pictures.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

public static class WarframeLive
{
    [Serializable] public class Layer { public int pack, bump; public float[] scale, tint, dirt; public float strength, dirtRough; }
    [Serializable] public class Sky { public string map; public float[] on, bright, deep, numbers, more; }
    [Serializable] public class Look
    {
        public string name, mask, normal, details, glow, shine;
        public bool noFourth, shade;
        public float metal, rough;
        public float[] untinted, glowLow, glowHigh;
        public Layer[] layers;
        public Sky nebula;
    }
    [Serializable] public class Recipe { public string[] packs, bumps; public Look[] materials; }

    const int Tile = 1024;
    static Material maker;

    // The materials it could make, by the name the export gave them. Empty when the export has no recipe.
    public static Dictionary<string, Material> Make(string source, string folder, Action<string> say)
    {
        var made = new Dictionary<string, Material>();
        string file = source + "/live_layers.json", live = folder + "/Live";
        if (!File.Exists(file)) { say("No live_layers.json, so the baked pictures are used"); return made; }
        var recipe = JsonUtility.FromJson<Recipe>(File.ReadAllText(file));
        var looks = recipe.materials.Where(l =>
        {
            string missing = new[] { l.mask, l.normal, l.details, l.glow, l.shine }
                .Concat(l.layers.Where(x => x.pack >= 0).Select(x => recipe.packs[x.pack])).Concat(l.layers.Select(x => recipe.bumps[x.bump]))
                .FirstOrDefault(p => !string.IsNullOrEmpty(p) && !File.Exists(p));
            if (missing != null) say("CHECK " + l.name + " keeps its baked pictures, because this one is gone: " + missing);
            return missing == null;
        }).ToList();
        if (looks.Count == 0) return made;

        Directory.CreateDirectory(live);
        foreach (string old in Directory.GetFiles(live, "*.png")) File.Delete(old);
        maker = new Material(Working("Hidden/Warframe/Make Pictures"));
        var rows = new Dictionary<string, (int columns, int rows)>();
        try
        {
            var packs = looks.SelectMany(l => l.layers).Where(l => l.pack >= 0).Select(l => l.pack).Distinct().ToList();
            var bumps = looks.SelectMany(l => l.layers).Select(l => l.bump).Distinct().ToList();
            if (packs.Count > 0) rows["TilePack"] = Stack(live + "/TilePack.png", packs.Select(p => recipe.packs[p]).ToList(), 3);
            rows["TileBump"] = Stack(live + "/TileBump.png", bumps.Select(p => recipe.bumps[p]).ToList(), 1);
            foreach (var look in looks)
            {
                maker.SetFloat("_NoFourth", look.noFourth ? 1 : 0);
                Single(live + "/" + look.name + "_Mask.png", look.mask, 0, 0);
                maker.SetVector("_Mean", new Vector4(0.5f, 0.5f, 0, 0));
                Single(live + "/" + look.name + "_Bump.png", look.normal, 1, 0);
                if (Has(look.shine)) Single(live + "/" + look.name + "_Shine.png", look.shine, 3, 0);
                var details = Has(look.details) ? Load(look.details) : null;
                maker.SetTexture("_Details", details);
                maker.SetFloat("_HasDetails", details ? 1 : 0);
                maker.SetFloat("_HasShade", details && look.shade ? 1 : 0);
                maker.SetFloat("_HasGlow", Has(look.glow) ? 1 : 0);
                Single(live + "/" + look.name + "_Detail.png", Has(look.glow) ? look.glow : look.mask, 2, 1024);
                if (details) UnityEngine.Object.DestroyImmediate(details);
            }
            AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
            foreach (string png in Directory.GetFiles(live, "*.png"))
            {
                string name = Path.GetFileNameWithoutExtension(png);
                rows.TryGetValue(name, out var grid);
                Import(live + "/" + name + ".png", name.EndsWith("Bump") ? TextureImporterFormat.BC5 : TextureImporterFormat.BC7, grid.columns, grid.rows);
            }

            var shader = Working("Warframe/Live Layers");
            Texture2D Picture(string name) { return AssetDatabase.LoadAssetAtPath<Texture2D>(live + "/" + name + ".png"); }
            Texture2DArray Tiles(string name)
            {
                var t = AssetDatabase.LoadAssetAtPath<Texture2DArray>(live + "/" + name + ".png");
                if (t == null) throw new Exception(name + ".png did not import as a stack of patterns.");
                return t;
            }
            foreach (var look in looks)
            {
                string path = folder + "/Materials/" + look.name + "_live.mat";
                var m = AssetDatabase.LoadAssetAtPath<Material>(path);
                if (m == null) AssetDatabase.CreateAsset(m = new Material(shader), path);
                m.shader = shader;
                m.SetTexture("_MainTex", AssetDatabase.LoadAssetAtPath<Texture2D>(folder + "/Textures/" + look.name + "_BaseColor.png"));
                foreach (string kind in new[] { "Mask", "Bump", "Detail" }) m.SetTexture("_" + kind, Picture(look.name + "_" + kind));
                m.SetTexture("_TileBump", Tiles("TileBump"));
                m.SetTexture("_TilePack", Tiles(packs.Count > 0 ? "TilePack" : "TileBump"));
                m.SetTexture("_Shine", Has(look.shine) ? Picture(look.name + "_Shine") : null);
                m.SetFloat("_UseShine", Has(look.shine) ? 1 : 0);
                for (int i = 0; i < 4; i++)
                {
                    var l = look.layers[i];
                    m.SetVector("_Layer" + i, new Vector4(l.pack < 0 ? -1 : packs.IndexOf(l.pack), bumps.IndexOf(l.bump), l.strength, l.dirtRough));
                    m.SetVector("_Tint" + i, Four(l.tint));
                    m.SetVector("_Dirt" + i, Four(l.dirt));
                }
                m.SetVector("_Scales01", new Vector4(look.layers[0].scale[0], look.layers[0].scale[1], look.layers[1].scale[0], look.layers[1].scale[1]));
                m.SetVector("_Scales23", new Vector4(look.layers[2].scale[0], look.layers[2].scale[1], look.layers[3].scale[0], look.layers[3].scale[1]));
                m.SetVector("_Base", Four(look.untinted));
                m.SetVector("_BaseShine", new Vector4(look.metal, look.rough, 0, 0));
                m.SetVector("_GlowLow", Four(look.glowLow));
                m.SetVector("_GlowHigh", Four(look.glowHigh));
                Pour(m, look, folder, say);
                EditorUtility.SetDirty(m);
                made[look.name] = m;
            }
            say("Live patterns for " + string.Join(", ", made.Keys) + ": " + packs.Count + " surfaces, " + bumps.Count + " grains");
        }
        finally { UnityEngine.Object.DestroyImmediate(maker); }
        return made;
    }

    // The areas somebody filled with a nebula in the color picker.
    static void Pour(Material m, Look look, string folder, Action<string> say)
    {
        var sky = look.nebula;
        bool filled = sky != null && sky.on != null && sky.on.Length == 4;
        var map = filled ? AssetDatabase.LoadAssetAtPath<Texture2D>(folder + "/Textures/" + sky.map) : null;
        if (filled && map == null) say("CHECK " + look.name + " keeps its plain colors, because the nebula picture is gone");
        m.SetFloat("_Nebula", map ? 1 : 0);
        m.SetTexture("_NebulaMap", map);
        if (!map) { m.DisableKeyword("_NEBULA"); return; }
        m.EnableKeyword("_NEBULA");
        m.SetVector("_NebulaOn", Four(sky.on));
        m.SetVector("_Bright", Four(sky.bright));
        m.SetVector("_Deep", Four(sky.deep));
        m.SetVector("_Numbers", Four(sky.numbers));
        m.SetVector("_More", Four(sky.more));
        var plain = AssetDatabase.LoadAssetAtPath<Texture2D>(folder + "/Textures/" + look.name + "_PlainColor.png");
        if (plain) m.SetTexture("_MainTex", plain);
        say("Nebula poured into " + look.name);
    }

    static bool Has(string path) { return !string.IsNullOrEmpty(path); }

    static Vector4 Four(float[] v) { return new Vector4(v[0], v[1], v[2], v.Length > 3 ? v[3] : 0); }

    static Shader Working(string name)
    {
        var shader = Shader.Find(name);
        if (shader == null) throw new Exception("The shader " + name + " is missing.");
        if (ShaderUtil.ShaderHasError(shader)) throw new Exception("The shader " + name + " has errors.");
        return shader;
    }

    static Texture2D Load(string path)
    {
        var t = new Texture2D(2, 2, TextureFormat.RGBA32, true, true) { wrapMode = TextureWrapMode.Repeat, filterMode = FilterMode.Bilinear };
        if (!t.LoadImage(File.ReadAllBytes(path))) throw new Exception("This picture can't be read: " + path);
        return t;
    }

    static void Draw(Texture2D from, int pass, int width, int height, Texture2D to, int x, int y)
    {
        var target = RenderTexture.GetTemporary(width, height, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Linear);
        Graphics.Blit(from, target, maker, pass);
        RenderTexture.active = target;
        to.ReadPixels(new Rect(0, 0, width, height), x, y);
        RenderTexture.active = null;
        RenderTexture.ReleaseTemporary(target);
    }

    static void Save(Texture2D picture, string path)
    {
        picture.Apply();
        File.WriteAllBytes(path, picture.EncodeToPNG());
        UnityEngine.Object.DestroyImmediate(picture);
    }

    // One picture through one step. A size of 0 keeps the size it has.
    static void Single(string path, string from, int pass, int size)
    {
        var picture = Load(from);
        int wide = size > 0 ? size : picture.width, high = size > 0 ? size : picture.height;
        var made = new Texture2D(wide, high, TextureFormat.RGBA32, false, true);
        Draw(picture, pass, wide, high, made, 0, 0);
        UnityEngine.Object.DestroyImmediate(picture);
        Save(made, path);
    }

    // All patterns in one file, first at the top left. A lone one is doubled, because a stack needs two.
    static (int, int) Stack(string path, List<string> files, int pass)
    {
        int count = Mathf.Max(2, files.Count), columns = count <= 8 ? 1 : count <= 16 ? 2 : 4, rows = (count + columns - 1) / columns;
        var made = new Texture2D(columns * Tile, rows * Tile, TextureFormat.RGBA32, false, true);
        for (int i = 0; i < columns * rows; i++)
        {
            var picture = Load(files[Mathf.Min(i, files.Count - 1)]);
            if (pass == 1)
            {
                var pixels = picture.GetPixels32(0);
                double r = 0, g = 0;
                foreach (var p in pixels) { r += p.r; g += p.g; }
                maker.SetVector("_Mean", new Vector4((float)(r / pixels.Length / 255), (float)(g / pixels.Length / 255), 0, 0));
            }
            Draw(picture, pass, Tile, Tile, made, i % columns * Tile, (rows - 1 - i / columns) * Tile);
            UnityEngine.Object.DestroyImmediate(picture);
        }
        Save(made, path);
        return (columns, rows);
    }

    static void Import(string path, TextureImporterFormat format, int columns, int rows)
    {
        var importer = (TextureImporter)AssetImporter.GetAtPath(path);
        var s = new TextureImporterSettings();
        importer.ReadTextureSettings(s);
        s.textureType = TextureImporterType.Default;
        s.textureShape = rows > 0 ? TextureImporterShape.Texture2DArray : TextureImporterShape.Texture2D;
        s.flipbookRows = Mathf.Max(1, rows);
        s.flipbookColumns = Mathf.Max(1, columns);
        s.sRGBTexture = false;
        s.alphaSource = TextureImporterAlphaSource.FromInput;
        s.alphaIsTransparency = false;
        s.mipmapEnabled = true;
        s.mipmapFilter = TextureImporterMipFilter.KaiserFilter;
        s.streamingMipmaps = true; // VRChat refuses a build without this, stacks included
        s.wrapMode = TextureWrapMode.Repeat;
        s.aniso = 6;
        importer.SetTextureSettings(s);
        var pc = importer.GetPlatformTextureSettings("Standalone");
        pc.overridden = true;
        pc.maxTextureSize = rows > 0 ? 16384 : 2048;
        pc.format = format;
        importer.SetPlatformTextureSettings(pc);
        importer.SaveAndReimport();
    }
}
