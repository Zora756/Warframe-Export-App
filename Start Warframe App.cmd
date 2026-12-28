@echo off
title Warframe export app 0.9.0 beta
set "BL=%ProgramFiles%\Blender Foundation\Blender 4.3"
if not exist "%~dp0settings.txt" goto find
for /f "usebackq tokens=1,* delims==" %%A in ("%~dp0settings.txt") do if /i "%%A"=="blender" if not "%%B"=="" set "BL=%%~B"
:find
for %%F in ("%BL%") do if /i "%%~nxF"=="blender.exe" set "BL=%%~dpF"
set "PY=%BL%\4.3\python\bin\python.exe"
if exist "%PY%" goto run
echo Blender 4.3 was not found. This app uses the Python that comes with it.
echo Looked for: "%PY%"
echo.
echo Get Blender 4.3.2 from https://download.blender.org/release/Blender4.3/
echo If it is installed somewhere else, write that folder on the blender= line of settings.txt.
pause
exit /b 1
:run
"%PY%" -X utf8 "%~dp0Warframe-App\app.py" %*
if errorlevel 1 pause
