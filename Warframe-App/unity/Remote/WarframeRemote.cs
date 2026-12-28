// Lets a file start the steps of the Warframe menu, so that nobody has to take over
// the mouse. Put one of the words below in Reports/do_next.txt; the file is removed when the step
// starts. It can only do what is listed here, and nothing here uploads anything.
// It has an assembly of its own, so it keeps working when another script has a mistake in it,
// and writes such mistakes to Reports/compile_log.txt.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Compilation;
using UnityEngine;

[InitializeOnLoad]
public static class WarframeRemote
{
    const string Request = "Reports/do_next.txt", Answer = "Reports/did_last.txt", Mistakes = "Reports/compile_log.txt";
    static readonly Dictionary<string, string> steps = new Dictionary<string, string>
    {
        { "bring in newest", "Warframe/Bring in the newest export" }, { "film", "Warframe/Film motion test" }, { "quest", "Warframe/Bring in the newest Quest version" },
        { "build test", "Warframe/Build local test" },
    };
    static double next;

    static WarframeRemote()
    {
        Directory.CreateDirectory("Reports");
        File.WriteAllText("Reports/remote_ready.txt", DateTime.Now.ToString("s"));
        EditorApplication.update += Look;
        CompilationPipeline.compilationStarted += _ => File.WriteAllText(Mistakes, "started " + DateTime.Now.ToString("s") + "\n");
        CompilationPipeline.assemblyCompilationFinished += (path, messages) =>
        {
            foreach (var m in messages.Where(m => m.type == CompilerMessageType.Error)) File.AppendAllText(Mistakes, m.message + "\n");
        };
        CompilationPipeline.compilationFinished += _ => File.AppendAllText(Mistakes, "finished\n");
    }

    static void Look()
    {
        if (EditorApplication.timeSinceStartup < next) return;
        next = EditorApplication.timeSinceStartup + 2;
        if (EditorApplication.isCompiling || EditorApplication.isUpdating || EditorApplication.isPlayingOrWillChangePlaymode || !File.Exists(Request)) return;
        string word;
        try
        {
            word = File.ReadAllText(Request).Trim();
            File.Delete(Request);
        }
        catch (IOException) { return; } // still being written
        string result = "started";
        File.WriteAllText(Answer, DateTime.Now.ToString("s") + " " + word + ": started");
        if (word == "refresh") AssetDatabase.Refresh();
        else if (!steps.TryGetValue(word, out string menu)) result = "not a step I know";
        else if (!EditorApplication.ExecuteMenuItem(menu)) result = "the menu has no " + menu;
        else result = "done, or running";
        File.WriteAllText(Answer, DateTime.Now.ToString("s") + " " + word + ": " + result);
    }
}
