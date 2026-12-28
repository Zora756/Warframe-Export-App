// Fills the portrait into the VRChat SDK panel's thumbnail ("Prepare Your Content").
// The SDK has no public call for this. It keeps the picture picked for a new avatar under a name in
// Unity's SessionState and reads it back when the panel loads the avatar, so that name is set here.
// Nothing of the SDK's is changed, built or uploaded. If a later SDK uses another name, the panel
// simply stays empty, and "Select New Thumbnail" with the menu below does it by hand.
#if UNITY_EDITOR
using System.IO;
using UnityEditor;

public static class WarframeThumbnail
{
    const string PanelKey = "VRC.SK3A.Editor.Avatar.ThumbPath";
    const string Ours = "Warframe.Thumbnail", For = "Warframe.ThumbnailFor", Last = "Warframe.Portrait";

    public static void Offer(string picture)
    {
        picture = Path.GetFullPath(picture);
        if (!File.Exists(picture)) return;
        EditorPrefs.SetString(Last, picture);
        var now = SessionState.GetString(PanelKey, "");
        // Another picture you picked yourself for this same export stays.
        if (now != "" && now != SessionState.GetString(Ours, "") && SessionState.GetString(For, "") == picture) return;
        SessionState.SetString(PanelKey, picture);
        SessionState.SetString(Ours, picture);
        SessionState.SetString(For, picture);
    }

    // SessionState is emptied when Unity closes, so the last portrait is offered again at the next start.
    [InitializeOnLoadMethod]
    static void AtStart()
    {
        var last = EditorPrefs.GetString(Last, "");
        if (last == "") last = "Reports/warframe_portrait.png"; // made before this was added
        if (SessionState.GetString(PanelKey, "") == "") Offer(last);
    }

    [MenuItem("Warframe/Show the portrait picture", priority = 30)]
    static void Show()
    {
        var last = EditorPrefs.GetString(Last, "");
        if (File.Exists(last)) EditorUtility.RevealInFinder(last);
        else EditorUtility.DisplayDialog("Warframe", "There is no portrait yet. Press Send to Unity in the app first to make one. The picture is saved as portrait.png beside the export.", "OK");
    }
}
#endif
