@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul 2>nul
title Warframe export app 0.9.2 beta

rem What this file can fetch, only after a Yes, and only from the makers' own pages.
rem A download counts only if it is exactly the file with this SHA-256 checksum. Microsoft's runtime
rem changes now and then, so that one counts only with Microsoft's own valid signature.
set "BLENDER_URL=https://download.blender.org/release/Blender4.3/blender-4.3.2-windows-x64.zip"
set "BLENDER_SHA=933a62a770c941e316535f893629ff106ddd2aa5a956f0081ec557439073d4f6"
set "EXTRACTOR_URL=https://github.com/Puxtril/Warframe-Exporter/releases/download/v2.17.1/Warframe-Exporter-CLI_Windows.exe"
set "EXTRACTOR_SHA=2f9b2440da192ca0e3d627932c33162dff7dd0a6566b550d12895e4f9b329618"
set "EXTRACTOR_SIZE=1833472"
set "RUNTIME_URL=https://aka.ms/vs/17/release/vc_redist.x64.exe"
set "WEB==https"

set "APP=%~dp0Warframe-App\app.py"
if exist "%APP%" if exist "%~dp0Blender-Scripts\avatar_prep.py" goto settings
echo Parts of this app are missing beside this start file.
echo That happens when it is started from inside the zip, or when only some of it was unzipped.
echo.
echo Right-click the zip, choose Extract All, pick a short folder such as C:\Warframe-Export-App,
echo and double-click Start Warframe App.cmd in there.
pause
exit /b 1

:settings
rem Folders from settings.txt, if somebody wrote any there.
set "PY="
set "BAD="
set "ASKED="
set "ASKEDX="
set "CPU=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "CPU=%PROCESSOR_ARCHITEW6432%"
if /i "%CPU%"=="ARM64" goto notforarm
if exist "%~dp0settings.txt" for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%~dp0settings.txt") do for /f "tokens=1" %%K in ("%%A") do for /f "tokens=*" %%V in ("%%B") do (
  if /i "%%K"=="blender" set "ASKED=%%~V"
  if /i "%%K"=="extractor" set "ASKEDX=%%~V"
)
if defined ASKED call :try "%ASKED%"
if defined PY goto extractor

rem The app's own copy, the usual places, then wherever Windows says Blender was installed.
call :try "%~dp0Tools\Blender-4.3"
if defined PY goto extractor
call :try "%ProgramFiles%\Blender Foundation\Blender 4.3"
if defined PY goto extractor
for %%H in (HKLM HKCU) do for /f "tokens=2,*" %%A in ('reg query "%%H\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" /s /v InstallLocation 2^>nul ^| find /i "Blender"') do if not defined PY call :try "%%B"
if defined PY goto extractor
for %%P in ("%~dp0." "%~dp0Tools" "%USERPROFILE%\Downloads" "%USERPROFILE%\Desktop" "%USERPROFILE%\Documents" "%LOCALAPPDATA%\Programs") do for /d %%D in ("%%~P\blender*4.3*") do if not defined PY call :try "%%~fD"
if defined PY goto extractor
for %%L in (C D E F G H) do for %%P in ("Program Files\Blender Foundation\Blender 4.3" "Blender Foundation\Blender 4.3" "Blender 4.3" "Blender" "SteamLibrary\steamapps\common\Blender" "Program Files (x86)\Steam\steamapps\common\Blender") do if not defined PY call :try "%%L:\%%~P"

:extractor
rem Whatever is in the Tools folder but has another size is another version, or half a download.
set "NEEDX=1"
if defined ASKEDX set "NEEDX="
for %%P in ("%~dp0Tools" "%~dp0." "%~dp0Warframe-App") do (
  for %%F in ("%%~P\*exporter*cli*.exe") do if "%%~zF"=="%EXTRACTOR_SIZE%" set "NEEDX="
  for /d %%D in ("%%~P\*") do for %%F in ("%%~D\*exporter*cli*.exe") do if "%%~zF"=="%EXTRACTOR_SIZE%" set "NEEDX="
)
if defined PY if not defined NEEDX goto run

