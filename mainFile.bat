@echo off
setlocal
cd /d "%~dp0"
set "PY_EXE=C:\Users\ad\AppData\Local\Python\pythoncore-3.14-64\python.exe"

if /I "%~1"=="build" (
	pyinstaller -w --noconfirm mainFile.spec
	Xcopy /E/Q ".\Tesseract-OCR" ".\dist\VPT All in One\Tesseract-OCR\"
	goto :eof
)

if exist "%PY_EXE%" (
	"%PY_EXE%" mainFile.py
	if errorlevel 1 (
		echo.
		echo mainFile.py bi loi khi khoi chay. Kiem tra traceback o tren.
		pause
	)
	goto :eof
)

where python >nul 2>&1
if %errorlevel%==0 (
	python mainFile.py
	if errorlevel 1 (
		echo.
		echo mainFile.py bi loi khi khoi chay. Kiem tra traceback o tren.
		pause
	)
	goto :eof
)

where py >nul 2>&1
if %errorlevel%==0 (
	py -3 mainFile.py
	if errorlevel 1 (
		echo.
		echo mainFile.py bi loi khi khoi chay. Kiem tra traceback o tren.
		pause
	)
	goto :eof
)

echo Khong tim thay Python.
echo Cai Python 3.x va tick Add Python to PATH, sau do chay lai file nay.
pause
