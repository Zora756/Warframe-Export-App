// Test only, never on the avatar: plays VRChat's own movements on the warframe and films it.
// Makes Reports/<name> in motion.html, a page that plays the film in any browser, and opens it.
// Reports/warframe_film_log.txt has the numbers, and Reports/did_last.txt says where the page is.
#if UNITY_EDITOR
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.Media;
using UnityEngine;
using VRC.SDK3.Avatars.Components;
using VRC.SDK3.Dynamics.PhysBone.Components;

public class WarframeMotionTest : MonoBehaviour
{
    const int Size = 720, Rate = 30;
    const float Blend = 0.4f;
    const string Answer = "Reports/did_last.txt", Video = "Reports/warframe_film.mp4";
    const string Folder = "Packages/com.vrchat.avatars/Samples/AV3 Demo Assets/Animation/ProxyAnim/proxy_";

    class Move { public string name; public Dictionary<string, AnimationCurve> curves; public float from, to, length; public bool turn, all; }
    readonly List<Move> moves = new List<Move>();
    readonly StringBuilder log = new StringBuilder();
    readonly Dictionary<string, float> deepest = new Dictionary<string, float>(), widest = new Dictionary<string, float>();
    Transform avatar;
    HumanPoseHandler handler;
    List<GameObject> hidden;
    VRCPhysBone[] physics;
    Dictionary<Transform, Quaternion> rest;
    Camera[] cameras;
    RenderTexture target;
    Texture2D picture;
    MediaEncoder film;
    float total;
    int frame;

    void Add(string name, string clip, float seconds, bool turn = false, bool all = false)
    {
        var asset = AssetDatabase.LoadAssetAtPath<AnimationClip>(Folder + clip + ".anim");
        if (asset == null) throw new System.Exception("VRChat's movement " + clip + " is missing.");
        moves.Add(new Move
        {
            name = name, from = total, to = total + seconds, length = Mathf.Max(asset.length, 0.01f), turn = turn, all = all,
            curves = AnimationUtility.GetCurveBindings(asset).GroupBy(b => b.propertyName)
                .ToDictionary(g => g.Key, g => AnimationUtility.GetEditorCurve(asset, g.First())),
        });
        total += seconds;
    }

    void Start()
    {
        Time.captureFramerate = Rate;
        Application.logMessageReceived += Failed;
        Application.runInBackground = true;
        var descriptor = FindObjectOfType<VRCAvatarDescriptor>();
        avatar = descriptor.transform;
        hidden = avatar.Cast<Transform>().Where(t => t.GetComponent<SkinnedMeshRenderer>() && !t.gameObject.activeSelf).Select(t => t.gameObject).ToList();
        handler = new HumanPoseHandler(avatar.GetComponent<Animator>().avatar, avatar);
        physics = avatar.GetComponentsInChildren<VRCPhysBone>(true);
        rest = physics.SelectMany(p => p.rootTransform.GetComponentsInChildren<Transform>()).Distinct().ToDictionary(t => t, t => t.localRotation);
        Add("stand", "stand_still", 1.5f);
        Add("walk", "walk_forward", 3);
        Add("run", "run_forward", 2.5f);
        Add("stand and turn", "stand_still", 3, true);
        Add("crouch", "crouch_still", 2);
        Add("sit", "sit", 2.5f);
        Add("dance", "dance", 4);
        Add("arms raised", "stand_still", 3.5f);
        var raised = moves.Last();
        raised.length = 3.5f;
        foreach (var side in new[] { "Left ", "Right " })
        {
            raised.curves[side + "Arm Down-Up"] = AnimationCurve.EaseInOut(0.3f, -0.4f, 2, 0.9f);
            raised.curves[side + "Shoulder Down-Up"] = AnimationCurve.EaseInOut(0.3f, 0, 2, 0.5f);
        }
        if (hidden.Count > 0)
        {
            Add("everything shown, stand", "stand_still", 2, false, true);
            Add("everything shown, walk", "walk_forward", 3, false, true);
            Add("everything shown, turn", "stand_still", 3, true, true);
        }
        target = new RenderTexture(Size, Size, 24) { antiAliasing = 4 };
        picture = new Texture2D(Size * 2, Size, TextureFormat.RGBA32, false);
        cameras = new[] { "front", "back" }.Select(n =>
        {
            var c = new GameObject("Film " + n).AddComponent<Camera>();
            c.enabled = false;
            c.fieldOfView = 30;
            c.targetTexture = target;
            c.clearFlags = CameraClearFlags.SolidColor;
            c.backgroundColor = new Color(0.45f, 0.5f, 0.53f);
            return c;
        }).ToArray();
        film = new MediaEncoder(Video, new VideoTrackAttributes
        {
            frameRate = new MediaRational(Rate), width = Size * 2, height = Size, includeAlpha = false, bitRateMode = VideoBitrateMode.High,
        });
        StartCoroutine(FilmFrames());
    }