echo Welcome. This app works with two other free programs, and something is missing:
echo.
if defined PY echo   Blender 4.3    found
if not defined PY if not defined BAD echo   Blender 4.3    not on this PC yet
if not defined PY if defined BAD call :whybad
if not defined NEEDX echo   Extractor      found
if defined NEEDX echo   Extractor      not here yet. It is the small tool that reads Warframe's files
echo.
if not exist "%SystemRoot%\System32\curl.exe" goto byhand
if not exist "%SystemRoot%\System32\tar.exe" goto byhand
echo The app can get what is missing by itself, from the makers' own pages:
echo.
if not defined PY echo   Blender 4.3.2, 386 MB, from download.blender.org. It needs 2 GB of room.
if defined NEEDX echo   Warframe-Exporter-CLI 2.17.1 by Puxtril, 2 MB, from github.com
echo.
echo It goes in this app's own Tools folder:
echo   "%~dp0Tools"
echo Nothing is installed, and a Blender you already have is left alone.
echo To be rid of it all, delete the app's folder.
echo.
"%SystemRoot%\System32\choice.exe" /c YN /n /m "Get it now? Press Y for yes or N for no: "
if not "%errorlevel%"=="1" goto byhand
echo.

if not exist "%~dp0Tools" md "%~dp0Tools" 2>nul
pushd "%~dp0Tools" 2>nul
if errorlevel 1 goto nowrite
rem Files are named without their folder from here on, so that no letter in its name can get in the way.
echo test>write-test.tmp
if not exist write-test.tmp goto nowrite
del write-test.tmp
if not defined NEEDX goto getblender
echo Getting the extractor.
call :fetch "Warframe-Exporter-CLI_Windows.exe" "%EXTRACTOR_URL%" %EXTRACTOR_SHA%
if defined GOT echo The extractor is ready.
echo.

:getblender
if defined PY goto fetched
set "FREE="
for /f %%M in ('powershell -NoProfile -Command "[math]::Floor((New-Object IO.DriveInfo((Get-Location).Path)).AvailableFreeSpace/1MB)" 2^>nul') do set "FREE=%%M"
if not defined FREE goto roomenough
if %FREE% GEQ 2000 goto roomenough
echo There is only %FREE% MB free on this disk, and Blender needs about 2000 MB to be fetched and unpacked.
echo Make some room, or move this app's folder to another disk, and start it again.
goto stopped

:roomenough
echo Getting Blender. This is the big one, so it takes a while on a slow connection.
echo You can close this window. The next start carries on where it stopped.
call :fetch "blender-4.3.2.zip" "%BLENDER_URL%" %BLENDER_SHA%
if not defined GOT goto byhand
echo Unpacking Blender. This takes a minute or two and shows nothing meanwhile.
if exist "Blender-unpacking" rd /s /q "Blender-unpacking"
md "Blender-unpacking"
"%SystemRoot%\System32\tar.exe" -xf "blender-4.3.2.zip" -C "Blender-unpacking" --strip-components 1
if not "%errorlevel%"=="0" goto notunpacked
if exist "Blender-4.3" rd /s /q "Blender-4.3"
rem Virus protection can still be looking at the new files, so the last step gets a few tries.
for %%N in (1 2 3 4 5 6) do if exist "Blender-unpacking" (
  ren "Blender-unpacking" "Blender-4.3" 2>nul
  if exist "Blender-unpacking" "%SystemRoot%\System32\ping.exe" -n 4 127.0.0.1 >nul
)
set "BAD="
call :try "%~dp0Tools\Blender-4.3"
if not defined PY goto notunpacked
del "blender-4.3.2.zip"
echo Blender is ready.
echo.

:fetched
popd
goto run

