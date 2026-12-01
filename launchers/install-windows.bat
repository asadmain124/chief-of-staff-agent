@echo off
rem Chief of Staff installer for Windows. Double-click this file.
setlocal
cd /d "%~dp0.."
where uv >nul 2>nul
if errorlevel 1 (
  echo This app needs "uv" ^(a small, free Python installer from Astral^).
  echo Install it by pasting this line into PowerShell, then run this installer again:
  echo.
  echo     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  echo.
  pause
  exit /b 1
)
uv tool install --force --python 3.13 "%cd%[claude]"
if errorlevel 1 (
  echo Install failed. See the message above.
  pause
  exit /b 1
)
(
  echo @echo off
  echo set "PATH=%%USERPROFILE%%\.local\bin;%%PATH%%"
  echo cos app
  echo pause
) > "%USERPROFILE%\Desktop\Chief of Staff.bat"
echo.
echo Installed. Double-click "Chief of Staff" on your Desktop to start.
pause