    static HumanPose At(Move move, float clock)
    {
        float t = Mathf.Max(0, clock - move.from) % move.length;
        float Value(string key) { return move.curves.TryGetValue(key, out var c) ? c.Evaluate(t) : 0; }
        return new HumanPose
        {
            bodyPosition = new Vector3(0, Value("RootT.y"), 0),
            bodyRotation = new Quaternion(Value("RootQ.x"), Value("RootQ.y"), Value("RootQ.z"), Value("RootQ.w")).normalized,
            muscles = HumanTrait.MuscleName.Select(Value).ToArray(),
        };
    }

    Move Now(float clock) { return moves.Last(m => m.from <= clock); }

    void Update()
    {
        if (film == null) return;
        float clock = frame / (float)Rate;
        var move = Now(clock);
        var pose = At(move, clock);
        int n = moves.IndexOf(move);
        float t = Mathf.SmoothStep(0, 1, (clock - move.from) / Blend);
        if (n > 0 && t < 1)
        {
            var before = At(moves[n - 1], clock);
            pose.bodyPosition = Vector3.Lerp(before.bodyPosition, pose.bodyPosition, t);
            pose.bodyRotation = Quaternion.Slerp(before.bodyRotation, pose.bodyRotation, t);
            pose.muscles = before.muscles.Zip(pose.muscles, (a, b) => Mathf.Lerp(a, b, t)).ToArray();
        }
        foreach (var part in hidden) if (part.activeSelf != move.all) part.SetActive(move.all);
        float spin = move.turn ? Mathf.SmoothStep(0, 1, (clock - move.from - 0.4f) / 0.6f) - Mathf.SmoothStep(0, 1, (clock - move.from - 1.6f) / 0.6f) : 0;
        avatar.SetPositionAndRotation(Vector3.zero, Quaternion.Euler(0, 180 * spin, 0));
        handler.SetHumanPose(ref pose);
    }

    IEnumerator FilmFrames()
    {
        while (true)
        {
            yield return new WaitForEndOfFrame();
            float clock = frame / (float)Rate;
            var move = Now(clock);
            float away = move.all ? 2.6f : 1.1f;
            for (int i = 0; i < 2; i++)
            {
                var side = i == 0 ? new Vector3(1.5f, 0.3f, 3.6f) : new Vector3(-1.5f, 0.3f, -3.6f);
                cameras[i].transform.position = new Vector3(0, 1.05f, 0) + side * away;
                cameras[i].transform.LookAt(new Vector3(0, 1.05f, 0));
                cameras[i].Render();
                RenderTexture.active = target;
                picture.ReadPixels(new Rect(0, 0, Size, Size), Size * i, 0);
            }
            RenderTexture.active = null;
            picture.Apply();
            film.AddFrame(picture);
            Measure(move.name);
            if (++frame < total * Rate) continue;
            film.Dispose();
            film = null;
            foreach (var d in deepest) log.AppendLine(d.Key + ": deepest inside the body shapes " + (d.Value * 1000).ToString("F0") + " mm");
            foreach (var w in widest) log.AppendLine(w.Key + ": most bent " + w.Value.ToString("F0") + " degrees");
            File.WriteAllText("Reports/warframe_film_log.txt", log + "FINISHED\n");
            string page = MakePage();
            File.WriteAllText(Answer, System.DateTime.Now.ToString("s") + " film: FINISHED " + page);
            Application.logMessageReceived -= Failed;
            EditorUtility.OpenWithDefaultApp(page);
            handler.Dispose();
            EditorApplication.ExitPlaymode();
            yield break;
        }
    }

    void OnDestroy()
    {
        Application.logMessageReceived -= Failed;
        film?.Dispose();
        film = null;
    }

    // A fault in the film itself ends it and says so, so that Unity isn't left playing.
    void Failed(string message, string trace, LogType type)
    {
        if (type != LogType.Exception || !trace.Contains("WarframeMotionTest")) return;
        Application.logMessageReceived -= Failed;
        File.WriteAllText(Answer, System.DateTime.Now.ToString("s") + " film: PROBLEM: " + message);
        EditorApplication.ExitPlaymode();
    }

    string MakePage()
    {
        string Html(string text) { return text.Replace("&", "&amp;").Replace("<", "&lt;"); }
        string Number(float n) { return n.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture); }
        var buttons = moves.Select(m => "<button data-from='" + Number(m.from) + "' data-to='" + Number(m.to) + "'>" + Html(char.ToUpper(m.name[0]) + m.name.Substring(1)) + "</button>");
        var sinking = deepest.Where(d => d.Value > 0.005f).GroupBy(d => d.Key.Substring(0, d.Key.LastIndexOf(' ')), d => d.Value) // without the joint's name
            .ToDictionary(g => g.Key, g => g.Max()).OrderByDescending(d => d.Value).Take(10)
            .Select(d => "<li>" + Html(d.Key) + ": " + (d.Value * 100).ToString("F1") + " cm into the body</li>").ToList();
        string page = Path.GetFullPath("Reports/" + string.Concat(avatar.name.Split(Path.GetInvalidFileNameChars())) + " in motion.html");
        File.WriteAllText(page, Page.Replace("{name}", Html(avatar.name)).Replace("{buttons}", string.Concat(buttons))
            .Replace("{list}", sinking.Count > 0 ? "<ul>" + string.Concat(sinking) + "</ul>" : "<p>None of the swaying parts sank more than half a centimeter into the body.</p>")
            .Replace("{video}", System.Convert.ToBase64String(File.ReadAllBytes(Video))));
        return page;
    }

    const string Page = @"<!DOCTYPE html><html lang='en'><meta charset='utf-8'><title>{name} in motion</title>
