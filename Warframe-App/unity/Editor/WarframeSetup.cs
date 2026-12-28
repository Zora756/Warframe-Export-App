// Turns any export from the Warframe app into a VRChat avatar in a scene of its own.
// Menu: Warframe > Bring in the newest export, or Bring in an export... to choose a folder.
// Reads moving_parts.json, or my_movement.json when choices were saved on the movement page.
// Safe to run again: it starts over from the export each time. Nothing is uploaded.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.Animations;
using UnityEditor.SceneManagement;
using UnityEngine;
using VRC.Dynamics;
using VRC.SDK3.Avatars.Components;
using VRC.SDK3.Avatars.ScriptableObjects;
using VRC.SDK3.Dynamics.PhysBone.Components;
using VRC.SDKBase.Validation.Performance;
using VRC.SDKBase.Validation.Performance.Stats;

public static class WarframeSetup
{
    // --- What the Blender step wrote. Its directions: x to the left, y to the back, z up ---

    [Serializable] public class Strand { public string root, hangsFrom; public string[] bones, touches; public float[] end; public float radius, length; }
    [Serializable] public class Part
    {
        public string name, place, kind, show;
        public float floppiness, pull, spring, stiffness, gravity, gravityFalloff, immobile, limit;
        public Strand[] strands;
        [NonSerialized] public bool shown; // a menu button part that starts on
    }
    [Serializable] public class Shape { public string name, bone; public float[] a, b; public float radius; }
    [Serializable] public class Movement { public int version; public string name; public float[] headAt; public Part[] parts; public Shape[] shapes; public Toggle[] toggles; public string[] glow; public Piece[] pieces; public float[] view; }
    // A piece the person wants to be able to take off from the menu. It starts on.
    [Serializable] public class Piece { public string name, mesh; public bool button; }
    // A piece with its own menu button, told apart by its materials instead of by bones of its own.
    [Serializable] public class Toggle { public string name; public string[] materials; }

    const string RiggedFolder = "../Rigged";
    const string Prefix = "Warframe ";
    const string CurrentFile = "Reports/current_warframe.txt";
    static readonly StringBuilder log = new StringBuilder();
    static Dictionary<string, Material> live = new Dictionary<string, Material>();
    static HashSet<string> energy = new HashSet<string>(); // materials in the energy color

    // The name of the last warframe brought in, which is also its folder and scene name.
    public static string Current { get { return File.Exists(CurrentFile) ? File.ReadAllText(CurrentFile).Trim() : ""; } }
    public static string ScenePath { get { return FolderOf(Current) + "/" + Current + ".unity"; } }
    static string FolderOf(string name) { return "Assets/Warframes/" + name; }

    static void Say(string text)
    {
        log.AppendLine(text);
        Debug.Log("[Warframe] " + text);
    }

    [MenuItem("Warframe/Bring in the newest export", priority = 1)]
    public static void Newest()
    {
        var newest = Directory.GetDirectories(RiggedFolder).Where(d => File.Exists(d + "/moving_parts.json"))
            .OrderByDescending(d => File.GetLastWriteTimeUtc(d + "/moving_parts.json")).FirstOrDefault();
        if (newest == null) Debug.LogError("[Warframe] No export in Rigged has a moving_parts.json. Export the warframe again first.");
        else Run(newest);
    }

    [MenuItem("Warframe/Bring in an export...", priority = 2)]
    static void Choose()
    {
        string folder = EditorUtility.OpenFolderPanel("Choose an export", Path.GetFullPath(RiggedFolder), "");
        if (folder != "") Run(folder);
    }