:notunpacked
echo.
echo Blender arrived whole, but could not be unpacked and started. The usual reasons are a full disk and
echo virus protection holding files back. Start this file again to try once more, without a new download.
goto stopped

:nowrite
echo Windows doesn't let this app write in its own folder. Move the whole folder to a place of your
echo own, such as C:\Warframe-Export-App, and start it there.
goto stopped

:byhand
if defined PY goto run
echo.
echo To do it by hand instead, get Blender 4.3.2 here and install it:
echo   https://download.blender.org/release/Blender4.3/blender-4.3.2-windows-x64.msi
echo If Blender 4.3 is on this PC already, open settings.txt with Notepad, write the folder
echo it is in after blender= and save.
echo.
echo Then double-click this start file again. It asks again if something is still missing.

:stopped
echo.
pause
exit /b 1

:notforarm
echo This app is for PCs with an Intel or AMD processor. This one has an ARM processor.
goto stopped

:whybad
rem Blender 4.3 is here, but its Python does not run. Its file says for which processor it was made.
set "KIND="
for /f %%K in ('powershell -NoProfile -Command "$b=[IO.File]::ReadAllBytes($env:BAD); '{0:X4}' -f [BitConverter]::ToUInt16($b,[BitConverter]::ToInt32($b,60)+4)" 2^>nul') do set "KIND=%%K"
if /i "%KIND%"=="AA64" goto wrongedition
echo   Blender 4.3    is here, but the part this app needs doesn't run. It may be damaged:
echo                  "%BAD%"
exit /b 0
:wrongedition
echo   Blender 4.3    is here, but in the edition for ARM processors, and this PC has another kind
exit /b 0

:fetch
rem %1 is the name to save as, %2 the address, %3 the checksum. GOT is set when the file is here and right.
set "GOT="
set "AGAIN="
set "TRIES=0"
:fetchagain
if exist "%~1.part" call :right "%~1.part" %3
if defined GOT goto fetchdone
if exist "%~1.part" set "AGAIN=1"
"%SystemRoot%\System32\curl.exe" -f -L --proto %WEB% --connect-timeout 30 --speed-limit 1000 --speed-time 60 --retry 3 -C - --progress-bar -o "%~1.part" "%~2"
set "CODE=%errorlevel%"
if "%CODE%"=="0" goto fetchcheck
rem A connection that breaks off is picked up again by itself, a few times.
set /a TRIES+=1
if %TRIES% LSS 6 for %%C in (18 28 56) do if "%CODE%"=="%%C" goto fetchagain
rem What was left of an earlier try can't be carried on with, so it starts over once.
if defined AGAIN for %%C in (22 33 36) do if "%CODE%"=="%%C" goto fetchover
echo.
if "%CODE%"=="6" echo The internet can't be reached from here, or the page's address can't be found.
if "%CODE%"=="7" echo The page doesn't answer. It may be down, or a firewall is in the way.
if "%CODE%"=="22" echo The page answered that the file isn't there right now.
if "%CODE%"=="23" echo The file could not be written. The disk may be full.
echo The download stopped before it was complete (curl code %CODE%). Start this file again to try once more.
echo Whatever arrived is kept, and the next try carries on from there.
exit /b 0
:fetchover
del "%~1.part"
set "AGAIN="
goto fetchagain
:fetchcheck
call :right "%~1.part" %3
if defined GOT goto fetchdone
del "%~1.part"
if defined AGAIN goto fetchover2
echo.
echo What arrived is not the file it should be, so it was thrown away. Try again later, or do it by hand.
exit /b 0
:fetchover2
set "AGAIN="
goto fetchagain
:fetchdone
move /y "%~1.part" "%~1" >nul
if not exist "%~1" set "GOT="
exit /b 0

:right
"%SystemRoot%\System32\certutil.exe" -hashfile "%~1" SHA256 | "%SystemRoot%\System32\findstr.exe" /i /x "%~2" >nul
if "%errorlevel%"=="0" set "GOT=1"
exit /b 0