<style>body{margin:0 auto;padding:16px;max-width:1440px;background:#20272b;color:#eee;font:16px system-ui,sans-serif}
video{width:100%;max-height:72vh;background:#737f87}button,select{font:inherit;padding:8px 14px;margin:0 6px 8px 0;border:0;border-radius:6px;background:#3a474e;color:#fff;cursor:pointer}
button.on{background:#1c8c86}p{max-width:85ch}
.st{display:block;font:600 12px/1.4 Bahnschrift,'Arial Narrow',sans-serif;letter-spacing:.11em;text-transform:uppercase;color:#86bfbf;margin:10px 0 4px}</style>
<h1>{name} in motion</h1>
<p>The warframe you brought into Unity last. Unity plays VRChat's own movements on it here, so this is close to what other people will see. Watch for cloth that passes through a leg or an arm.</p>
<span class='st'>Left: front view. Right: back view</span>
<video id='v' muted autoplay playsinline src='data:video/mp4;base64,{video}'></video>
<span class='st'>Quarter speed shows the most</span>
<p><button id='play'>Pause</button><select id='speed' aria-label='Speed'><option value='1'>Normal speed</option><option value='0.5'>Half speed</option><option value='0.25'>Quarter speed</option></select>
<button id='back'>Step back</button><button id='on'>Step forward</button></p>
<span class='st'>Choose a movement. It repeats until you press another</span>
<p id='moves'><button data-from='0' data-to='1e9' class='on'>Everything</button>{buttons}</p>
<h2>Swaying parts that sink into the body</h2>{list}
<p>When there are lines here, each names a movement and a part, with how deep it went. The bigger the number, the easier it is to see. If one bothers you, press Check movement in the app, make that part stiffer, save, and press Send to Unity again.</p>
<p>Armor plates aren't measured. Look for those yourself, at quarter speed: front view on the left, back view on the right. Step forward and Step back move one picture at a time.</p>
<script>
const v=document.getElementById('v'),play=document.getElementById('play'),moves=[...document.querySelectorAll('#moves button')];
let from=0,to=1e9;
moves.forEach(b=>b.addEventListener('click',()=>{moves.forEach(o=>o.classList.toggle('on',o===b));from=+b.dataset.from;to=+b.dataset.to;v.currentTime=from+.01;v.play()}));
play.addEventListener('click',()=>v.paused?v.play():v.pause());
v.addEventListener('play',()=>play.textContent='Pause');v.addEventListener('pause',()=>play.textContent='Play');
v.addEventListener('ended',()=>{v.currentTime=from+.01;v.play()});
document.getElementById('speed').addEventListener('change',e=>v.playbackRate=+e.target.value);
const step=d=>{v.pause();v.currentTime=Math.max(from,v.currentTime+d/30)};
document.getElementById('back').addEventListener('click',()=>step(-1));document.getElementById('on').addEventListener('click',()=>step(1));
(function look(){if(!v.paused&&v.currentTime>=to-.03)v.currentTime=from+.01;requestAnimationFrame(look)})();
</script></html>";

    // How deep joints get into the shapes they should rest on, and how far each part bends at a joint.
    void Measure(string move)
    {
        foreach (var p in physics.Where(p => p.isActiveAndEnabled))
        {
            string key = move + ", " + p.rootTransform.name.Replace("Warframe ", "");
            float deep = 0, bend = 0;
            foreach (var t in p.rootTransform.GetComponentsInChildren<Transform>().Where(t => t != p.rootTransform))
            {
                bend = Mathf.Max(bend, Quaternion.Angle(t.localRotation, rest[t]));
                if (t.parent == p.rootTransform) continue; // where it is fastened may sit inside the body
                foreach (var c in p.colliders)
                {
                    var spot = c.transform.InverseTransformPoint(t.position);
                    float half = Mathf.Max(0, c.height / 2 - c.radius);
                    spot.y -= Mathf.Clamp(spot.y, -half, half);
                    deep = Mathf.Max(deep, c.radius - spot.magnitude);
                }
            }
            if (p.colliders.Count > 0) deepest[key] = Mathf.Max(deep, deepest.TryGetValue(key, out float d) ? d : 0);
            widest[key] = Mathf.Max(bend, widest.TryGetValue(key, out float w) ? w : 0);
        }
    }
}
#endif
