// Builds the warframe that was brought in last, for trying on in VRChat on this PC only (the SDK's "Build & Test").
// Nothing is uploaded: this script never calls the SDK's upload functions.
// Menu: Warframe > Build local test. Needs the VRChat SDK window open and signed in.
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using VRC.Core;
using VRC.SDK3A.Editor;
using VRC.SDKBase;
using VRC.SDKBase.Editor;
using VRC.SDKBase.Editor.Api;

public static class WarframeTestBuild
{
    const string LogPath = "Reports/warframe_build_log.txt";
    static readonly StringBuilder log = new StringBuilder();

    // Written after every line, so a build that stops halfway still leaves a trace.
    static void Say(string text)
    {
        log.AppendLine(DateTime.Now.ToString("HH:mm:ss") + "  " + text);
        File.WriteAllText(LogPath, log.ToString());
        Debug.Log("[Warframe] " + text);
    }

    // The VRChat window keeps its own list of avatars and only refreshes it while it is being drawn. After an
    // import that list still holds the replaced avatar, and choosing a new one then fails. So hand it a
    // fresh list first. The build itself gets the avatar directly, so it can go on if this doesn't work.
    static void ShowInWindow(IVRCSdkAvatarBuilderApi builder, GameObject avatar)
    {
        try
        {
            object chooser = builder.GetType().GetField("_avatarSelector", BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(builder);
            var fill = chooser?.GetType().GetMethod("SetAvatars", new[] { typeof(List<VRC_AvatarDescriptor>), typeof(int) });
            fill?.Invoke(chooser, new object[] { new List<VRC_AvatarDescriptor> { avatar.GetComponent<VRC_AvatarDescriptor>() }, 0 });
            builder.SelectAvatar(avatar);
        }
        catch (Exception error)
        {
            Say("the VRChat window could not show the new avatar, building it anyway: " + (error.InnerException ?? error).Message);
        }
    }

    [MenuItem("Warframe/Build local test", priority = 21)]
    public static async void Run()
    {
        Directory.CreateDirectory("Reports");
        log.Clear();
        PipelineManager pipeline = null;
        string idBefore = null;
        GameObject avatar = null;
        IVRCSdkAvatarBuilderApi builder = null;
        EventHandler<string> onProgress = (sender, status) => Say("progress: " + status);
        EventHandler<string> onSuccess = (sender, path) =>
        {
            Say("bundle: " + path);
            if (File.Exists(path)) Say("download size: " + (new FileInfo(path).Length / 1048576f).ToString("0.0") + " MB");
        };
        // The SDK writes its reasons for refusing an avatar to Unity's console only.
        Application.LogCallback onLog = (text, trace, type) =>
        {
            if ((type == LogType.Error || type == LogType.Exception) && !text.StartsWith("[Warframe]")) Say("console: " + text);
        };
        Application.logMessageReceived += onLog;
        try
        {
            Say("started, signed in: " + APIUser.IsLoggedIn + ", target: " + EditorUserBuildSettings.activeBuildTarget);
            if (EditorApplication.isPlaying) throw new Exception("Unity is in play mode.");
            if (EditorSceneManager.GetActiveScene().path != WarframeSetup.ScenePath)
            {
                if (EditorSceneManager.GetActiveScene().isDirty)
                    throw new Exception("Another scene is open with unsaved changes.");
                EditorSceneManager.OpenScene(WarframeSetup.ScenePath, OpenSceneMode.Single);
            }
            avatar = GameObject.Find(WarframeSetup.Current);
            if (avatar == null) throw new Exception("There is no warframe in the scene.");
            // An avatar the VRChat window has not saved yet may have none.
            if (!avatar.TryGetComponent(out pipeline)) pipeline = avatar.AddComponent<PipelineManager>();
            idBefore = pipeline.blueprintId;

            if (!VRCSdkControlPanel.TryGetBuilder(out builder))
                throw new Exception("The VRChat SDK window is not open.");
            builder.OnSdkBuildProgress += onProgress;
            builder.OnSdkBuildSuccess += onSuccess;
            ShowInWindow(builder, avatar);
            await builder.BuildAndTest(avatar);

            Say("FINISHED");
        }
        catch (Exception error)
        {
            Say("PROBLEM: " + error);
            if (error is ValidationException validation)
                foreach (string issue in validation.Errors) Say("issue: " + issue);
        }
        finally
        {
            Application.logMessageReceived -= onLog;
            if (builder != null)
            {
                builder.OnSdkBuildProgress -= onProgress;
                builder.OnSdkBuildSuccess -= onSuccess;
            }
            // A test build gives it a made-up ID. Put back what was there, so a later
            // first upload starts clean.
            if (pipeline != null && pipeline.blueprintId != idBefore)
            {
                pipeline.blueprintId = idBefore;
                EditorUtility.SetDirty(pipeline);
                Say("test ID removed again");
            }
        }
    }
}
