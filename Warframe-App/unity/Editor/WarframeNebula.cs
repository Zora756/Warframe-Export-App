// Skin like glass with a nebula inside, for every material the export lists in nebula.json.
// WarframeSetup calls Make() and uses these materials in place of the ordinary ones.
using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class WarframeNebula
{
    public const string ShaderName = "Warframe/Nebula";

    [Serializable] public class Sky { public string name, map; public float[] bright, deep, numbers, more; }
    [Serializable] public class Recipe { public Sky[] materials; }

    public static Dictionary<string, Material> Make(string source, string folder, Action<string> say, Dictionary<string, Material> live)
    {
        var made = new Dictionary<string, Material>();
        string file = source + "/nebula.json";
        if (!File.Exists(file)) return made; // an older export
        var recipe = JsonUtility.FromJson<Recipe>(File.ReadAllText(file));
        if (recipe.materials == null || recipe.materials.Length == 0) return made;
        var shader = Shader.Find(ShaderName);
        if (shader == null || ShaderUtil.ShaderHasError(shader)) throw new Exception("The shader " + ShaderName + " is missing or has errors.");
        foreach (var sky in recipe.materials)
        {
            if (live.TryGetValue(sky.name, out var sharp) && sharp.IsKeywordEnabled("_NEBULA")) continue; // its live patterns hold the nebula
            Texture2D Picture(string name) { return AssetDatabase.LoadAssetAtPath<Texture2D>(folder + "/Textures/" + name); }
            if (Picture(sky.map) == null || Picture(sky.name + "_Nebula.png") == null)
            {
                say("CHECK " + sky.name + " shows a still nebula, because a picture for the moving one is gone");
                continue;
            }
            string path = folder + "/Materials/" + sky.name + "_nebula.mat";
            var m = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (m == null) AssetDatabase.CreateAsset(m = new Material(shader), path);
            m.shader = shader;
            m.SetTexture("_MainTex", Picture(sky.name + "_BaseColor.png"));
            m.SetTexture("_MetallicGlossMap", Picture(sky.name + "_MetallicSmoothness.png"));
            m.SetTexture("_BumpMap", Picture(sky.name + "_Normal.png"));
            m.SetTexture("_EmissionMap", Picture(sky.name + "_Emission.png"));
            m.SetTexture("_Nebula", Picture(sky.name + "_Nebula.png"));
            m.SetTexture("_NebulaMap", Picture(sky.map));
            m.SetVector("_Bright", new Vector4(sky.bright[0], sky.bright[1], sky.bright[2], 1));
            m.SetVector("_Deep", new Vector4(sky.deep[0], sky.deep[1], sky.deep[2], 1));
            m.SetVector("_Numbers", new Vector4(sky.numbers[0], sky.numbers[1], sky.numbers[2], sky.numbers[3]));
            m.SetVector("_More", new Vector4(sky.more[0], sky.more[1], sky.more[2], sky.more[3]));
            // For people who block custom shaders: they get Standard with these.
            m.EnableKeyword("_EMISSION");
            m.EnableKeyword("_NORMALMAP");
            m.EnableKeyword("_METALLICGLOSSMAP");
            EditorUtility.SetDirty(m);
            made[sky.name] = m;
        }
        if (made.Count > 0) say("Nebula inside " + string.Join(", ", made.Keys));
        return made;
    }
}
