@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul 2>nul
title Warframe export app 0.9.1 beta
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
rem Blender's folder from settings.txt, if somebody wrote one there.
set "PY="
set "ASKED="
if exist "%~dp0settings.txt" for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%~dp0settings.txt") do for /f "tokens=1" %%K in ("%%A") do if /i "%%K"=="blender" for /f "tokens=*" %%V in ("%%B") do set "ASKED=%%~V"
if defined ASKED call :try "%ASKED%"
if defined PY goto run

rem The usual places, then wherever Windows says Blender was installed.
call :try "%ProgramFiles%\Blender Foundation\Blender 4.3"
if defined PY goto run
for %%H in (HKLM HKCU) do for /f "tokens=2,*" %%A in ('reg query "%%H\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" /s /v InstallLocation 2^>nul ^| find /i "Blender"') do if not defined PY call :try "%%B"
if defined PY goto run
for %%P in ("%~dp0." "%~dp0Tools" "%USERPROFILE%\Downloads" "%USERPROFILE%\Desktop" "%USERPROFILE%\Documents" "%LOCALAPPDATA%\Programs") do for /d %%D in ("%%~P\blender*4.3*") do if not defined PY call :try "%%~fD"
if defined PY goto run
for %%L in (C D E F G H) do for %%P in ("Program Files\Blender Foundation\Blender 4.3" "Blender Foundation\Blender 4.3" "Blender 4.3" "Blender" "SteamLibrary\steamapps\common\Blender" "Program Files (x86)\Steam\steamapps\common\Blender") do if not defined PY call :try "%%L:\%%~P"
if defined PY goto run

echo Blender 4.3 was not found. This app uses Blender, and the Python that comes with it.
if defined ASKED echo settings.txt says to look in "%ASKED%", but there is no Blender 4.3 there.
for /d %%D in ("%ProgramFiles%\Blender Foundation\*") do echo There is a "%%~nxD" on this PC. Only 4.3 works, and the two can sit side by side.
echo.
echo Get Blender 4.3.2 from https://download.blender.org/release/Blender4.3/
echo The file is blender-4.3.2-windows-x64.msi. Install it, then double-click this start file again.
echo.
echo If Blender 4.3 is on this PC already, open settings.txt with Notepad, write the folder
echo it is in after blender= and save.
pause
exit /b 1

:try
rem %1 is a folder, or blender.exe itself.
set "BL=%~1"
if /i "%~nx1"=="blender.exe" set "BL=%~dp1"
if "%BL:~-1%"=="\" set "BL=%BL:~0,-1%"
if exist "%BL%\4.3\python\bin\python.exe" if exist "%BL%\blender.exe" set "PY=%BL%\4.3\python\bin\python.exe"
exit /b 0

:run
rem -E and -s keep another Python on this PC from mixing its own parts in.
"%PY%" -E -s -X utf8 "%APP%" %*
if not errorlevel 1 exit /b 0
echo.
echo The app has stopped. The lines above say why.
pause
exit /b 1
