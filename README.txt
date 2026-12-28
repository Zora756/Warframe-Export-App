WARFRAME EXPORT APP 0.9.2 beta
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
1. A PC with an Intel or AMD processor, and Warframe, installed and updated.
2. About 4 GB of free disk space: 2 for getting the app ready, the rest to work in.
   Each export takes up to a quarter of a GB and stays until you delete it from the
   Rigged folder.

The app also works with two free programs, and it gets them for you. The first time
you start it, it looks for them, says what is missing, and asks before it downloads:
- Blender 4.3.2 (386 MB), from download.blender.org
- Warframe-Exporter-CLI 2.17.1 by Puxtril (2 MB), from the author's page on github.com
Both go in this app's own Tools folder. Each file is compared with a fixed checksum
before it is used. Neither is installed, no administrator is asked for, and a Blender
you already have is left alone. Would you rather do it yourself? See BY HAND below.

One exception: the extractor needs Microsoft's Visual C++ runtime, version 14.40 or
newer. Many PCs have it. If yours doesn't, the app offers to get Microsoft's own
installer (25 MB). That one does install something in Windows, so Windows asks for
your permission, and it stays when you delete this app.

Only for putting a warframe into VRChat:
3. Unity 2022.3.22f1, exactly, and the VRChat SDK. The easiest way to get both is
   the VRChat Creator Companion: https://vrchat.com/home/download
   Make any avatar project in it once, so the SDK is fetched.
   For the Quest version, Unity also needs its Android Build Support.

No separate Python is needed. Blender brings its own.


FIRST STEPS
-----------
1. Right-click the zip, choose Extract All, and pick a short folder of your own,
   such as C:\Warframe-Export-App. Don't run it from inside the zip. Program Files
   won't work, because Windows doesn't let programs write there. A OneDrive folder
   works, but OneDrive would then upload every export you make.
2. Close Warframe AND its launcher. The app will not read the game while either runs.
3. Double-click "Start Warframe App.cmd". If it asks to get Blender or the extractor,
   press Y. Blender takes a few minutes on a normal connection, and only once. If you
   close the window halfway, the next start carries on where it stopped.
   If Windows warns about a file from the internet, decide for yourself whether
   you trust where you got this. All of the app is readable text.
4. Your browser opens the app. Pick a warframe and a look, then press Export.
   The first time takes longer, because the game's item list is copied out.
   Results go in the Rigged folder.

Keep the black window open: it is the app. Close it to stop.

Warframe is found by itself when Steam, Epic or its own launcher installed it, on
any disk. If something was not found, the page and the black window say what, and
what to do about it. Usually that means opening settings.txt and writing a folder on
its line. The page looks again by itself every few seconds.


BY HAND
-------
Only if the app can't fetch these, or you would rather not let it.
- Blender 4.3.2, the edition for Intel and AMD processors (x64):
  https://download.blender.org/release/Blender4.3/blender-4.3.2-windows-x64.msi
  Blender's own page lists an edition for ARM processors first. That one doesn't run
  on an Intel or AMD PC. Other versions don't work, but may sit beside this one.
- The extractor: https://github.com/Puxtril/Warframe-Exporter/releases/tag/v2.17.1
  Download Warframe-Exporter-CLI_Windows.exe and put it in the Tools folder.
  Not Warframe-Exporter_Windows.zip: that is the version with a window.


GOOD TO KNOW
------------
Not every warframe has been exported yet, and the app has run on very few PCs.
This version was tested against the usual ways other PCs differ, on one PC that was
pretending. If yours finds a new way, a trouble report helps.
Follie, Xaku and Grendel get plain colors, with a warning. Quest and phone
versions have not been worn on a headset. Ephemeras and the Legacy Tones palette
are not included. Accessories in the game's simpler model layout stay at full
detail, and accessory positions are close to the game rather than identical.
A game update can require an app update.


IF SOMETHING GOES WRONG
-----------------------
The black window closes at once: start it again and read its last lines.

The download stops or won't start: start the app again and press Y. It carries on
where it stopped. If your network blocks it, see BY HAND above.

Blender is here but doesn't run: it may be the edition for ARM processors, or damaged.
Press Y when the app offers to get one of its own. Yours stays as it is.

Windows says it protected your PC: that is its usual message for a file from the
internet that few people have downloaded. Decide for yourself whether you trust
where you got this. All of the app is readable text.

The extractor is missing, or was there and is gone: virus protection may have taken
it. Windows Security, Protection history, tells you. Whether to allow it is your
decision. After that, start the app again and it offers to get the extractor anew.

The extractor needs a current Visual C++ runtime: start the app again and press Y when
it offers it, or install it yourself from Microsoft:
https://aka.ms/vs/17/release/vc_redist.x64.exe
If it still complains afterward, restart Windows once.

The app says it can't write in its folder: move the whole folder to a place of your
own, such as C:\Warframe-Export-App.

The app says Warframe is open and it isn't: look in the corner by the clock and in
Task Manager for its launcher.

Anything else: press Make a trouble report in the app. It makes a file in
Trouble-Reports. Your Windows account name is taken out of it, but it still names
folders on your PC, so read it before you send it to anyone.


UPDATING FROM AN OLDER VERSION
------------------------------
Close the old black window. Unzip the new version into a folder of its own, then copy
these over from the old one if you want to keep them: everything in Tools,
settings.txt, Rigged, Export, Warframe-Unity, and the data folder in Warframe-App,
which holds your outfits and colors.


REMOVING IT
-----------
Delete the folder. Only Microsoft's runtime stays, if the app installed it for you. Other
programs may use it by then, so it's best left alone.


CREDITS AND LICENSE
-------------------
Made by: Zora Peterson
Extractor (not included, fetched from its author's page): Warframe-Exporter by Puxtril.
Blender (not included, fetched from its own page): the Blender Foundation, blender.org.
The app's own code is under the MIT License, see LICENSE.txt.