    public static void Run(string source)
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode) return;
        Directory.CreateDirectory("Reports");
        log.Clear();
        try
        {
            source = Path.GetFullPath(source);
            string choices = source + "/my_movement.json", guesses = source + "/moving_parts.json";
            if (!File.Exists(guesses)) throw new Exception("There is no moving_parts.json in " + source + ". Export the warframe again first.");
            var movement = JsonUtility.FromJson<Movement>(File.ReadAllText(File.Exists(choices) ? choices : guesses));
            string fbx = Directory.GetFiles(source, "*_avatar.fbx").FirstOrDefault();
            if (fbx == null) throw new Exception("There is no avatar .fbx in " + source);
            string name = Path.GetFileName(fbx).Replace("_avatar.fbx", "");
            Say(name + " from " + source + ", movement " + (File.Exists(choices) ? "as you chose" : "as guessed"));

            KeepOpenScene();
            Directory.CreateDirectory(FolderOf(name) + "/Textures");
            Directory.CreateDirectory(FolderOf(name) + "/Materials");
            string model = FolderOf(name) + "/" + name + "_avatar.fbx";
            File.Copy(fbx, model, true);
            foreach (string old in Directory.GetFiles(FolderOf(name) + "/Textures", "*.png"))
                if (!File.Exists(source + "/textures/" + Path.GetFileName(old))) AssetDatabase.DeleteAsset(old.Replace('\\', '/'));
            foreach (string file in Directory.GetFiles(source + "/textures", "*.png"))
                if (!file.EndsWith("_PlainEmission.png") && !file.EndsWith("_PlainMetallicSmoothness.png")) // only for Quest
                File.Copy(file, FolderOf(name) + "/Textures/" + Path.GetFileName(file), true);
            AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
            SetUpTextures(name);
            SetUpModel(model);
            energy = new HashSet<string>(movement.glow ?? new string[0]);
            live = WarframeLive.Make(source, FolderOf(name), Say);
            foreach (var sky in WarframeNebula.Make(source, FolderOf(name), Say, live)) live[sky.Key] = sky.Value;

            var scene = EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);
            // Light from the front, with a soft fill, so the pictures show the warframe properly.
            foreach (var light in UnityEngine.Object.FindObjectsOfType<Light>()) light.transform.rotation = Quaternion.Euler(40, 150, 0);
            RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
            RenderSettings.ambientLight = new Color(0.45f, 0.48f, 0.52f);
            var asset = AssetDatabase.LoadAssetAtPath<GameObject>(model);
            var avatar = (GameObject)PrefabUtility.InstantiatePrefab(asset);
            PrefabUtility.UnpackPrefabInstance(avatar, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);
            avatar.name = name;
            avatar.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            var bones = Bones(avatar);
            CheckBones(bones, movement);

            var hidden = BuildMeshes(avatar, bones, movement, name);
            AddPhysics(avatar, bones, movement, hidden);
            AdjustHips(avatar, name);
            FitTextures(avatar);
            var descriptor = avatar.AddComponent<VRCAvatarDescriptor>(); if (!avatar.GetComponent<VRC.Core.PipelineManager>()) avatar.AddComponent<VRC.Core.PipelineManager>(); // the VRChat window needs it to upload
            // Most warframes have no eyes, so the export works this out from the head's shape.
            descriptor.ViewPosition = movement.view != null && movement.view.Length == 3 ? ToUnity(movement.view)
                : bones["GAME_C1_HEAD1"].position + new Vector3(0, 0.05f, 0.11f);
            Say("Viewpoint " + descriptor.ViewPosition.ToString("F3"));
            AddButtons(avatar, descriptor, hidden, name);

            EditorSceneManager.SaveScene(scene, FolderOf(name) + "/" + name + ".unity");
            File.WriteAllText(CurrentFile, name);
            Report(avatar);
            TakePictures(avatar, hidden.Where(h => !h.Key.shown).Select(h => h.Value).ToList());
            Portrait(avatar, source);
            EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single); // the pictures changed nothing; make sure
            Selection.activeGameObject = GameObject.Find(name);
            Say("FINISHED");
        }
        catch (Exception error)
        {
            Say("PROBLEM: " + error);
            Debug.LogException(error);
        }
        File.WriteAllText("Reports/warframe_log.txt", log.ToString());
    }

    static void KeepOpenScene()
    {
        var open = EditorSceneManager.GetActiveScene();
        if (!open.isDirty) return;
        Directory.CreateDirectory("Assets/Scene-Backups");
        string backup = "Assets/Scene-Backups/Before_" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".unity";
        if (!EditorSceneManager.SaveScene(open, backup, true)) throw new Exception("The open scene has unsaved changes and could not be backed up.");
        Say("Unsaved scene kept as " + backup);
    }

    static Dictionary<string, Transform> Bones(GameObject model)
    {
        var bones = new Dictionary<string, Transform>();
        foreach (var t in model.GetComponentsInChildren<Transform>(true)) if (!bones.ContainsKey(t.name)) bones[t.name] = t;
        return bones;
    }

    static Vector3 ToUnity(float[] v) { return new Vector3(-v[0], v[2], -v[1]); }

    static void CheckBones(Dictionary<string, Transform> bones, Movement movement)
    {
        foreach (var pair in WarframeRig.BoneMap().Where(p => !bones.ContainsKey(p.Value)))
            throw new Exception("This warframe has no bone " + pair.Value + " for " + pair.Key + ", so VRChat can't move it like a person.");
        float off = Vector3.Distance(bones["GAME_C1_HEAD1"].position, ToUnity(movement.headAt));
        if (off > 0.01f) throw new Exception("The movement file doesn't fit this model: the head is " + off.ToString("F3") + " m away.");
        foreach (var strand in movement.parts.SelectMany(p => p.strands))
            foreach (string bone in strand.bones.Append(strand.hangsFrom))
                if (!bones.ContainsKey(bone)) throw new Exception("The movement file names bone " + bone + ", which this model doesn't have.");
    }

    // --- Import settings ---------------------------------------------------

    static void SetUpTextures(string name)
    {
        foreach (string file in Directory.GetFiles(FolderOf(name) + "/Textures", "*.png")) SetUpTexture(file.Replace('\\', '/'));
    }

    static void SetUpTexture(string path)
    {
            var importer = (TextureImporter)AssetImporter.GetAtPath(path);
            bool normal = path.EndsWith("_Normal.png"), plain = path.EndsWith("_PlainColor.png"), colour = plain || path.EndsWith("_BaseColor.png"), glow = path.EndsWith("_Emission.png");
            importer.textureType = normal ? TextureImporterType.NormalMap : TextureImporterType.Default;
            if (!normal) importer.sRGBTexture = colour || glow;
            importer.alphaIsTransparency = colour && importer.DoesSourceTextureHaveAlpha();
            importer.mipmapEnabled = true;
            importer.mipmapFilter = TextureImporterMipFilter.KaiserFilter;
            importer.streamingMipmaps = true; // VRChat refuses a build without this
            importer.anisoLevel = 6;
            var pc = importer.GetPlatformTextureSettings("Standalone");
            pc.overridden = true;
            pc.maxTextureSize = plain ? 512 : glow || path.EndsWith("_Occlusion.png") ? 1024 : 2048;
            pc.format = normal ? TextureImporterFormat.BC5 : path.EndsWith("_Occlusion.png") ? TextureImporterFormat.DXT1 : TextureImporterFormat.BC7;
            importer.SetPlatformTextureSettings(pc);
            importer.SaveAndReimport();
    }

    // VRChat's Good rank allows 75 MB of textures. Past that, pictures get smaller, the least seen kind first.
    static void FitTextures(GameObject avatar)
    {
        float Megabytes()
        {
            var stats = new AvatarPerformanceStats(false);
            AvatarPerformance.CalculatePerformanceStats(avatar.name, avatar, stats, false);
            return stats.textureMegabytes ?? 0;
        }
        var paths = avatar.GetComponentsInChildren<Renderer>(true).SelectMany(r => r.sharedMaterials).Distinct()
            .SelectMany(m => m.GetTexturePropertyNames().Select(n => AssetDatabase.GetAssetPath(m.GetTexture(n)))).Where(p => p.EndsWith(".png")).Distinct().ToList();
        foreach (var (kind, most) in new[] { ("Occlusion", 512), ("MetallicSmoothness", 1024), ("Normal", 1024), ("BaseColor", 1024),
            ("Emission", 512), ("MetallicSmoothness", 512), ("Normal", 512), ("BaseColor", 512) })
        {
            if (Megabytes() <= 75) return;
            foreach (string path in paths.Where(p => p.EndsWith("_" + kind + ".png")))
            {
                var importer = (TextureImporter)AssetImporter.GetAtPath(path);
                var pc = importer.GetPlatformTextureSettings("Standalone");
                if (pc.maxTextureSize <= most) continue;
                pc.maxTextureSize = most;
                importer.SetPlatformTextureSettings(pc);
                importer.SaveAndReimport();
            }
            Say("Textures over 75 MB, so " + kind + " pictures are now " + most);
        }
    }

    static void SetUpModel(string model)
    {
        var importer = (ModelImporter)AssetImporter.GetAtPath(model);
        importer.isReadable = true; // VRChat ranks unreadable meshes Very Poor
        importer.importNormals = ModelImporterNormals.Import;
        importer.importBlendShapeNormals = ModelImporterNormals.None;
        importer.importTangents = ModelImporterTangents.CalculateMikk;
        importer.sortHierarchyByName = false; // keep forearm and hand as first children
        importer.importAnimation = false;
        importer.importCameras = false;
        importer.importLights = false;
        importer.materialImportMode = ModelImporterMaterialImportMode.ImportStandard;
        importer.animationType = ModelImporterAnimationType.Generic;
        importer.SaveAndReimport();
    }

    // --- Meshes: one for the body, and one for each part that has a menu button ---

    static Dictionary<Part, GameObject> BuildMeshes(GameObject avatar, Dictionary<string, Transform> bones, Movement movement, string name)
    {
        var sources = avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true);
        var partOf = new Dictionary<Transform, Part>();
        foreach (var part in movement.parts) foreach (var strand in part.strands) foreach (string bone in strand.bones) partOf[bones[bone]] = part;

        var byMaterial = new Dictionary<string, Part>();
        foreach (var toggle in movement.toggles ?? new Toggle[0])
        {
            var part = new Part { name = toggle.name, show = "button", kind = "still", strands = new Strand[0] };
            foreach (var material in toggle.materials) byMaterial[material] = part;
        }

        var byMesh = new Dictionary<string, Part>();
        foreach (var piece in (movement.pieces ?? new Piece[0]).Where(p => p.button))
            byMesh[piece.mesh] = new Part { name = piece.name, show = "button", kind = "still", strands = new Strand[0], shown = true };

        var points = new List<Vector3>();
        var normals = new List<Vector3>();
        var tangents = new List<Vector4>();
        var places = new List<Vector2>();
        var weights = new List<BoneWeight>();
        var all = new List<Transform>();
        var triangles = new Dictionary<(Part, Material), List<int>>(); // no part: the body itself
        var body = new Part { name = "Body", show = "always" };
        float worst = 0;
        int before = 0, left = 0;
        var root = avatar.transform;
        foreach (var skin in sources)
        {
            var mesh = skin.sharedMesh;
            var binds = mesh.bindposes;
            var toRoot = root.worldToLocalMatrix * skin.bones[0].localToWorldMatrix * binds[0];
            for (int b = 0; b < binds.Length; b++)
            {
                var same = root.worldToLocalMatrix * skin.bones[b].localToWorldMatrix * binds[b];
                for (int c = 0; c < 4; c++) worst = Mathf.Max(worst, (same.GetColumn(c) - toRoot.GetColumn(c)).magnitude);
            }
            int first = points.Count;
            var number = skin.bones.Select(b => { if (!all.Contains(b)) all.Add(b); return all.IndexOf(b); }).ToArray();
            points.AddRange(mesh.vertices.Select(v => toRoot.MultiplyPoint3x4(v)));
            normals.AddRange(mesh.normals.Select(n => toRoot.MultiplyVector(n).normalized));
            tangents.AddRange(mesh.tangents.Select(t => { Vector4 r = toRoot.MultiplyVector(t).normalized; r.w = t.w; return r; }));
            places.AddRange(mesh.uv);
            foreach (var w in mesh.boneWeights)
            {
                var n = w;
                n.boneIndex0 = number[w.boneIndex0]; n.boneIndex1 = number[w.boneIndex1];
                n.boneIndex2 = number[w.boneIndex2]; n.boneIndex3 = number[w.boneIndex3];
                weights.Add(n);
            }
            Part Owner(int v) { return partOf.TryGetValue(all[weights[v].boneIndex0], out var p) && p.show != "always" ? p : body; }
            for (int s = 0; s < mesh.subMeshCount; s++)
            {
                var corners = mesh.GetTriangles(s);
                Part whole = skin.sharedMaterials[s] != null && byMaterial.TryGetValue(skin.sharedMaterials[s].name, out var found) ? found : null;
                if (whole == null && byMesh.TryGetValue(skin.name, out var piece)) whole = piece;
                before += corners.Length / 3;
                for (int i = 0; i < corners.Length; i += 3)
                {
                    int a = corners[i] + first, b = corners[i + 1] + first, c = corners[i + 2] + first;
                    Part pa = Owner(a), pb = Owner(b), pc = Owner(c);
                    var part = whole ?? (pa == pb || pa == pc ? pa : pb == pc ? pb : body);
                    if (part.show == "never") continue;
                    if (!triangles.TryGetValue((part, skin.sharedMaterials[s]), out var list)) triangles[(part, skin.sharedMaterials[s])] = list = new List<int>();
                    list.Add(a); list.Add(b); list.Add(c);
                    left++;
                }
            }
        }
        if (worst > 0.002f) Say("CHECK the meshes were not made in the pose they came in, off by " + worst.ToString("F4"));
        Say("Triangles " + before + ", used " + left);

        var ready = new Dictionary<Material, Material>();
        foreach (var material in triangles.Keys.Select(k => k.Item2).Distinct())
            ready[material] = MakeMaterial(name, material, triangles.Where(t => t.Key.Item2 == material).SelectMany(t => t.Value).ToList(), points);

        JoinMaterials(name, triangles, ready, places);

        var hidden = new Dictionary<Part, GameObject>();
        foreach (var old in sources) UnityEngine.Object.DestroyImmediate(old.gameObject);
        foreach (var part in triangles.Keys.Select(k => k.Item1).Distinct().OrderBy(p => p == body ? 0 : 1).ToList())
        {
            var holder = new GameObject(part == body ? "Body" : part.name.Replace(":", "").Replace("/", " "));
            holder.transform.SetParent(root, false);
            var skin = holder.AddComponent<SkinnedMeshRenderer>();
            // One slot for each finished material, however many the export had.
            var sets = triangles.Where(t => t.Key.Item1 == part).GroupBy(t => ready[t.Key.Item2])
                .Select(g => (material: g.Key, corners: g.SelectMany(t => t.Value).ToList())).ToList();
            var keep = sets.SelectMany(t => t.corners).Distinct().ToList();
            var moved = keep.Select((v, i) => (v, i)).ToDictionary(p => p.v, p => p.i);
            var used = new List<int>();
            int Bone(int b, float w) { if (w <= 0) return 0; if (!used.Contains(b)) used.Add(b); return used.IndexOf(b); }
            var mesh = new Mesh { name = name + " " + holder.name };
            mesh.indexFormat = keep.Count > 65000 ? UnityEngine.Rendering.IndexFormat.UInt32 : UnityEngine.Rendering.IndexFormat.UInt16;
            mesh.vertices = keep.Select(v => points[v]).ToArray();
            mesh.normals = keep.Select(v => normals[v]).ToArray();
            mesh.tangents = keep.Select(v => tangents[v]).ToArray();
            mesh.uv = keep.Select(v => places[v]).ToArray();
            mesh.boneWeights = keep.Select(v =>
            {
                var w = weights[v];
                w.boneIndex0 = Bone(w.boneIndex0, w.weight0); w.boneIndex1 = Bone(w.boneIndex1, w.weight1);
                w.boneIndex2 = Bone(w.boneIndex2, w.weight2); w.boneIndex3 = Bone(w.boneIndex3, w.weight3);
                return w;
            }).ToArray();
            mesh.bindposes = used.Select(b => all[b].worldToLocalMatrix * root.localToWorldMatrix).ToArray();
            mesh.subMeshCount = sets.Count;
            for (int s = 0; s < sets.Count; s++) mesh.SetTriangles(sets[s].corners.Select(v => moved[v]).ToArray(), s);
            mesh.RecalculateBounds();
            string path = FolderOf(name) + "/" + holder.name + ".asset";
            AssetDatabase.DeleteAsset(path);
            AssetDatabase.CreateAsset(mesh, path);
            var box = mesh.bounds; // in the avatar's own space, before the root bone changes what they mean
            skin.sharedMesh = mesh;
            skin.bones = used.Select(b => all[b]).ToArray();
            skin.sharedMaterials = sets.Select(t => t.material).ToArray();
            skin.rootBone = bones["GAME_C1_HIP1"];
            // Room for arms and hanging parts to move without the model vanishing at the edge of the view.
            box.Expand(0.4f);
            var fitted = new Bounds(skin.rootBone.InverseTransformPoint(box.center), Vector3.zero);
            for (int k = 0; k < 8; k++)
                fitted.Encapsulate(skin.rootBone.InverseTransformPoint(box.center + Vector3.Scale(box.extents,
                    new Vector3((k & 1) * 2 - 1, (k & 2) - 1, (k & 4) / 2 - 1))));
            skin.localBounds = fitted;
            if (part != body) hidden[part] = holder;
            Say("Mesh " + holder.name + ": " + mesh.triangles.Length / 3 + " triangles, " + used.Count + " bones, " + sets.Count + " materials");
        }
        Say("Bones that move something: " + avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true).SelectMany(s => s.bones).Distinct().Count());
        return hidden;
    }

    static string PictureName(string name, Material inside)
    {
        return Directory.GetFiles(FolderOf(name) + "/Textures/", "*_BaseColor.png").Select(p => Path.GetFileName(p).Replace("_BaseColor.png", ""))
            .OrderByDescending(p => p.Length).FirstOrDefault(p => inside.name.IndexOf(p, StringComparison.OrdinalIgnoreCase) >= 0);
    }

    // VRChat's Good rank allows 8 material slots. Past that, see-through materials share one picture,
    // and then, if still needed, the smallest solid ones share another.
    static void JoinMaterials(string name, Dictionary<(Part, Material), List<int>> triangles, Dictionary<Material, Material> ready, List<Vector2> places)
    {
        const int most = 8;
        var group = new Dictionary<Material, int>(); // 0: see-through, 1: solid
        int Slots() { return triangles.Keys.Select(k => (k.Item1, group.TryGetValue(k.Item2, out int g) ? (object)g : ready[k.Item2])).Distinct().Count(); }
        if (Slots() <= most) return;
        string folder = FolderOf(name) + "/Textures/";
        List<int> Corners(Material m) { return triangles.Where(t => t.Key.Item2 == m).SelectMany(t => t.Value).ToList(); }

        // A shared picture can't repeat, so each triangle is moved into the first copy of the picture.
        // Returns null when that can't be done for a material.
        Dictionary<int, Vector2> Moves(Material m)
        {
            var moves = new Dictionary<int, Vector2>();
            var corners = Corners(m);
            for (int i = 0; i < corners.Count; i += 3)
            {
                var three = new[] { corners[i], corners[i + 1], corners[i + 2] };
                var step = new Vector2(Mathf.Floor(three.Min(v => places[v].x) + 0.01f), Mathf.Floor(three.Min(v => places[v].y) + 0.01f));
                foreach (int v in three)
                {
                    var at = places[v] - step;
                    if (at.x > 1.01f || at.y > 1.01f || moves.TryGetValue(v, out var other) && other != step) return null;
                    moves[v] = step;
                }
            }
            return moves;
        }
        int Kind(Material m)
        {
            string prefix = PictureName(name, m);
            var made = ready[m];
            if (energy.Contains(prefix) || made.shader.name == WarframeNebula.ShaderName || made.IsKeywordEnabled("_NEBULA")) return -1;
            bool alpha = ((TextureImporter)AssetImporter.GetAtPath(folder + prefix + "_BaseColor.png")).DoesSourceTextureHaveAlpha();
            if (alpha) return made.HasProperty("_Mode") && made.GetFloat("_Mode") == 2 ? 0 : -1;
            return 1;
        }
        var moving = new Dictionary<Material, Dictionary<int, Vector2>>();
        foreach (var m in ready.Keys.OrderBy(m => Kind(m)).ThenBy(m => Corners(m).Count).ToList())
        {
            int kind = Kind(m);
            if (kind < 0) continue;
            var moves = Moves(m);
            if (moves == null) { Say("Material " + PictureName(name, m) + " repeats its picture, so it keeps its own"); continue; }
            moving[m] = moves;
            group[m] = kind;
            if (Slots() <= most && group.Values.Count(g => g == kind) > 1) break;
        }
        foreach (var one in group.Keys.ToList())
            if (group.Values.Count(g => g == group[one]) < 2) group.Remove(one);
        for (int g = 0; g < 2; g++)
        {
            var members = group.Where(p => p.Value == g).Select(p => p.Key).ToList();
            if (members.Count > 1) ShareOnePicture(name, g == 0, members, triangles, ready, places, moving);
        }
        int left = triangles.Keys.Select(k => (k.Item1, ready[k.Item2])).Distinct().Count();
        if (left > most) Say("CHECK " + left + " material slots are left, more than VRChat's Good allows.");
    }

    static void ShareOnePicture(string name, bool clear, List<Material> list, Dictionary<(Part, Material), List<int>> triangles,
        Dictionary<Material, Material> ready, List<Vector2> places, Dictionary<Material, Dictionary<int, Vector2>> moving)
    {
        const int size = 2048, pad = 4;
        string folder = FolderOf(name) + "/Textures/", title = clear ? "Joined_clear" : "Joined";
        List<int> Corners(Material m) { return triangles.Where(t => t.Key.Item2 == m).SelectMany(t => t.Value).ToList(); }
        int across = Mathf.CeilToInt(Mathf.Sqrt(list.Count)), cell = size / across;
        var shader = Shader.Find(!clear && list.Any(m => ready[m].shader.name == "Warframe/Double Sided" || ready[m].HasProperty("_Cull") && ready[m].GetFloat("_Cull") == 0)
            ? "Warframe/Double Sided" : "Standard");
        var material = new Material(shader) { color = Color.white };
        var kinds = new (string kind, string slot, Color32 blank)[]
        {
            ("BaseColor", "_MainTex", new Color32(255, 255, 255, 255)), ("Normal", "_BumpMap", new Color32(128, 128, 255, 255)),
            ("MetallicSmoothness", "_MetallicGlossMap", new Color32(0, 0, 0, 90)), ("Occlusion", "_OcclusionMap", new Color32(255, 255, 255, 255)),
            ("Emission", "_EmissionMap", new Color32(0, 0, 0, 255)),
        };
        foreach (var k in kinds)
        {
            var files = list.Select(m => folder + PictureName(name, m) + "_" + k.kind + ".png").ToList();
            if (!files.Any(File.Exists)) continue;
            var sheet = new Color32[size * size];
            for (int i = 0; i < sheet.Length; i++) sheet[i] = k.blank;
            for (int n = 0; n < list.Count; n++)
            {
                if (!File.Exists(files[n])) continue;
                var one = new Texture2D(2, 2, TextureFormat.RGBA32, false, true) { wrapMode = TextureWrapMode.Clamp };
                one.LoadImage(File.ReadAllBytes(files[n]));
                for (int y = 0; y < cell; y++)
                    for (int x = 0; x < cell; x++)
                        sheet[(n / across * cell + y) * size + n % across * cell + x] =
                            one.GetPixelBilinear((x - pad + 0.5f) / (cell - 2 * pad), (y - pad + 0.5f) / (cell - 2 * pad));
                UnityEngine.Object.DestroyImmediate(one);
            }
            var picture = new Texture2D(size, size, TextureFormat.RGBA32, false, true);
            picture.SetPixels32(sheet);
            string path = folder + title + "_" + k.kind + ".png";
            File.WriteAllBytes(path, picture.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(picture);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
            SetUpTexture(path);
            material.SetTexture(k.slot, AssetDatabase.LoadAssetAtPath<Texture2D>(path));
        }
        material.SetFloat("_Glossiness", 0.5f);
        material.SetFloat("_GlossMapScale", 1);
        if (material.GetTexture("_MetallicGlossMap")) material.EnableKeyword("_METALLICGLOSSMAP");
        if (material.GetTexture("_BumpMap")) material.EnableKeyword("_NORMALMAP");
        if (material.GetTexture("_EmissionMap")) { material.SetColor("_EmissionColor", Color.white); material.EnableKeyword("_EMISSION"); }
        if (clear)
        {
            material.SetFloat("_Mode", 2);
            material.SetOverrideTag("RenderType", "Transparent");
            material.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.SrcAlpha);
            material.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
            material.SetInt("_ZWrite", 0);
            material.EnableKeyword("_ALPHABLEND_ON");
            material.renderQueue = (int)UnityEngine.Rendering.RenderQueue.Transparent;
        }
        string asset = FolderOf(name) + "/Materials/" + title + ".mat";
        AssetDatabase.DeleteAsset(asset);
        AssetDatabase.CreateAsset(material, asset);

        var moved = new HashSet<int>();
        for (int n = 0; n < list.Count; n++)
        {
            var corner = new Vector2(n % across * cell + pad, n / across * cell + pad);
            foreach (int v in Corners(list[n]))
                if (moved.Add(v))
                {
                    var at = places[v] - moving[list[n]][v];
                    places[v] = (corner + new Vector2(Mathf.Clamp01(at.x), Mathf.Clamp01(at.y)) * (cell - 2 * pad)) / size;
                }
            ready[list[n]] = material;
        }
        Say("Joined " + list.Count + (clear ? " see-through" : "") + " materials into one, to stay within 8");
    }

    static Material MakeMaterial(string name, Material inside, List<int> corners, List<Vector3> points)
    {
        string folder = FolderOf(name) + "/Textures/";
        string prefix = Directory.GetFiles(folder, "*_BaseColor.png").Select(p => Path.GetFileName(p).Replace("_BaseColor.png", ""))
            .OrderByDescending(p => p.Length).FirstOrDefault(p => inside.name.IndexOf(p, StringComparison.OrdinalIgnoreCase) >= 0);
        if (prefix == null) throw new Exception("There are no textures for the material " + inside.name);
        Texture2D Picture(string kind) { return AssetDatabase.LoadAssetAtPath<Texture2D>(folder + prefix + "_" + kind + ".png"); }

        // Cloth is a single sheet with loose edges. It has to be drawn from both sides.
        var spots = new Dictionary<Vector3Int, int>();
        int Spot(int v)
        {
            var key = Vector3Int.RoundToInt(points[v] * 20000);
            if (!spots.TryGetValue(key, out int n)) spots[key] = n = spots.Count;
            return n;
        }
        var edges = new Dictionary<(int, int), int>();
        for (int i = 0; i < corners.Count; i += 3)
            for (int k = 0; k < 3; k++)
            {
                int a = Spot(corners[i + k]), b = Spot(corners[i + (k + 1) % 3]);
                var edge = a < b ? (a, b) : (b, a);
                edges[edge] = edges.TryGetValue(edge, out int n) ? n + 1 : 1;
            }
        float loose = edges.Values.Count(n => n == 1) / (float)Mathf.Max(1, edges.Count);
        bool clear = ((TextureImporter)AssetImporter.GetAtPath(folder + prefix + "_BaseColor.png")).DoesSourceTextureHaveAlpha();
        if (!clear && live.TryGetValue(prefix, out var sharp))
        {
            sharp.SetFloat("_Cull", loose > 0.03f ? 0 : 2);
            if (sharp.shader.name == WarframeNebula.ShaderName)
            {
                EditorUtility.SetDirty(sharp);
                Say("Material " + prefix + ": nebula, loose edges " + (loose * 100).ToString("F0") + " %");
                return sharp;
            }
            // Only seen by people who block custom shaders, so small is enough.
            var flat = (TextureImporter)AssetImporter.GetAtPath(folder + prefix + "_BaseColor.png");
            var pc = flat.GetPlatformTextureSettings("Standalone");
            pc.maxTextureSize = 512;
            flat.SetPlatformTextureSettings(pc);
            flat.SaveAndReimport();
            EditorUtility.SetDirty(sharp);
            Say("Material " + prefix + ": live patterns, loose edges " + (loose * 100).ToString("F0") + " %");
            return sharp;
        }
        var shader = Shader.Find(loose > 0.03f && !clear ? "Warframe/Double Sided" : "Standard");
        if (shader == null) throw new Exception("The shader Warframe/Double Sided is missing.");

        string path = FolderOf(name) + "/Materials/" + prefix + ".mat";
        var material = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (material == null) AssetDatabase.CreateAsset(material = new Material(shader), path);
        material.shader = shader;
        material.color = Color.white;
        material.SetTexture("_MainTex", Picture("BaseColor"));
        material.SetFloat("_Glossiness", 0.5f);
        material.SetFloat("_GlossMapScale", 1);
        if (Picture("MetallicSmoothness")) { material.SetTexture("_MetallicGlossMap", Picture("MetallicSmoothness")); material.EnableKeyword("_METALLICGLOSSMAP"); }
        if (Picture("Normal")) { material.SetTexture("_BumpMap", Picture("Normal")); material.EnableKeyword("_NORMALMAP"); }
        if (Picture("Occlusion")) material.SetTexture("_OcclusionMap", Picture("Occlusion"));
        if (Picture("Emission"))
        {
            material.SetTexture("_EmissionMap", Picture("Emission"));
            material.SetColor("_EmissionColor", Color.white);
            material.EnableKeyword("_EMISSION");
            material.globalIlluminationFlags = MaterialGlobalIlluminationFlags.RealtimeEmissive;
        }
        bool holes = clear && OnlyHoles(folder + prefix + "_BaseColor.png");
        if (energy.Contains(prefix) && !holes && Picture("Emission"))
        {
            var living = Shader.Find(clear ? "Warframe/Living Glow Clear" : "Warframe/Living Glow");
            if (living == null) throw new Exception("The living glow shader is missing.");
            material.shader = living;
            material.SetTexture("_EmissionMap", Picture("Emission"));
            material.SetFloat("_Cull", loose > 0.03f ? 0 : 2);
            EditorUtility.SetDirty(material);
            Say("Material " + prefix + ": living glow");
            return material;
        }
        foreach (string word in new[] { "_ALPHATEST_ON", "_ALPHABLEND_ON" }) material.DisableKeyword(word);
        if (holes)
        {
            material.SetFloat("_Mode", 1);
            material.SetFloat("_Cutoff", 0.5f);
            material.SetOverrideTag("RenderType", "TransparentCutout");
            material.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.One);
            material.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.Zero);
            material.SetInt("_ZWrite", 1);
            material.EnableKeyword("_ALPHATEST_ON");
            material.renderQueue = (int)UnityEngine.Rendering.RenderQueue.AlphaTest;
        }
        else if (clear)
        {
            material.SetFloat("_Mode", 2);
            material.SetOverrideTag("RenderType", "Transparent");
            material.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.SrcAlpha);
            material.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
            material.SetInt("_ZWrite", 0);
            material.EnableKeyword("_ALPHABLEND_ON");
            material.renderQueue = (int)UnityEngine.Rendering.RenderQueue.Transparent;
        }
        EditorUtility.SetDirty(material);
        Say("Material " + prefix + ": " + shader.name + ", loose edges " + loose.ToString("P0") + ", see-through " + (holes ? "holes only" : clear.ToString()));
        return material;
    }

    // Solid with holes, like the gaps between medallions, and not see-through like glass.
    static bool OnlyHoles(string file)
    {
        var picture = new Texture2D(2, 2);
        picture.LoadImage(File.ReadAllBytes(file));
        var pixels = picture.GetPixels32();
        UnityEngine.Object.DestroyImmediate(picture);
        return pixels.Count(p => p.a > 25 && p.a < 230) < pixels.Length * 0.05f && pixels.Count(p => p.a >= 230) > pixels.Length * 0.5f;
    }

    // --- Physics -------------------------------------------------------------

    static void AddPhysics(GameObject avatar, Dictionary<string, Transform> bones, Movement movement, Dictionary<Part, GameObject> hidden)
    {
        var shapes = new Dictionary<string, VRCPhysBoneColliderBase>();
        VRCPhysBoneColliderBase ShapeFor(string name)
        {
            if (shapes.TryGetValue(name, out var made)) return made;
            var s = movement.shapes.First(x => x.name == name);
            Vector3 a = ToUnity(s.a), b = ToUnity(s.b);
            var holder = new GameObject(Prefix + "shape " + name).transform;
            holder.position = (a + b) / 2;
            holder.rotation = Quaternion.FromToRotation(Vector3.up, b - a);
            holder.SetParent(bones[s.bone], true);
            var c = holder.gameObject.AddComponent<VRCPhysBoneCollider>();
            c.rootTransform = holder;
            c.shapeType = VRCPhysBoneColliderBase.ShapeType.Capsule;
            c.radius = s.radius;
            c.height = (b - a).magnitude + 2 * s.radius;
            return shapes[name] = c;
        }

        var needed = new HashSet<Transform>(avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true).SelectMany(k => k.bones)
            .Concat(movement.parts.SelectMany(p => p.strands).SelectMany(k => k.bones).Select(b => bones[b])));
        foreach (var part in movement.parts.Where(p => p.kind != "still" && p.show != "never"))
        {
            // Fins and limbs hold their shape, so they don't rest on the body.
            bool rests = part.kind != "fin" && part.kind != "limb";
            string Touches(Strand s) { return rests && s.touches != null ? string.Join("|", s.touches) : ""; }
            // One set of physics moves every strand that hangs from the same bone.
            foreach (var group in part.strands.GroupBy(s => (s.hangsFrom, Touches(s))))
            {
                var root = new GameObject(Prefix + part.name.Replace(":", "") + " " + group.First().root).transform;
                root.SetParent(bones[group.Key.hangsFrom], false);
                foreach (var strand in group)
                {
                    bones[strand.root].SetParent(root, true);
                    var last = bones[strand.bones.Last()];
                    if (strand.bones.Length > 6) continue; // so many joints that the last may just follow
                    // Says where the strand ends, so that its last bone swings too. Bones that
                    // move nothing already mark the end of some strands.
                    foreach (var spare in last.Cast<Transform>().Where(t => !t.GetComponentsInChildren<Transform>(true).Any(needed.Contains)).ToList())
                        UnityEngine.Object.DestroyImmediate(spare.gameObject);
                    var end = new GameObject(Prefix + "end " + last.name).transform;
                    end.position = ToUnity(strand.end);
                    end.SetParent(last, true);
                }
                var holder = hidden.TryGetValue(part, out var mesh) ? mesh : root.gameObject; // goes on and off with its mesh
                var p = holder.AddComponent<VRCPhysBone>();
                p.rootTransform = root;
                p.version = VRCPhysBoneBase.Version.Version_1_1;
                p.integrationType = VRCPhysBoneBase.IntegrationType.Advanced;
                p.multiChildType = VRCPhysBoneBase.MultiChildType.Ignore;
                p.immobileType = VRCPhysBoneBase.ImmobileType.AllMotion;
                p.pull = part.pull;
                p.spring = part.spring;
                p.stiffness = part.stiffness;
                p.gravity = part.gravity;
                p.gravityFalloff = part.gravityFalloff;
                p.immobile = part.immobile;
                p.radius = group.Select(s => s.radius).OrderBy(r => r).ElementAt(group.Count() / 2);
                p.limitType = part.limit < 179.5f ? VRCPhysBoneBase.LimitType.Angle : VRCPhysBoneBase.LimitType.None;
                p.maxAngleX = part.limit;
                p.allowPosing = VRCPhysBoneBase.AdvancedBool.False;
                p.colliders = group.Key.Item2 == "" ? new List<VRCPhysBoneColliderBase>()
                    : group.Key.Item2.Split('|').Select(ShapeFor).ToList();
                Say("Physics for " + part.name + " on " + group.Key.hangsFrom + ": " + group.Count() + " strands, "
                    + part.kind + " " + part.floppiness + ", rests on " + p.colliders.Count + " shapes");
            }
        }
    }

    // --- Rig: Humanoid, with the hips VRChat wants for full-body tracking ---
    // Clean hip, thigh and shin bones around the originals.

    static void AdjustHips(GameObject avatar, string name)
    {
        var bones = Bones(avatar);
        var map = WarframeRig.BoneMap();
        Transform Wrap(Transform bone, string title, Transform parent, Vector3 position, Quaternion rotation)
        {
            var clean = new GameObject(Prefix + title).transform;
            clean.SetPositionAndRotation(position, rotation);
            clean.SetParent(parent, true);
            bone.SetParent(clean, true);
            return clean;
        }
        Quaternion Down(Vector3 along) { return Quaternion.FromToRotation(Vector3.down, along) * Quaternion.Euler(180, 0, 0); }

        var hip = bones["GAME_C1_HIP1"];
        if (hip.position.y < bones["GAME_L1_LEG1"].position.y + 0.02f) Say("CHECK the hip bone sits low; full-body tracking may complain.");
        var cleanHip = Wrap(hip, "hips", hip.parent, hip.position, Quaternion.identity);
        map["Hips"] = cleanHip.name;
        foreach (var side in new[] { ("Left", "L"), ("Right", "R") })
        {
            string s = "GAME_" + side.Item2 + "1_";
            Transform thigh = bones[s + "LEG1"], shin = bones[s + "LEG2"], foot = bones[s + "LEG3"];
            Vector3 top = thigh.position, knee = shin.position, ankle = foot.position;
            var along = ((knee - top).normalized + Vector3.down).normalized;
            var cleanThigh = Wrap(thigh, "thigh " + side.Item2, cleanHip, top, Down(along));
            var cleanShin = Wrap(shin, "shin " + side.Item2, cleanThigh, knee, Down(ankle - knee));
            foot.SetParent(cleanShin, true);
            cleanShin.SetAsFirstSibling(); // VRChat follows first children down the leg
            foot.SetAsFirstSibling();
            map[side.Item1 + "UpperLeg"] = cleanThigh.name;
            map[side.Item1 + "LowerLeg"] = cleanShin.name;
        }

        var animator = avatar.GetComponent<Animator>();
        if (animator == null) animator = avatar.AddComponent<Animator>();
        animator.avatar = null;
        animator.applyRootMotion = true;
        var spare = UnityEngine.Object.Instantiate(avatar);
        spare.name = avatar.name;
        try
        {
            var posed = Bones(spare);
            foreach (string s in new[] { "L", "R" })
            {
                posed["GAME_" + s + "1_LEG1"] = posed[Prefix + "thigh " + s];
                posed["GAME_" + s + "1_LEG2"] = posed[Prefix + "shin " + s];
            }
            WarframeRig.StandInTPose(posed);
            var rig = AvatarBuilder.BuildHumanAvatar(spare, WarframeRig.Describe(spare, map));
            if (rig == null || !rig.isValid || !rig.isHuman) throw new Exception("Unity did not accept the Humanoid rig.");
            string path = FolderOf(name) + "/" + name + "_rig.asset";
            AssetDatabase.DeleteAsset(path);
            AssetDatabase.CreateAsset(rig, path);
            // Unity moves bones to the rig's places when the rig changes, so note them first and put them back.
            var places = avatar.GetComponentsInChildren<Transform>(true).Where(t => t != avatar.transform)
                .Select(t => (t, t.localPosition, t.localRotation, t.localScale)).ToList();
            animator.avatar = rig;
            foreach (var p in places)
            {
                p.t.localPosition = p.localPosition;
                p.t.localRotation = p.localRotation;
                p.t.localScale = p.localScale;
            }
        }
        finally { UnityEngine.Object.DestroyImmediate(spare); }
        // The same sum as VRChat's own check, which wants 175 or more.
        var up = animator.GetBoneTransform(HumanBodyBones.Hips).InverseTransformVector(Vector3.up);
        Say("Hip angles " + string.Join(" and ", new[] { HumanBodyBones.LeftUpperLeg, HumanBodyBones.RightUpperLeg }
            .Select(b => Vector3.Angle(Vector3.up, animator.GetBoneTransform(b).TransformVector(up)).ToString("F1"))));
    }

    // --- Menu buttons that show the hidden parts -------------------------------

    static void AddButtons(GameObject avatar, VRCAvatarDescriptor descriptor, Dictionary<Part, GameObject> hidden, string name)
    {
        string folder = FolderOf(name) + "/";
        foreach (string old in new[] { "Buttons.controller", "Menu.asset", "Parameters.asset" }) AssetDatabase.DeleteAsset(folder + old);
        if (hidden.Count == 0) return;
        var controller = AnimatorController.CreateAnimatorControllerAtPath(folder + "Buttons.controller");
        controller.RemoveLayer(0);
        var menu = ScriptableObject.CreateInstance<VRCExpressionsMenu>();
        var values = new List<VRCExpressionParameters.Parameter>();
        foreach (var pair in hidden)
        {
            string parameter = "Show " + pair.Value.name;
            controller.AddParameter(parameter, AnimatorControllerParameterType.Bool);
            var machine = new AnimatorStateMachine { name = parameter, hideFlags = HideFlags.HideInHierarchy };
            AssetDatabase.AddObjectToAsset(machine, controller);
            controller.AddLayer(new AnimatorControllerLayer { name = parameter, defaultWeight = 1, stateMachine = machine });
            AnimatorState State(string title, float on)
            {
                var clip = new AnimationClip { name = parameter + " " + title };
                clip.SetCurve(pair.Value.name, typeof(GameObject), "m_IsActive", AnimationCurve.Constant(0, 1 / 60f, on));
                AssetDatabase.AddObjectToAsset(clip, controller);
                var state = machine.AddState(title);
                state.motion = clip;
                state.writeDefaultValues = true;
                return state;
            }
            AnimatorState off = State("off", 0), shown = State("on", 1);
            machine.defaultState = pair.Key.shown ? shown : off;
            foreach (var way in new[] { (off, shown, AnimatorConditionMode.If), (shown, off, AnimatorConditionMode.IfNot) })
            {
                var step = way.Item1.AddTransition(way.Item2);
                step.hasExitTime = false;
                step.duration = 0;
                step.AddCondition(way.Item3, 0, parameter);
            }
            values.Add(new VRCExpressionParameters.Parameter
                { name = parameter, valueType = VRCExpressionParameters.ValueType.Bool, defaultValue = pair.Key.shown ? 1 : 0, saved = true, networkSynced = true });
            menu.controls.Add(new VRCExpressionsMenu.Control
            {
                name = pair.Key.name.Split(':').Last().Trim(), type = VRCExpressionsMenu.Control.ControlType.Toggle, value = 1,
                parameter = new VRCExpressionsMenu.Control.Parameter { name = parameter },
            });
            pair.Value.SetActive(pair.Key.shown);
        }
        // A menu holds 8 controls; more go on a second page.
        var pages = new List<VRCExpressionsMenu> { menu };
        for (var page = menu; page.controls.Count > VRCExpressionsMenu.MAX_CONTROLS; page = pages[pages.Count - 1])
        {
            var next = ScriptableObject.CreateInstance<VRCExpressionsMenu>();
            next.controls = page.controls.Skip(VRCExpressionsMenu.MAX_CONTROLS - 1).ToList();
            page.controls = page.controls.Take(VRCExpressionsMenu.MAX_CONTROLS - 1).ToList();
            AssetDatabase.DeleteAsset(folder + "Menu" + (pages.Count + 1) + ".asset");
            AssetDatabase.CreateAsset(next, folder + "Menu" + (pages.Count + 1) + ".asset");
            page.controls.Add(new VRCExpressionsMenu.Control { name = "More", type = VRCExpressionsMenu.Control.ControlType.SubMenu, subMenu = next });
            pages.Add(next);
        }
        var parameters = ScriptableObject.CreateInstance<VRCExpressionParameters>();
        parameters.parameters = values.ToArray();
        AssetDatabase.CreateAsset(menu, folder + "Menu.asset");
        AssetDatabase.CreateAsset(parameters, folder + "Parameters.asset");
        AssetDatabase.SaveAssets();

        VRCAvatarDescriptor.CustomAnimLayer Layer(VRCAvatarDescriptor.AnimLayerType type, RuntimeAnimatorController use = null)
        {
            return new VRCAvatarDescriptor.CustomAnimLayer { type = type, isDefault = use == null, isEnabled = true, animatorController = use };
        }
        descriptor.customizeAnimationLayers = true;
        descriptor.baseAnimationLayers = new[]
        {
            Layer(VRCAvatarDescriptor.AnimLayerType.Base), Layer(VRCAvatarDescriptor.AnimLayerType.Additive),
            Layer(VRCAvatarDescriptor.AnimLayerType.Gesture), Layer(VRCAvatarDescriptor.AnimLayerType.Action),
            Layer(VRCAvatarDescriptor.AnimLayerType.FX, controller),
        };
        descriptor.specialAnimationLayers = new[]
        {
            Layer(VRCAvatarDescriptor.AnimLayerType.Sitting), Layer(VRCAvatarDescriptor.AnimLayerType.TPose),
            Layer(VRCAvatarDescriptor.AnimLayerType.IKPose),
        };
        descriptor.customExpressions = true;
        descriptor.expressionsMenu = menu;
        descriptor.expressionParameters = parameters;
        Say("Menu buttons: " + string.Join(", ", pages.SelectMany(p => p.controls).Select(c => c.name)));
    }

    // --- Report and pictures -----------------------------------------------------

    static void Report(GameObject avatar)
    {
        var stats = new AvatarPerformanceStats(false);
        AvatarPerformance.CalculatePerformanceStats(avatar.name, avatar, stats, false);
        Say("VRChat rank: " + stats.GetPerformanceRatingForCategory(AvatarPerformanceCategory.Overall));
        foreach (AvatarPerformanceCategory c in Enum.GetValues(typeof(AvatarPerformanceCategory)))
            if (c != AvatarPerformanceCategory.None && c != AvatarPerformanceCategory.AvatarPerformanceCategoryCount
                && stats.GetPerformanceRatingForCategory(c) != PerformanceRating.Excellent)
                Say("  " + c + ": " + stats.GetPerformanceRatingForCategory(c));
        Say("Triangles " + stats.polyCount + ", bones " + stats.boneCount + ", materials " + stats.materialCount + ", texture megabytes " + stats.textureMegabytes);
        Say("Physics parts " + stats.physBone.Value.componentCount + ", moving bones " + stats.physBone.Value.transformCount
            + ", body shapes " + stats.physBone.Value.colliderCount + ", checks " + stats.physBone.Value.collisionCheckCount);
    }

    // Front, back, side and head; then front and side with the hidden parts showing.
    static void TakePictures(GameObject avatar, List<GameObject> hidden)
    {
        const int size = 800;
        var middle = new Vector3(0, 1.05f, 0);
        var shots = new List<(Vector3 at, Vector3 from, bool all)>
        {
            (middle, new Vector3(1.1f, 0.2f, 3.8f), false), (middle, new Vector3(-1.1f, 0.2f, -3.8f), false), (middle, new Vector3(4, 0.2f, 0), false),
            (new Vector3(0, 1.65f, 0), new Vector3(0.3f, 0.1f, 1), false), (middle, new Vector3(2.5f, 1, 8), true), (middle, new Vector3(9, 1, -2), true),
        };
        var camera = new GameObject("Look").AddComponent<Camera>();
        var target = new RenderTexture(size, size, 24) { antiAliasing = 8 };
        var sheet = new Texture2D(size * 3, size * 2, TextureFormat.RGB24, false);
        camera.enabled = false;
        camera.targetTexture = target;
        camera.fieldOfView = 35;
        camera.nearClipPlane = 0.02f;
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = new Color(0.45f, 0.5f, 0.53f);
        for (int i = 0; i < shots.Count; i++)
        {
            foreach (var part in hidden) part.SetActive(shots[i].all);
            camera.transform.position = shots[i].at + shots[i].from;
            camera.transform.LookAt(shots[i].at);
            camera.Render();
            RenderTexture.active = target;
            sheet.ReadPixels(new Rect(0, 0, size, size), i % 3 * size, (1 - i / 3) * size);
        }
        sheet.Apply();
        File.WriteAllBytes("Reports/warframe_look.png", sheet.EncodeToPNG());
        RenderTexture.active = null;
        UnityEngine.Object.DestroyImmediate(camera.gameObject);
    }

    // A proud standing pose for the VRChat thumbnail: weight on one leg, a hand on the hip, chin up.
    // It is worked out from the humanoid bones, so it fits any warframe. The scene is reopened
    // afterwards, so the avatar itself is not changed.
    static void RegalPose(GameObject avatar)
    {
        var animator = avatar.GetComponent<Animator>();
        Transform Bone(HumanBodyBones bone) { return animator.GetBoneTransform(bone); }
        var hips = Bone(HumanBodyBones.Hips);
        var spine = Bone(HumanBodyBones.Spine);
        float size = Mathf.Max(0.3f, Bone(HumanBodyBones.Head).position.y) / 1.6f;

        // The side of the waist, from the body's own surface (hanging parts have other bones).
        float side = 0;
        float waist = hips.position.y + 0.08f * size;
        Transform leftArm = Bone(HumanBodyBones.LeftUpperArm), rightArm = Bone(HumanBodyBones.RightUpperArm);
        foreach (var skin in avatar.GetComponentsInChildren<SkinnedMeshRenderer>())
        {
            var mesh = new Mesh();
            skin.BakeMesh(mesh, true);
            var points = mesh.vertices;
            var weights = skin.sharedMesh.boneWeights;
            var bones = skin.bones;
            for (int i = 0; i < points.Length && i < weights.Length; i++)
            {
                var bone = bones[weights[i].boneIndex0];
                if (bone == null || bone.IsChildOf(leftArm) || bone.IsChildOf(rightArm)) continue;
                var at = skin.transform.TransformPoint(points[i]);
                if (Mathf.Abs(at.y - waist) < 0.035f * size && Mathf.Abs(at.z - hips.position.z) < 0.06f * size && at.x - hips.position.x < 0.24f * size) side = Mathf.Max(side, at.x - hips.position.x);
            }
            UnityEngine.Object.DestroyImmediate(mesh);
        }
        if (side <= 0) side = 0.13f * size;

        // Parts that hang keep hanging, whatever the arms and hips do.
        var hanging = new List<(Transform start, Transform tip, Vector3 way)>();
        foreach (var part in avatar.GetComponentsInChildren<VRC.SDK3.Dynamics.PhysBone.Components.VRCPhysBone>(true))
        {
            var root = part.rootTransform != null ? part.rootTransform : part.transform;
            foreach (Transform start in root)
            {
                var tip = start;
                while (tip.childCount > 0) tip = tip.GetChild(0);
                var way = tip.position - start.position;
                if (way.normalized.y < -0.6f) hanging.Add((start, tip, way));
            }
        }

        void Turn(Transform bone, Transform child, Vector3 toward)
        {
            bone.rotation = Quaternion.FromToRotation(child.position - bone.position, toward) * bone.rotation;
        }
        // Puts the hand or foot on a spot, with the elbow or knee bending the way asked.
        void Reach(Transform upper, Transform lower, Transform end, Vector3 spot, Vector3 bend)
        {
            float a = Vector3.Distance(upper.position, lower.position), b = Vector3.Distance(lower.position, end.position);
            var way = spot - upper.position;
            float far = Mathf.Clamp(way.magnitude, Mathf.Abs(a - b) + 0.001f, (a + b) * 0.999f);
            way.Normalize();
            float cos = Mathf.Clamp((a * a + far * far - b * b) / (2 * a * far), -1, 1);
            var joint = upper.position + way * (a * cos) + Vector3.ProjectOnPlane(bend, way).normalized * (a * Mathf.Sqrt(1 - cos * cos));
            Turn(upper, lower, joint - upper.position);
            Turn(lower, end, upper.position + way * far - lower.position);
        }
        // Points the fingers one way and the palm another.
        void Hand(bool left, Vector3 fingers, Vector3 palm)
        {
            var hand = Bone(left ? HumanBodyBones.LeftHand : HumanBodyBones.RightHand);
            var middle = Bone(left ? HumanBodyBones.LeftMiddleProximal : HumanBodyBones.RightMiddleProximal);
            var index = Bone(left ? HumanBodyBones.LeftIndexProximal : HumanBodyBones.RightIndexProximal);
            var little = Bone(left ? HumanBodyBones.LeftLittleProximal : HumanBodyBones.RightLittleProximal);
            if (middle == null || index == null || little == null) return;
            var ahead = middle.position - hand.position;
            var now = Vector3.Cross(ahead, little.position - index.position) * (left ? 1 : -1);
            hand.rotation = Quaternion.LookRotation(fingers, -palm) * Quaternion.Inverse(Quaternion.LookRotation(ahead, -now)) * hand.rotation;
        }

        var leftFoot = Bone(HumanBodyBones.LeftFoot);
        var rightFoot = Bone(HumanBodyBones.RightFoot);
        Vector3 leftSpot = leftFoot.position, rightSpot = rightFoot.position;
        Quaternion leftTurn = leftFoot.rotation, rightTurn = rightFoot.rotation;

        // Weight on the right leg: that hip out and up, the shoulders easing the other way.
        hips.position += new Vector3(0.045f, -0.012f, 0) * size;
        hips.rotation = Quaternion.Euler(0, 0, 6) * hips.rotation;
        spine.rotation = Quaternion.Euler(-2, 0, -7) * spine.rotation;
        var chest = Bone(HumanBodyBones.Chest);
        if (chest != null) chest.rotation = Quaternion.Euler(-4, 0, -2) * chest.rotation;

        Reach(Bone(HumanBodyBones.RightUpperLeg), Bone(HumanBodyBones.RightLowerLeg), rightFoot, rightSpot, Vector3.forward);
        Reach(Bone(HumanBodyBones.LeftUpperLeg), Bone(HumanBodyBones.LeftLowerLeg), leftFoot,
            leftSpot + new Vector3(-0.03f, 0.005f, 0.13f) * size, new Vector3(0.25f, 0, 1));
        leftFoot.rotation = Quaternion.Euler(0, -14, 0) * leftTurn;
        rightFoot.rotation = rightTurn;

        // The right hand rests on the hip, elbow out.
        var onHip = new Vector3(hips.position.x + side + 0.035f * size, waist + 0.025f * size, hips.position.z - 0.02f * size);
        Reach(Bone(HumanBodyBones.RightUpperArm), Bone(HumanBodyBones.RightLowerArm), Bone(HumanBodyBones.RightHand), onHip, new Vector3(1, 0, -0.45f));
        Hand(false, new Vector3(0.1f, -0.75f, 0.65f), new Vector3(-1, 0.1f, 0));

        // The left arm hangs easy, a little away from the body.
        var shoulder = Bone(HumanBodyBones.LeftUpperArm);
        var wrist = Bone(HumanBodyBones.LeftHand);
        float length = Vector3.Distance(shoulder.position, Bone(HumanBodyBones.LeftLowerArm).position)
            + Vector3.Distance(Bone(HumanBodyBones.LeftLowerArm).position, wrist.position);
        Reach(shoulder, Bone(HumanBodyBones.LeftLowerArm), wrist,
            shoulder.position + new Vector3(-0.4f, -0.9f, 0.14f).normalized * length * 0.97f, new Vector3(-0.3f, 0, -1));
        Hand(true, new Vector3(-0.3f, -1, 0.15f), new Vector3(1, 0, 0.25f));

        // Chin up, looking toward the camera.
        var head = Bone(HumanBodyBones.Head);
        head.rotation = Quaternion.Euler(-10, 14, -3) * head.rotation;

        foreach (var part in hanging)
            part.start.rotation = Quaternion.FromToRotation(part.tip.position - part.start.position, part.way) * part.start.rotation;
        avatar.transform.rotation = Quaternion.Euler(0, -20, 0);
    }

    // A posed picture for the VRChat thumbnail. The scene is reopened afterwards, so the pose is not kept.
    static void Portrait(GameObject avatar, string source)
    {
        var animator = avatar.GetComponent<Animator>();
        Transform Bone(HumanBodyBones bone) { return animator.GetBoneTransform(bone); }
        RegalPose(avatar);
        var head = Bone(HumanBodyBones.Head);

        // Unity skins a mesh once per frame, so the new pose is drawn from a copy made of it now.
        var posed = new List<GameObject>();
        foreach (var skin in avatar.GetComponentsInChildren<SkinnedMeshRenderer>())
        {
            var mesh = new Mesh();
            skin.BakeMesh(mesh, true);
            var copy = new GameObject("Posed", typeof(MeshFilter), typeof(MeshRenderer));
            copy.transform.SetParent(skin.transform, false);
            copy.GetComponent<MeshFilter>().sharedMesh = mesh;
            copy.GetComponent<MeshRenderer>().sharedMaterials = skin.sharedMaterials;
            skin.enabled = false;
            posed.Add(copy);
        }
        float top = avatar.GetComponentsInChildren<Renderer>().Where(r => r.enabled).Max(r => r.bounds.max.y);
        float bottom = Bone(HumanBodyBones.LeftLowerLeg).position.y - 0.05f;
        var middle = new Vector3(head.position.x * 0.5f, (top + bottom) / 2, 0);
        var camera = new GameObject("Portrait").AddComponent<Camera>();
        camera.enabled = false;
        camera.fieldOfView = 24;
        camera.nearClipPlane = 0.02f;
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = new Color(0.08f, 0.14f, 0.18f);
        camera.transform.position = middle + new Vector3(0, 0.05f, (top - bottom) * 0.54f / Mathf.Tan(12 * Mathf.Deg2Rad));
        camera.transform.LookAt(middle);
        var rim = new GameObject("Rim").AddComponent<Light>();
        rim.type = LightType.Directional;
        rim.color = new Color(0.55f, 0.75f, 1);
        rim.intensity = 1.4f;
        rim.transform.rotation = Quaternion.Euler(20, -35, 0);
        var fill = new GameObject("Fill").AddComponent<Light>();
        fill.type = LightType.Directional;
        fill.intensity = 0.6f;
        fill.transform.rotation = Quaternion.Euler(12, 165, 0);
        var target = new RenderTexture(1200, 900, 24) { antiAliasing = 8 };
        camera.targetTexture = target;
        camera.Render();
        foreach (var copy in posed)
        {
            copy.transform.parent.GetComponent<SkinnedMeshRenderer>().enabled = true;
            UnityEngine.Object.DestroyImmediate(copy);
        }
        RenderTexture.active = target;
        var picture = new Texture2D(1200, 900, TextureFormat.RGB24, false);
        picture.ReadPixels(new Rect(0, 0, 1200, 900), 0, 0);
        picture.Apply();
        var bytes = picture.EncodeToPNG();
        File.WriteAllBytes("Reports/warframe_portrait.png", bytes);
        File.WriteAllBytes(source + "/portrait.png", bytes);
        WarframeThumbnail.Offer(source + "/portrait.png");
        RenderTexture.active = null;
        UnityEngine.Object.DestroyImmediate(camera.gameObject);
        UnityEngine.Object.DestroyImmediate(rim.gameObject);
        UnityEngine.Object.DestroyImmediate(fill.gameObject);
        Say("Portrait saved as portrait.png beside the export, for your VRChat thumbnail.");
    }

    // --- Motion test: a copy of the scene that plays by itself and films ---

    const string FilmScene = "Assets/Warframe-Tools/Motion_test.unity";

    [MenuItem("Warframe/Film motion test", priority = 20)]
    public static void Film()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode) return;
        KeepOpenScene();
        EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
        EditorSceneManager.SaveScene(EditorSceneManager.GetActiveScene(), FilmScene, true);
        EditorSceneManager.OpenScene(FilmScene, OpenSceneMode.Single);
        new GameObject("Motion test").AddComponent<WarframeMotionTest>();
        EditorSceneManager.SaveScene(EditorSceneManager.GetActiveScene());
        PlayerSettings.runInBackground = true;
        EditorApplication.EnterPlaymode();
    }

    [InitializeOnLoadMethod]
    static void ReturnAfterFilm()
    {
        EditorApplication.playModeStateChanged += change =>
        {
            if (change == PlayModeStateChange.EnteredEditMode && EditorSceneManager.GetActiveScene().path == FilmScene)
                EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
        };
    }
}
