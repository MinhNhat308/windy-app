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
%PY_CMD% -m pip install --upgrade PyQt5 pywin32 opencv-python numpy Pillow pytesseract openpyxl et-xmlfile PyAutoGUI pyodbc python-dotenv future click colorama pytz || goto :fail
%PY_CMD% -c "import openpyxl; print(openpyxl.__version__)" || goto :fail

echo [3/6] Cleaning previous build artifacts...
if exist build rmdir /s /q build
if exist release rmdir /s /q release

echo [4/6] Building executables with PyInstaller specs...
%PY_CMD% -m PyInstaller --noconfirm mainFile.spec || goto :fail
%PY_CMD% -m PyInstaller --noconfirm autoKs.spec || goto :fail
%PY_CMD% -m PyInstaller --noconfirm autotrain.spec || goto :fail
%PY_CMD% -m PyInstaller --noconfirm auto_thai_co.spec || goto :fail
%PY_CMD% -m PyInstaller --noconfirm resetAuto.spec || goto :fail

echo [5/6] Collecting release bundle...
mkdir release
if exist "dist\Windy - VPT App" xcopy /e /i /y "dist\Windy - VPT App" "release\Windy - VPT App\" >nul
if not exist "release\Windy - VPT App" if exist "dist\VPT All in One" xcopy /e /i /y "dist\VPT All in One" "release\Windy - VPT App\" >nul
if exist "dist\autoKs" xcopy /e /i /y "dist\autoKs" "release\Windy - VPT App\autoKs\" >nul
if exist "dist\autotrain" xcopy /e /i /y "dist\autotrain" "release\Windy - VPT App\autotrain\" >nul
if exist "dist\auto_thai_co" xcopy /e /i /y "dist\auto_thai_co" "release\Windy - VPT App\auto_thai_co\" >nul
if exist "dist\resetAuto" xcopy /e /i /y "dist\resetAuto" "release\Windy - VPT App\resetAuto\" >nul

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

echo [6/6] Creating zip package...
set "ZIP_OK=0"
for /l %%i in (1,1,6) do (
  echo [ZIP] Attempt %%i/6...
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
echo Output folders:
echo   - release\Windy - VPT App
echo One-click launcher:
echo   - release\Run Windy - VPT App.bat
echo Zip package:
echo   - Windy-VPT-Release.zip
echo.
echo Send Windy-VPT-Release.zip to your friend and ask them to extract first.
goto :end

:fail
echo.
echo Build failed. Check error logs above.
exit /b 1

:end
endlocal
