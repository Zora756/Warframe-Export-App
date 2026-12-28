// The Quest and phone version of an avatar, from the folder quest_prep.py wrote.
// WarframeSetup builds it like any export; this then gives it VRChat's mobile shader,
// sets the picture sizes for Android, and says what rank and download size it gets.
// Nothing is uploaded. Menu: Warframe > Bring in a Quest version...
using System;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using VRC.SDKBase.Validation.Performance;
using VRC.SDKBase.Validation.Performance.Stats;

public static class WarframeQuest
{
    const string Log = "Reports/quest_log.txt";
    static readonly StringBuilder log = new StringBuilder();

    static void Say(string text)
    {
        log.AppendLine(text);
        Debug.Log("[Quest] " + text);
        File.WriteAllText(Log, log.ToString());
    }

    [MenuItem("Warframe/Bring in a Quest version...", priority = 3)]
    static void Choose()
    {
        string folder = EditorUtility.OpenFolderPanel("Choose a Quest version", Path.GetFullPath("../Rigged"), "");
        if (folder != "") Run(folder);
    }

    [MenuItem("Warframe/Bring in the newest Quest version", priority = 4)]
    public static void Newest()
    {
        var newest = Directory.GetDirectories("../Rigged").Select(d => d + "/Quest").Where(d => File.Exists(d + "/moving_parts.json"))
            .OrderByDescending(d => File.GetLastWriteTimeUtc(d + "/moving_parts.json")).FirstOrDefault();
        if (newest == null) Say("PROBLEM: No export has a Quest version yet.");
        else Run(newest);
    }

    // For runs without a window: -executeMethod WarframeQuest.Batch -quest <folder>
    public static void Batch()
    {
        var args = Environment.GetCommandLineArgs();
        bool fine = Run(args[Array.IndexOf(args, "-quest") + 1]);
        EditorApplication.Exit(fine ? 0 : 1);
    }