:try
rem %1 is a folder, or blender.exe itself.
set "BL=%~1"
if /i "%~nx1"=="blender.exe" set "BL=%~dp1"
if "%BL:~-1%"=="\" set "BL=%BL:~0,-1%"
set "TRY=%BL%\4.3\python\bin\python.exe"
if not exist "%TRY%" exit /b 0
if not exist "%BL%\blender.exe" exit /b 0
if /i "%TRY%"=="%BAD%" exit /b 0
rem It has to run here, with the parts the app needs. A Blender for another processor does not.
rem Blender brings a copy of Microsoft's runtime. On a PC without one, this lets its Python find it.
set "OLDPATH=%PATH%"
set "PATH=%PATH%;%BL%\blender.crt"
"%TRY%" -E -s -c "import numpy, zstandard" >nul 2>nul
if "%errorlevel%"=="0" set "PY=%TRY%"
if defined PY exit /b 0
set "PATH=%OLDPATH%"
if not defined BAD set "BAD=%TRY%"
exit /b 0

:run
rem The extractor crashes when Microsoft's runtime is missing or older than 14.40, and many PCs have an older one.
set "RUNTIMEASKED="
:runtimecheck
"%PY%" -E -s -X utf8 "%~dp0Warframe-App\finder.py" runtime >nul 2>nul
if "%errorlevel%"=="3" goto runtime
goto start

:runtime
if defined RUNTIMEASKED goto runtimefailed
set "RUNTIMEASKED=1"
if not exist "%SystemRoot%\System32\curl.exe" goto runtimefailed
echo.
echo One more thing: the extractor needs Microsoft's Visual C++ runtime, and this PC has none or an
echo older one. Many games and programs share it. The app can get the current one from Microsoft, 25 MB.
echo.
echo Unlike the rest, this one is installed in Windows, by Microsoft's own installer. Windows asks for
echo your permission first. It stays there when you delete this app.
echo.
"%SystemRoot%\System32\choice.exe" /c YN /n /m "Get and install it now? Press Y for yes or N for no: "
if not "%errorlevel%"=="1" goto runtimefailed
pushd "%~dp0Tools" 2>nul
if errorlevel 1 goto runtimefailed
if exist "vc_redist.x64.exe" del "vc_redist.x64.exe"
"%SystemRoot%\System32\curl.exe" -f -L --proto %WEB% --connect-timeout 30 --speed-limit 1000 --speed-time 60 --retry 3 --progress-bar -o "vc_redist.x64.exe" "%RUNTIME_URL%"
if not "%errorlevel%"=="0" goto runtimedone
set "SIGNED="
for /f %%S in ('powershell -NoProfile -Command "$s=Get-AuthenticodeSignature -LiteralPath vc_redist.x64.exe; if($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match 'O=Microsoft Corporation,'){'yes'}" 2^>nul') do set "SIGNED=%%S"
if not "%SIGNED%"=="yes" echo What arrived doesn't carry Microsoft's signature, so it was thrown away and not started.
if not "%SIGNED%"=="yes" goto runtimedone
echo Microsoft's installer is running. If nothing seems to happen, look for a question from Windows.
start "" /wait "vc_redist.x64.exe" /install /passive /norestart
:runtimedone
if exist "vc_redist.x64.exe" del "vc_redist.x64.exe"
popd
goto runtimecheck

:runtimefailed
echo.
echo The extractor can't run without a current Microsoft Visual C++ runtime. To install it by hand:
echo   %RUNTIME_URL%
echo If it was installed just now, restart Windows once, then start this app again.
echo.

:start
rem -E and -s keep another Python on this PC from mixing its own parts in.
"%PY%" -E -s -X utf8 "%APP%" %*
if "%errorlevel%"=="0" exit /b 0
echo.
echo The app has stopped. The lines above say why.
pause
exit /b 1
