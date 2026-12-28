# Warframe Export App

Your warframe, your outfit, your colors, on your own body in VRChat.

Dress a warframe the way you like it and get a rigged Blender file, an .fbx and a VRChat-ready avatar. It runs on your own PC, in your browser, and reads your own installed copy of the game.

Unofficial fan tool, not made or endorsed by Digital Extremes. Free. Version 0.9.1 beta.

## What it does

- Pick a warframe, a look, a helmet and accessories, with separate left and right shoulders and legs.
- Color it from the game's palettes, or pick colors from a screenshot.
- Export a rigged .blend and .fbx with a triangle budget you choose, hands and forearms in full.
- Set up Unity and send your warframe there with a button.
- Trims heavy models toward VRChat's Good rank by itself, and forecasts the rank while you dress.
- Hanging parts sway, with a movement test to watch them before you upload.
- Layered materials move in Unity, and Heirloom skins get an animated nebula.
- Build a lighter version for Quest and phones.

It has been worked through in detail on Yareli, Oraxia, Valkyr Heirloom, Volt Prime and Gauss, as well as the Scaldra Dedicant, the Scaldra Eradicator and an Orokin-era Grineer. Yareli has been tested with full-body tracking in VRChat.

## What you need (Windows)

1. Warframe, installed and updated.
2. [Blender 4.3.2](https://download.blender.org/release/Blender4.3/). Other versions are not supported.
3. [Warframe-Exporter-CLI 2.17.1](https://github.com/Puxtril/Warframe-Exporter/releases/tag/v2.17.1) by Puxtril, downloaded separately.
4. Only for VRChat: Unity 2022.3.22f1 and the VRChat SDK, easiest through the [VRChat Creator Companion](https://vrchat.com/home/download).

## First steps

1. Download `Warframe-Export-App.zip` from the Releases page and unzip it into a short folder of your own, such as `C:\Warframe-Export-App`. Program Files won't work.
2. Put `Warframe-Exporter-CLI_Windows.exe` in the `Tools` folder.
3. Close Warframe and its launcher.
4. Double-click `Start Warframe App.cmd`. The black window says what it found, and your browser opens the app.
5. Pick a warframe and press Export. Results go in the `Rigged` folder.

The readme inside the zip says more, including what to do if something is not found.

## Good to know

Not every warframe has been exported yet, and the app has run on one PC so far. Follie, Xaku and Grendel get plain colors, with a warning. Quest and phone versions have not been worn on a headset. Ephemeras and the Legacy Tones palette are not included, accessory positions are close to the game rather than identical, and a game update can require an app update.

## Your responsibility

Warframe belongs to Digital Extremes. This tool is not made or endorsed by Digital Extremes, VRChat, Unity or Blender, and nothing from Warframe comes with it. It changes nothing in your game. Follow the terms of Warframe and VRChat, including what you may upload. Exported files contain the game's art, so don't pass them around.

## License

The app's own code is under the MIT License.