    public static bool Run(string source)
    {
        log.Clear();
        Directory.CreateDirectory("Reports");
        try
        {
            WarframeSetup.Run(source);
            string made = File.ReadAllText("Reports/warframe_log.txt");
            Say(made.Replace("FINISHED", "Avatar made").TrimEnd()); // only the last line may say finished
            if (!made.Contains("FINISHED")) throw new Exception("The avatar could not be built.");
            string name = WarframeSetup.Current, folder = "Assets/Warframes/" + name;
            var avatar = GameObject.Find(name);
            var skins = avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true);

            bool bothSides = skins.SelectMany(s => s.sharedMaterials).Any(m => m.shader.name.Contains("Double")
                || (m.HasProperty("_Cull") && m.GetFloat("_Cull") == 0));
            var material = MakeMaterial(folder, bothSides);
            foreach (var skin in skins) skin.sharedMaterials = skin.sharedMaterials.Select(_ => material).ToArray();
            EditorSceneManager.SaveScene(avatar.scene);
            AssetDatabase.SaveAssets();

            var stats = new AvatarPerformanceStats(true); // true: judged as a phone avatar
            AvatarPerformance.CalculatePerformanceStats(avatar.name, avatar, stats, true);
            Say("Phone rank: " + stats.GetPerformanceRatingForCategory(AvatarPerformanceCategory.Overall));
            foreach (AvatarPerformanceCategory c in Enum.GetValues(typeof(AvatarPerformanceCategory)))
                if (c != AvatarPerformanceCategory.None && c != AvatarPerformanceCategory.AvatarPerformanceCategoryCount
                    && stats.GetPerformanceRatingForCategory(c) > PerformanceRating.Excellent)
                    Say("  " + c + ": " + stats.GetPerformanceRatingForCategory(c));
            Say("Triangles " + stats.polyCount + ", bones " + stats.boneCount + ", materials " + stats.materialCount
                + ", texture megabytes " + stats.textureMegabytes);
            Picture(avatar);
            Measure(avatar, name);
            Say("QUEST FINISHED");
            return true;
        }
        catch (Exception error)
        {
            Say("PROBLEM: " + error.Message);
            Debug.LogException(error);
            return false;
        }
    }

    // Front, back and head with the phone shader, for the app to show.
    static void Picture(GameObject avatar)
    {
        const int size = 800;
        var camera = new GameObject("Look").AddComponent<Camera>();
        var target = new RenderTexture(size, size, 24) { antiAliasing = 8 };
        var sheet = new Texture2D(size * 3, size, TextureFormat.RGB24, false);
        camera.enabled = false;
        camera.targetTexture = target;
        camera.fieldOfView = 35;
        camera.nearClipPlane = 0.02f;
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = new Color(0.45f, 0.5f, 0.53f);
        var shots = new[] { (1.05f, new Vector3(1.1f, 0.2f, 3.8f)), (1.05f, new Vector3(-1.1f, 0.2f, -3.8f)), (1.65f, new Vector3(0.3f, 0.1f, 1)) };
        for (int i = 0; i < shots.Length; i++)
        {
            var middle = new Vector3(0, shots[i].Item1, 0);
            camera.transform.position = middle + shots[i].Item2;
            camera.transform.LookAt(middle);
            camera.Render();
            RenderTexture.active = target;
            sheet.ReadPixels(new Rect(0, 0, size, size), i * size, 0);
        }
        sheet.Apply();
        File.WriteAllBytes("Reports/warframe_look.png", sheet.EncodeToPNG());
        RenderTexture.active = null;
        UnityEngine.Object.DestroyImmediate(camera.gameObject);
    }

    static Material MakeMaterial(string folder, bool bothSides)
    {
        var shader = Shader.Find("VRChat/Mobile/Toon Standard");
        if (shader == null) throw new Exception("VRChat's mobile shader is missing from this project.");
        Texture2D Picture(string kind, int size, TextureImporterFormat format)
        {
            string path = Directory.GetFiles(folder + "/Textures", "*_" + kind + ".png").FirstOrDefault()?.Replace('\\', '/');
            if (path == null) return null;
            var importer = (TextureImporter)AssetImporter.GetAtPath(path);
            var android = importer.GetPlatformTextureSettings("Android");
            android.overridden = true;
            android.maxTextureSize = size;
            android.format = format;
            importer.SetPlatformTextureSettings(android);
            importer.SaveAndReimport();
            return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        }

        string at = folder + "/Materials/Quest.mat";
        AssetDatabase.DeleteAsset(at);
        var material = new Material(shader);
        material.SetFloat("_Culling", bothSides ? 0 : 2);
        material.SetTexture("_MainTex", Picture("BaseColor", 2048, TextureImporterFormat.ASTC_6x6));
        var normal = Picture("Normal", 1024, TextureImporterFormat.ASTC_5x5);
        if (normal) { material.SetTexture("_BumpMap", normal); material.EnableKeyword("USE_NORMAL_MAPS"); }
        var metal = Picture("MetallicSmoothness", 1024, TextureImporterFormat.ASTC_6x6);
        if (metal)
        {
            material.SetTexture("_MetallicMap", metal);
            material.SetTexture("_GlossMap", metal); // metal in red, smoothness in alpha
            material.SetFloat("_MetallicStrength", 1);
            material.SetFloat("_GlossStrength", 0.6f);
            material.EnableKeyword("USE_SPECULAR");
        }
        var glow = Picture("Emission", 1024, TextureImporterFormat.ASTC_6x6);
        if (glow)
        {
            material.SetTexture("_EmissionMap", glow);
            material.SetColor("_EmissionColor", Color.white);
        }
        material.enableInstancing = true;
        AssetDatabase.CreateAsset(material, at);
        return material;
    }

    // Packs the avatar for Android twice, to check both sizes an upload is held to:
    // the download (the packed file) and the same thing unpacked.
    static void Measure(GameObject avatar, string name)
    {
        // The SDK warns about "the last thing it built", from any project on this PC, even a
        // PC avatar. After a change to Android that is a false alarm, so forget that file.
        EditorPrefs.DeleteKey("currentBuildingAssetBundlePath");
        if (!BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.Android, BuildTarget.Android))
        {
            Say("Unity's Android support is not installed, so the download size is unknown.");
            return;
        }
        string prefab = "Assets/Warframes/" + name + "/" + name + ".prefab";
        var copy = UnityEngine.Object.Instantiate(avatar);
        PrefabUtility.SaveAsPrefabAsset(copy, prefab);
        UnityEngine.Object.DestroyImmediate(copy);
        float Packed(string output, BuildAssetBundleOptions how)
        {
            Directory.CreateDirectory(output);
            var bundle = new AssetBundleBuild { assetBundleName = "quest", assetNames = new[] { prefab } };
            if (BuildPipeline.BuildAssetBundles(output, new[] { bundle }, how | BuildAssetBundleOptions.ForceRebuildAssetBundle,
                    BuildTarget.Android) == null) throw new Exception("Unity could not pack the avatar for Android.");
            return new FileInfo(output + "/quest").Length / 1048576f;
        }
        float download = Packed("Temp/QuestSize", BuildAssetBundleOptions.None);
        float unpacked = Packed("Temp/QuestUnpacked", BuildAssetBundleOptions.UncompressedAssetBundle);
        AssetDatabase.DeleteAsset(prefab);
        Say("Android download size about " + download.ToString("F1") + " MB of 10 allowed, "
            + unpacked.ToString("F1") + " MB of 40 unpacked");
        if (download > 10 || unpacked > 40) throw new Exception("The Quest version is too big for VRChat to accept.");
    }
}
