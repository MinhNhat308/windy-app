@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

echo ==========================================
echo      Windy - VPT App Build Script
echo ==========================================
echo.

set "PY_CMD=py -3.11"
%PY_CMD% --version >nul 2>&1
if errorlevel 1 (
  set "PY_CMD=python"
)

echo [1/6] Checking Python...
%PY_CMD% --version || goto :fail

echo [2/6] Installing/refreshing dependencies...
%PY_CMD% -m pip install --upgrade pip || goto :fail
%PY_CMD% -m pip install --upgrade setuptools wheel || goto :fail
%PY_CMD% -m pip install --upgrade pyinstaller pyinstaller-hooks-contrib || goto :fail
%PY_CMD% -m pip install --upgrade fastapi "uvicorn[standard]" pydantic pywebview pythonnet clr-loader PyQt5 pywin32 opencv-python numpy Pillow pytesseract openpyxl et-xmlfile PyAutoGUI pyodbc python-dotenv future click colorama pytz || goto :fail
%PY_CMD% -c "import openpyxl, fastapi, uvicorn, webview; print('deps ok')" || goto :fail

echo [3/6] Building the static React UI (ui/out)...
if not exist "ui\out\index.html" (
  echo [WARN] ui\out missing - rebuilding with Node...
  pushd ui
  call npm install || (popd & goto :fail)
  set "WINDY_STATIC=1"
  call npm run build || (popd & goto :fail)
  popd
)

echo [4/6] Cleaning previous build artifacts...
if exist build rmdir /s /q build
if exist release rmdir /s /q release

echo [5/6] Building the self-contained app with PyInstaller...
if not exist "Resources\Flash20.exe" (
  echo [WARN] Resources\Flash20.exe missing - run setup_bundled_flash.ps1 first
)
%PY_CMD% -m PyInstaller --noconfirm --clean windy_main.spec || goto :fail

echo [6/6] Creating release bundle...
mkdir release
if not exist "dist\Windy - VPT App" (
  echo [ERROR] PyInstaller output dist\Windy - VPT App not found
  goto :fail
)
xcopy /e /i /y "dist\Windy - VPT App" "release\Windy - VPT App\" >nul || goto :fail

echo [INFO] Creating one-click launcher...
(
  echo @echo off
  echo setlocal
  echo cd /d "%%~dp0"
  echo if not exist "Windy - VPT App\Windy - VPT App.exe" ^(
  echo   echo Missing app file: Windy - VPT App\Windy - VPT App.exe
  echo   pause
  echo   exit /b 1
  echo ^)
  echo start "" "Windy - VPT App\Windy - VPT App.exe"
  echo endlocal
) > "release\Run Windy - VPT App.bat"

echo [ZIP] Packaging...
set "ZIP_OK=0"
for /l %%i in (1,1,6) do (
  echo   attempt %%i/6...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; if (Test-Path 'Windy-VPT-Release.zip') { Remove-Item 'Windy-VPT-Release.zip' -Force }; Compress-Archive -Path 'release\*' -DestinationPath 'Windy-VPT-Release.zip' -Force"
  if not errorlevel 1 (
    set "ZIP_OK=1"
    goto :zip_done
  )
  timeout /t 3 /nobreak >nul
)

:zip_done
if "%ZIP_OK%" NEQ "1" goto :fail

echo.
echo Build finished successfully.
echo   Folder:  release\Windy - VPT App
echo   Launcher: release\Run Windy - VPT App.bat
echo   Zip:      Windy-VPT-Release.zip
echo.
goto :end

:fail
echo.
echo Build failed. Check error logs above.
exit /b 1

:end
endlocal
