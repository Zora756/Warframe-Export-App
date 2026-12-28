// Marks a warframe's normal maps as normal maps the first time Unity sees them, before any
// material uses them. Otherwise Unity stops with its "NormalMap settings" question.
using System;
using UnityEditor;

public class WarframePictures : AssetPostprocessor
{
    void OnPreprocessTexture()
    {
        if (!assetPath.StartsWith("Assets/Warframes/", StringComparison.OrdinalIgnoreCase)) return;
        if (!assetPath.EndsWith("_Normal.png", StringComparison.OrdinalIgnoreCase)) return;
        ((TextureImporter)assetImporter).textureType = TextureImporterType.NormalMap;
    }
}
