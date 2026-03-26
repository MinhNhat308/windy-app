@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0publish_windy_release.ps1"
set CODE=%ERRORLEVEL%
if not "%CODE%"=="0" (
  echo Publish failed with code %CODE%
  exit /b %CODE%
)
echo Publish completed.
endlocal
