WARFRAME EXPORT APP 0.9.0 beta
==============================

Your warframe, your outfit, your colors, on your own body in VRChat.
Unofficial fan tool, not made or endorsed by Digital Extremes.

Dress a warframe the way you like it, pick its colors, and get a rigged Blender
file and .fbx for Unity and VRChat. It runs on your PC, in your browser.

This is an unofficial fan tool. Warframe belongs to Digital Extremes. It is not
made or endorsed by Digital Extremes, VRChat, Unity or Blender. Nothing from Warframe comes with it: it reads your own
installed copy and changes nothing in it. You are responsible for following the
terms of Warframe and of VRChat, including what you may upload. Exports contain
the game's art, so don't pass them around.


WHAT YOU NEED (Windows)
-----------------------
1. Warframe, installed and updated.
2. Blender 4.3.2
   https://download.blender.org/release/Blender4.3/
   Other Blender versions are not supported. It may sit beside a newer one.
3. Warframe-Exporter-CLI 2.17.1, by Puxtril (not included)
   https://github.com/Puxtril/Warframe-Exporter/releases/tag/v2.17.1
   Download Warframe-Exporter-CLI_Windows.exe and put it in the Tools folder.

Only for putting a warframe into VRChat:
4. Unity 2022.3.22f1, exactly, and the VRChat SDK. The easiest way to get both is
   the VRChat Creator Companion: https://vrchat.com/home/download
   Make any avatar project in it once, so the SDK is fetched.

No separate Python is needed. Blender brings its own.


FIRST STEPS
-----------
1. Unzip the whole folder somewhere you can write to, such as Documents.
   Don't run it from inside the zip, and don't put it in Program Files.
2. Put the extractor in the Tools folder.
3. Close Warframe AND its launcher. The app will not read the game while either runs.
4. Double-click "Start Warframe App.cmd". The black window says what it found.
   If Windows warns about a file from the internet, decide for yourself whether
   you trust where you got this. All of the app is readable text.
5. Your browser opens the app. Pick a warframe and a look, then press Export.
   The first time takes longer, because the game's item list is copied out.
   Results go in the Rigged folder.

Keep the black window open: it is the app. Close it to stop.

If something was not found, open settings.txt, write the folder on its line, and
start the app again.


GOOD TO KNOW
------------
Not every warframe has been exported yet, and the app has run on one PC so far.
Follie, Xaku and Grendel get plain colors, with a warning. Quest and phone
versions have not been worn on a headset. Ephemeras and the Legacy Tones palette
are not included. Accessories in the game's simpler model layout stay at full
detail, and accessory positions are close to the game rather than identical.
A game update can require an app update.


IF SOMETHING GOES WRONG
-----------------------
Press the trouble report button in the app. It makes a file in Trouble-Reports
that holds folder paths from your PC, so read it before you send it to anyone.


REMOVING IT
-----------
Delete the folder. Nothing is installed.


CREDITS AND LICENSE
-------------------
Made by: Zora Peterson
Extractor (downloaded separately): Warframe-Exporter by Puxtril.
The app's own code is under the MIT License, see LICENSE.txt.
